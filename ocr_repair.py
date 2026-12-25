"""Put several OCR readings of the same page together.

Scans come out almost right: the letters are correct and the marks above them
sometimes aren't ("tô chức" for "tổ chức", "khoản Š" for "khoản 5"). Three
rules keep the quotes honest:

1. Where the readings differ, the word most of them saw wins, helped by how the
   rest of the document and tu_thuong_gap.txt write it next to that neighbour.
   The winner is always a word some reading saw.
2. A few slips every reading makes are put right from FIXED, a short list of
   phrases that can only be one thing in a legal text ("bỗ sung" is "bổ sung").
3. A number no two readings agree on is shown as [?], never guessed.
"""

import os
import re
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from law_text import SYLLABLE, clean, fold

TOKEN = re.compile(r"\w+|[^\w\s]")
UNREADABLE = "[?]"

# Written without marks on the left; every spelling of it becomes the right side.
# Only phrases with a single possible reading belong here.
FIXED = ["bổ sung", "sửa đổi", "tổ chức", "quy định chi tiết", "kể từ ngày", "quốc gia", "quốc hội", "quốc tế",
         "quốc phòng", "hợp đồng", "hệ thống", "nền tảng", "nhập khẩu", "xuất khẩu", "quyền sử dụng", "quyền sở hữu",
         "quyền hạn", "thẩm quyền", "chuyển nhượng", "vận chuyển", "liên quan đến", "kết nối", "nghị định", "thông tư",
         "điều khoản thi hành", "hiệu lực thi hành", "bất động sản", "cơ sở dữ liệu", "bảo hiểm xã hội", "chủ sở hữu",
         "chuyển phát nhanh", "bệnh nghề nghiệp", "học nghề", "tập nghề",
         "ban hành để áp dụng"]
FIXED_RE = [(re.compile(r"(?<!\w)" + fold(p).replace(" ", r"\s+") + r"(?!\w)"), p.split()) for p in FIXED]

def common_phrases():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tu_thuong_gap.txt"), encoding="utf-8") as f:
        lines = [line for line in clean(f.read()).splitlines() if not line.startswith("#")]
    return sorted({p.strip() for p in ",".join(lines).split(",") if p.strip()})


COMMON = common_phrases()

SLOT = {"khoan", "dieu", "so", "thang", "nam", "ngay"}  # a number follows
STRAY = set("-–—*~_`'|‹›«»•·^¬=")  # specks, unless another reading has them too
# "Š" in "khoản Š", "§" in "Điều §": a mark where the number should be.
NOT_A_NUMBER = re.compile(r"[^\w\s.,;:()\[\]/“”\"'…-]|[A-ZÀ-ỸĐ]")


def possible(word):
    """False for a syllable Vietnamese can't have: -c, -ch, -p and -t only end
    a syllable said with the sharp or the heavy tone ("quôc" is no word)."""
    low = word.lower()
    if not SYLLABLE.fullmatch(fold(low)):
        return False
    if re.search(r"(?:c|ch|p|t)$", low) and len(low) > 1:
        return bool(re.search("[\u0301\u0323]", unicodedata.normalize("NFD", low)))
    return True


def as_number(token):
    """"I2" and "0I" as numbers ("12", "01"), "l1" as "11"; else unchanged."""
    if re.fullmatch(r"[\dIlOo|]{1,4}", token) and (re.search(r"\d", token) or token in "Il|"):
        return token.translate(str.maketrans("Il|Oo", "11100"))
    return token


def plausible(number, before):
    top = {"ngay": 31, "thang": 12}.get(before)
    if top:
        return 1 <= int(number) <= top
    return before != "nam" or len(number) < 4 or 1945 <= int(number) <= 2049


class Usage:
    """How a document writes each word beside each neighbour."""

    def __init__(self, text=""):
        self.pairs = Counter()
        self.forms = defaultdict(Counter)
        for phrase in COMMON:
            self.add(phrase, 100)  # settles it when some reading has this form
        self.add(text)

    def add(self, text, weight=1):
        words = [t.lower() for t in TOKEN.findall(clean(text))]
        for a, b in zip(words, words[1:]):
            if a[0].isalpha() and b[0].isalpha():
                self.pairs[fold(a), b, "after"] += weight
                self.pairs[fold(b), a, "before"] += weight
                self.forms[fold(a), fold(b), "after"][b] += weight
                self.forms[fold(a), fold(b), "before"][a] += weight

    def count(self, before, word, after):
        w = word.lower()
        return self.pairs[fold(before), w, "after"] + self.pairs[fold(after), w, "before"]

    def usual(self, before, word, after):
        """The possible spelling this document uses most in this place."""
        forms = self.forms[fold(before), fold(word), "after"] + self.forms[fold(word), fold(after), "before"]
        good = [(n, f) for f, n in forms.items() if possible(f) and n >= 2]
        return max(good)[1] if good else None


def like(word, model):
    """model, with word's capital letter."""
    if word.isupper() and len(word) > 1:
        return model.upper()
    return model[0].upper() + model[1:] if word[:1].isupper() else model


def spans(text):
    return [(m.group(), m.start(), m.end()) for m in TOKEN.finditer(text)]


def aligned(base, other):
    """{index in base: token in other} where the two readings line up."""
    a, b = [fold(t) for t, _, _ in base], [fold(t) for t, _, _ in other]
    out = {}
    for op, i, i2, j, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i == j2 - j):
            out.update((i + k, other[j + k][0]) for k in range(i2 - i))
    return out


def alone(text, span):
    """True for a mark with a space or a line end on both sides."""
    _, a, b = span
    return (a == 0 or text[a - 1].isspace()) and (b == len(text) or text[b].isspace())


def merge(readings, usage):
    """One text from several readings of a page, on the first one's lines."""
    text = clean(readings[0])
    base = spans(text)
    others = [aligned(base, spans(clean(r))) for r in readings[1:]]
    chosen = [t for t, _, _ in base]
    for i, (token, _, _) in enumerate(base):
        votes = Counter([token] + [o[i] for o in others if i in o])
        before = fold(base[i - 1][0]) if i else ""
        after = base[i + 1][0] if i + 1 < len(base) else ""
        if before in SLOT:
            votes = Counter(as_number(t) for t in votes.elements())
        numbers = Counter({t: n for t, n in votes.items() if t.isdigit()})
        if numbers and (as_number(token).isdigit() or before in SLOT):
            good = Counter({t: n for t, n in numbers.items() if plausible(t, before)})
            (best, n), rest = good.most_common(1)[0] if good else (UNREADABLE, 2), len(good) - 1
            chosen[i] = best if n >= 2 or (not rest and (token == best or len(votes) == 1)) else UNREADABLE
        elif before in SLOT and len(token) == 1 and NOT_A_NUMBER.fullmatch(token):
            chosen[i] = UNREADABLE
        elif token in STRAY and others and votes[token] == 1 and alone(text, base[i]):
            chosen[i] = ""
        elif len(votes) > 1 and token[0].isalpha():
            same = {t: n for t, n in votes.items() if fold(t) == fold(token)}
            seen = {t: usage.count(base[i - 1][0] if i else "", t, after) for t in same}
            total = sum(seen.values()) or 1
            chosen[i] = max(same, key=lambda t: (possible(t), same[t] / len(readings) + 1.5 * seen[t] / total, t == token))
    out, end = [], 0
    for word, (_, a, b) in zip(chosen, base):
        out += [text[end:a], word]
        end = b
    return "".join(out) + text[end:]


def polish(text, usage):
    """What is left after merging: slips every reading shares."""
    text = clean(text)
    text = re.sub(r"(?<=[A-ZĐ])- (?=CP\b|TTg\b|BTC\b)", "-", text)  # "NĐ- CP", split at a line end
    parts = spans(text)
    words = [t for t, _, _ in parts]
    for i, w in enumerate(words):
        before, after = (words[i - 1] if i else ""), (words[i + 1] if i + 1 < len(words) else "")
        if fold(before) in SLOT:
            w = words[i] = as_number(w)
            if NOT_A_NUMBER.fullmatch(w):
                words[i] = UNREADABLE
        if not w[0].isalpha() or len(w) < 2:
            continue
        # "chủ SỞ hữu", "số" read as "sỐ": capitals no neighbour shares.
        mixed = w[1:] != w[1:].lower() and not w.isupper()
        if (mixed or (w.isupper() and before.islower() and after.islower())) \
                and possible(w) and fold(w) != w.lower():  # not an acronym
            w = w.lower()
        if not possible(w) and SYLLABLE.fullmatch(fold(w)):
            usual = usage.usual(before, w, after)
            w = like(w, usual) if usual else w
        words[i] = w
        # "Điêu 25", "khoản 2 Điêu này": only the article can stand here.
        if fold(w) == "dieu" and w[0] in "ĐD" and (after.isdigit() or after == "này" or after == "["):
            words[i] = "Điều"
    out, end = [], 0
    for word, (_, a, b) in zip(words, parts):
        out += [text[end:a], word]
        end = b
    text = "".join(out) + text[end:]
    for pattern, right in FIXED_RE:
        def put_right(m):
            seen = text[m.start():m.end()]
            pieces = re.split(r"(\s+)", seen)
            return "".join(p if k % 2 else like(p, right[k // 2]) for k, p in enumerate(pieces))
        text = pattern_sub(pattern, put_right, text)
    return text


def pattern_sub(pattern, function, text):
    """re.sub, matching on fold(text) and replacing in text."""
    out, end = [], 0
    for m in pattern.finditer(fold(text)):
        out += [text[end:m.start()], function(m)]
        end = m.end()
    return "".join(out) + text[end:]
