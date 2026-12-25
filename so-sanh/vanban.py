"""Reading the structure of a Vietnamese legal text: articles (Điều),
clauses (khoản) and points (điểm).

A text becomes a list of paragraphs, and each article a list of units:
(key, text), where key is "h" for the heading line, "1" for clause 1,
"1.a" for point a of clause 1, and "" for a paragraph that belongs to the
unit before it (or to the article itself, before its first clause).
"""
import re
import unicodedata

QUOTES_OPEN = "“«„‟"
QUOTES_CLOSE = "”»"


def fold(text):
    """Lowercase, no diacritics, single spaces: for matching OCR text."""
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return " ".join(text.lower().split())


def clean(text):
    """Normalise what OCR and pdftotext give: one form of each letter and
    quote mark, no page numbers or form feeds."""
    text = unicodedata.normalize("NFC", text).replace("\f", "\n")
    text = text.translate(str.maketrans("АВСЕНКМОРТХІ", "ABCEHKMOPTXI"))  # Cyrillic look-alikes
    text = re.sub(r"[‘’`´]{2}", "”", text)
    text = text.replace("''", "”").replace(",,", "“")
    text = text.replace("\u00a0", " ").replace("\t", " ")
    lines = []
    for line in text.split("\n"):
        line = " ".join(line.split())
        line = re.sub(r"^[_~`|]+\s*", "", line)  # OCR specks before a clause number
        line = re.sub(r"^([a-zđ]{1,2}\d?)\s*[}\]]\s", r"\1) ", line)  # "b}" for "b)"
        if re.fullmatch(r"[-–—\s]*\d{1,3}[-–—\s]*", line):  # a page number
            continue
        lines.append(line)
    return "\n".join(lines)


ARTICLE = re.compile(r"^Đi[êề]u\s+(\d{1,3}[a-zđ]?)\s*[\.:]\s*(.*)$", re.I)
CLAUSE = re.compile(r"^(\d{1,3}[a-zđ]?)\s*\.\s+(?=\S)")
POINT = re.compile(r"^([a-zđ]{1,2}\d?)\s*\)\s*(?=\S)")
DIVISION = re.compile(r"^(Chương|Mục|Phần|Tiểu mục)\s+([IVXLCHl1|]+|\d+)(?=[\s`.:]|$)")
END = re.compile(r"^(Nơi nhận\s*:|TM\.\s*CHÍNH PHỦ|TM\.\s*ỦY BAN|CHỦ TỊCH QUỐC HỘI\s*$|KT\.\s*THỦ TƯỚNG|THỦ TƯỚNG\s*$)")


def starts_paragraph(line):
    stripped = line.lstrip(QUOTES_OPEN + '"')
    return bool(ARTICLE.match(stripped) or CLAUSE.match(stripped) or POINT.match(stripped)
                or DIVISION.match(stripped) or END.match(stripped)
                or re.match(r"^\d{1,3}[a-zđ]?\s*[\.\)]\s*(Sửa đổi|Bổ sung|Bãi bỏ|Thay thế|Bỏ)\b", stripped, re.I))


def paragraphs(text):
    """Join OCR lines into paragraphs. A paragraph starts where a line starts
    an article, clause, point or division, after an empty line, after a line
    that ends a sentence, or at a line that opens a quote."""
    out, current = [], []
    for line in clean(text).split("\n"):
        if not line:
            if current:
                out.append(" ".join(current))
                current = []
            continue
        heading = current and ARTICLE.match(current[0].lstrip(QUOTES_OPEN + '"'))
        if current and (starts_paragraph(line) or line[0] in QUOTES_OPEN
                        or (re.search(r"[\.:;”»]$", current[-1]) or heading) and line[0].isupper()):
            out.append(" ".join(current))
            current = []
        current.append(line)
    if current:
        out.append(" ".join(current))
    return out


def is_division(p):
    """"Chương II" or "Chương II QUY ĐỊNH CHUNG", not a sentence that wraps
    to start with "Chương V Nghị định này"."""
    m = DIVISION.match(p)
    if not m:
        return False
    letters = [c for c in p[m.end():] if c.isalpha()]
    return not letters or sum(c.isupper() for c in letters) >= 0.8 * len(letters)


def unit_key(paragraph, clause):
    """(key, clause) for a paragraph inside an article."""
    if m := CLAUSE.match(paragraph):
        return m[1], m[1]
    if m := POINT.match(paragraph):
        return (f"{clause}.{m[1]}" if clause else m[1]), clause
    return "", clause


def to_units(paras):
    """Units of an article's paragraphs (heading first if present)."""
    units, clause = [], None
    for p in paras:
        if ARTICLE.match(p) and not units:
            units.append(["h", p])
            continue
        key, clause = unit_key(p, clause)
        if key == "" and units and units[-1][0] != "h":
            units[-1][1] += "\n" + p  # a further paragraph of the same unit
        else:
            units.append([key, p])
    return units


def num_value(num):
    """Sort key for 5, 5a, 5b, 6."""
    m = re.match(r"(\d+)(.*)", num or "")
    return (int(m[1]), m[2]) if m else (10 ** 6, num or "")


def articles(text):
    """{"articles": [{"num", "units"}], "divisions": {num: heading}} for the
    body of a document. A document can hold several runs of articles: the
    body, then after the signature an attached regulation ("Quy chế ... ban
    hành kèm theo"), forms that start again at "Điều 1". The body is the
    first run, unless it is a short issuing text (four articles or fewer)
    and a longer run follows: then that run is what others amend."""
    runs, found, current, last, division, divisions = [], [], None, 0, None, {}

    def close():
        nonlocal found, current, last, divisions
        if found:
            for art in found:
                art["units"] = to_units([art["units"][0][1]] + art.pop("paras", []))
            runs.append({"articles": found, "divisions": divisions})
        found, current, last, divisions = [], None, 0, {}

    for p in paragraphs(text):
        if END.match(p):
            close()
            continue
        m = ARTICLE.match(p)
        if m and found and num_value(m[1])[0] <= last and num_value(m[1])[0] > 2:
            m = None  # an OCR slip ("Điều 33" for 39) or a cross-reference: plain text
        if m:
            value = num_value(m[1])[0]
            if found and value <= 2 and last >= 2:
                close()  # numbering starts again
            last = value
            current = {"num": m[1], "units": [["h", p]]}
            found.append(current)
            if division:
                divisions[m[1]] = division
                division = None
            continue
        if is_division(p):
            division = p
            current = None
            continue
        if current is not None:
            current["paras"] = current.get("paras", []) + [p]
    close()
    if not runs:
        return {"articles": [], "divisions": {}}
    first = runs[0]
    longest = max(runs, key=lambda r: len(r["articles"]))
    return longest if len(first["articles"]) <= 4 and len(longest["articles"]) > len(first["articles"]) else first


DOC_NUMBER = re.compile(r"\b(\d{1,4}[a-z]?/\d{4}/(?:QH\d{2}|UBTVQH\d{2}|NĐ-CP|QĐ-TTg|NQ-CP|TT-[A-ZĐ]+|TTLT-[A-ZĐ-]+))\b")


def numbers_in(text):
    text = text.translate(str.maketrans("АВСЕНКМОРТХІ", "ABCEHKMOPTXI")).replace("NÐ", "NĐ").replace("ND-CP", "NĐ-CP")
    text = re.sub(r"(\d/\d{4}/[A-ZĐ]+)\s*-\s+([A-ZĐ])", r"\1-\2", text)  # "NĐ-\nCP"
    text = re.sub(r"(\d)\s*/\s*(\d{4})\s*/\s*([A-ZĐ])", r"\1/\2/\3", text)
    return list(dict.fromkeys(DOC_NUMBER.findall(text)))
