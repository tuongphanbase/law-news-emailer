"""Read the text of a Vietnamese legal document and pull out, word for word,
the parts the bulletin quotes: when it takes effect, what it covers and who it
applies to. No summary is written here: every excerpt is the document's own
text (as read from the PDF, or by OCR when the PDF is a scan).
"""

import re
import unicodedata
from datetime import date

UPPER = "A-ZĐÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ"
# These patterns are matched against fold(text): lower case, no diacritics.
# OCR gets the letters right far more often than the marks above them.
D = r"[\dilo|\]\[!]"  # a digit, or what OCR puts in its place
DATE = (rf"(?:ngay\s+)?(?P<d>{D}{{1,2}})\s*(?:thang\s*(?P<m>{D}{{1,2}})\s*nam\s*(?P<y>{D}{{4}})"
        rf"|[/-]\s*(?P<m2>{D}{{1,2}})\s*[/-]\s*(?P<y2>{D}{{4}}))(?!{D})")
SIGNED = r"(?P<signed>ngay\s+(?:ky|duoc\s+quoc\s+hoi\s+thong\s+qua|thong\s+qua))"
KIND = r"(?:bo\s+luat|luat|phap\s+lenh|nghi\s+dinh|nghi\s+quyet|thong\s+tu(?:\s+lien\s+tich)?|quyet\s+dinh)"
APPLIES = r"(?:(?<!het )hieu\s+luc(?:\s+thi\s+hanh)?|ap\s+dung|thuc\s+hien|thi\s+hanh),?\s+(?:ke\s+)?tu\s+"

SELF_EFFECT_OF = r"{kind}\s+nay\s+co\s+hieu\s+luc(?:\s+thi\s+hanh)?,?\s+(?:ke\s+)?tu"
SELF_EFFECT = re.compile(rf"{KIND}\s+nay\s+co\s+hieu\s+luc(?:\s+thi\s+hanh)?,?\s+(?:ke\s+)?tu")
EFFECT = re.compile(rf"{APPLIES}(?:{DATE}|{SIGNED})")
# The same phrase followed by something that looks like a date but isn't legible.
MAYBE_EFFECT = re.compile(rf"{APPLIES}ngay\b(?=.{{0,25}}\bnam\b|\s*\S{{0,3}}\d)")
ARTICLE = re.compile(r"^[^\w“\"]{0,4}[ĐD]i[eêềếểễệẹèé]u\s+(\d{1,3}[a-zđ]?)\s*[.:]\s*(.*)$")
UNIT = re.compile(rf"^[^\w]{{0,6}}(?:[ĐD]i[eêềếểễệẹèé]u\s+\d|Chương\s+[IVXL\d]|Mục\s+\d|\d{{1,2}}[.,/]\s+[“\"]?[{UPPER}]|[a-zđ]\)\s|-\s)")
END = re.compile(r"^\W*(?:Nơi\s+nhận|TM\.\s|KT\.\s|T/M|PHỤ\s+LỤC|Phụ\s+lục\s+[IVX\d]+\s*$|CHỦ\s+TỊCH\s+QUỐC\s+HỘI"
                 r"|BỘ\s+TRƯỞNG|THỐNG\s+ĐỐC|THỦ\s+TƯỚNG|(?:Bộ\s+l|L)uật\s+này\s+(?:đã\s+)?được\s+Quốc\s+hội\s+nước)")


SYLLABLE = re.compile(r"(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnpqrstvx])?[aeiouy]{1,3}(?:ng|nh|ch|[cmnpt])?")
WORDS = re.compile(r"[^\W\d_]+")


# "Luật này được Quốc hội nước Cộng hòa ... thông qua ngày ...": not a rule.
PASSED = re.compile(r"\W*(?:\b\S{1,3}\s+)?\b(?:bo luat|luat|phap lenh|nghi quyet) nay (?:da )?duoc \S+ ?hoi nuoc cong hoa.*$")
CHAPTER = re.compile(r"^\W{0,4}(?:chuong|muc)\s+[ivxl\d]{1,5}\b")


def chapter_heading(paragraph):
    """True for "Chương II TỔ CHỨC VÀ HOẠT ĐỘNG", not for a line of text that
    happens to open with "Chương II Nghị định này"."""
    if not CHAPTER.match(fold(paragraph)) or paragraph[0] in "“\"":
        return False
    letters = [c for c in paragraph[CHAPTER.match(fold(paragraph)).end():] if c.isalpha()]
    return sum(c.isupper() for c in letters) >= 0.8 * len(letters) and not re.search(r"[.;,]$", paragraph)


def garbled(line):
    """True for a line OCR made nonsense of (a stamp, a signature, a cut
    line): most of its words can't be Vietnamese syllables."""
    words = WORDS.findall(fold(line))
    return len(words) >= 3 and sum(bool(SYLLABLE.fullmatch(w)) for w in words) < len(words) / 2


def clean(text):
    """NFC, one kind of space, and Cyrillic look-alikes ("NĐ-СР") made Latin."""
    text = unicodedata.normalize("NFC", text or "")
    text = text.translate(str.maketrans("АВСЕНКМОРТХІ", "ABCEHKMOPTXI"))
    return re.sub(r"[ \t\u00a0]+", " ", text)


def fold(text):
    """Lower case without diacritics, one character for each of text's, so a
    position in one is the same position in the other."""
    out = []
    for ch in text:
        base = "d" if ch in "đĐ" else unicodedata.normalize("NFD", ch)[0].lower()
        out.append(base if len(base) == 1 else ch)
    return "".join(out)


def _int(digits):
    return int(digits.translate(str.maketrans("ilo|][!", "1101111")))


def parse_date(match):
    """The date in a DATE match, or None if it isn't a real one."""
    g = match.groupdict()
    try:
        return date(_int(g["y"] or g["y2"]), _int(g["m"] or g["m2"]), _int(g["d"]))
    except (TypeError, ValueError):
        return None


def paragraphs(text):
    """Undo the line breaks of the page: one string per heading, khoản or điểm."""
    out = []
    for raw in clean(text).splitlines():
        line = raw.strip()
        if not line or re.fullmatch(r"[\W_]*\d{0,3}[\W_]*", line):
            continue  # blank, a page number, or specks
        if garbled(line) and not UNIT.match(line):
            line = "[…]"
        previous_heading = bool(out) and ARTICLE.match(out[-1]) and not re.search(r"[.;:,]$", out[-1]) \
            and re.match(rf"[“\"]?[{UPPER}]", line)
        # A sentence that ends its line, then a line opening with a capital.
        new_sentence = bool(out) and re.search(r"[.;:]$", out[-1]) and re.match(rf"[“\"]?[{UPPER}]", line)
        if not out or UNIT.match(line) or END.match(line) or previous_heading or new_sentence:
            out.append(line)
        else:
            out[-1] = f"{out[-1]} {line}"
    return [re.sub(r"\bĐi[eêếểễ]u(?=\s+(?:\d|này))", "Điều", p) for p in out]


def articles(text):
    """[{no, title, body: [paragraph, ...]}] in order. An article quoted from
    the document being amended (it opens with a quotation mark) stays inside
    the article that quotes it."""
    found, current = [], None
    for p in paragraphs(text):
        m = ARTICLE.match(p)
        if m:
            title, body = m.group(2).strip(), []
            # "Điều khoản thi hành 1.Nghị định này ...": the heading's line
            # break was lost.
            glued = re.match(rf"(.{{8,80}}?\w)\s+1\.\s*(?=[{UPPER}])", title)
            if glued and not re.search(r"\b(?:khoản|Điều|điểm|số)$", glued.group(1)):
                title, body = glued.group(1), ["1. " + title[glued.end():]]
            current = {"no": m.group(1), "title": title, "body": body}
            found.append(current)
        elif END.match(p) or chapter_heading(p):
            current = None
        elif current is not None:
            whole = p
            passed = PASSED.search(fold(p))
            p = p[:passed.start()].rstrip() if passed else p
            if p:
                current["body"].append(p)
            if p != whole and passed:
                current = None
    for art in found:
        number_items(art["body"])
    return found


def number_items(body):
    """Drop specks at the end of each item, and put right the "1." read as "I." before a "2.", and the "c)" read as
    "e)" straight after a "b)"."""
    body[:] = [re.sub(r"\s*[|‹›«»~_]+\s*$|(?<=\.)\s+\.$", "", item) for item in body]
    for i, (item, following) in enumerate(zip(body, body[1:])):
        if re.match(r"[Il|]\.\s", item) and re.match(r"2\.\s", following):
            body[i] = "1" + item[1:]
        if re.match(r"b\)\s", item) and re.match(r"e\)\s", following):
            body[i + 1] = "c" + following[1:]


def effect_dates(paragraph, issued):
    """The dates from which something in this paragraph applies."""
    dates = []
    for m in EFFECT.finditer(fold(paragraph)):
        day = issued if m.group("signed") else parse_date(m)
        if day and issued and issued.year <= day.year <= issued.year + 5 and day not in dates:
            dates.append(day)
    return dates


def tidy_dates(paragraph, issued):
    """The paragraph with the digits of its dates written as digits ("I1" to
    "11"), only where they were read as a real date."""
    out = paragraph
    for m in reversed(list(EFFECT.finditer(fold(paragraph)))):
        if m.group("signed") or not effect_dates(paragraph[m.start():m.end()], issued):
            continue
        for name in ("y2", "m2", "y", "m", "d"):
            if m.group(name):
                a, b = m.span(name)
                out = out[:a] + str(_int(m.group(name))).zfill(b - a) + out[b:]
    return out


def illegible_dates(paragraph, issued):
    """How many "applies from <date>" phrases here could not be read."""
    low = fold(paragraph)
    good = {m.start() for m in EFFECT.finditer(low) if m.group("signed") or effect_dates(paragraph[m.start():m.end()], issued)}
    return sum(m.start() not in good for m in MAYBE_EFFECT.finditer(low))


def effective_clause(text, issued, kind=None):
    """{article, main, parts: [{date, text}], quotes, illegible} from the article that
    says when this document takes effect, or None if it can't be found.

    An amending document quotes other laws' effective clauses, so the LAST
    article that says "<this document> này có hiệu lực ... từ" is the one.
    kind ("Nghị định") keeps out the forms annexed to a document, which are
    often decisions with an effective clause of their own."""
    own_effect = re.compile(SELF_EFFECT_OF.format(kind=fold(kind).replace(" ", r"\s+"))) if kind else SELF_EFFECT
    best = None
    for art in articles(text):
        units = [u for u in [art["title"], *art["body"]] if u]
        if any(own_effect.search(fold(u)) for u in units):
            best = (art, units)
    if not best:
        return None
    art, units = best
    parts, quotes, main, illegible = [], [], None, 0
    for unit in units:
        dates = effect_dates(unit, issued)
        own = own_effect.search(fold(unit))
        if own and main is None:
            after = effect_dates(unit[own.start():], issued)
            main = after[0] if after else None
        for day in dates:
            if all(p["date"] != day for p in parts):
                parts.append({"date": day, "text": tidy_dates(unit, issued)})
        bad = illegible_dates(unit, issued)
        illegible += bad
        if dates or own or bad:
            quotes.append(tidy_dates(unit, issued))
    return {"article": art["no"], "main": main, "parts": parts, "quotes": quotes, "illegible": illegible}


def scope(text):
    """[(label, quote)]: what the document covers and who it applies to, or,
    when it has no such article, the headings of its first articles."""
    arts = articles(text)
    found = []
    for art in arts[:6]:
        low = art["title"].lower()
        covers, who = "phạm vi" in low, "đối tượng áp dụng" in low
        if (covers or who) and art["body"]:
            found.append((f"{art['title'].rstrip('. ')} (Điều {art['no']})", shorten(" ".join(art["body"]))))
    if found:
        return found[:2]
    heads = [f"Điều {a['no']}. {a['title'].rstrip('. ')}" for a in arts if a["title"] and len(a["title"]) < 220]
    if not heads:
        return []
    more = f"; và {len(heads) - 5} điều khác" if len(heads) > 5 else ""
    return [("Các điều", "; ".join(heads[:5]) + more)]


def shorten(text, limit=520):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind(". "), cut.rfind("; "))
    cut = cut[:stop + 1] if stop > limit * 0.5 else cut.rsplit(" ", 1)[0]
    return re.sub(r"\s+\d{1,2}\.$", "", cut.rstrip()) + " […]"
