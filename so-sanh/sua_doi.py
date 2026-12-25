"""Reading an amending document ("sửa đổi, bổ sung một số điều của ...")
into instructions, and applying them to the old text.

An instruction is a dict:
  op       "sua" (replace), "bosung" (add), "bai" (remove), "thay" (replace a phrase), "bo" (drop a phrase)
  targets  [(article, clause or None, point or None)]
  after    (article, clause, point) for "vào sau", or None
  pairs    [(old phrase, new phrase)] for "thay"/"bo"
  units    the new wording as units (see vanban.to_units)
  text     the instruction as written, for showing
"""
import copy
import re

import vanban
from vanban import fold

VERBS = [("sua doi, bo sung", "sua"), ("sua doi bo sung", "sua"), ("sua doi", "sua"), ("dinh chinh", "sua"),
         ("bo sung", "bosung"), ("bai bo", "bai"), ("thay the", "thay"), ("thay", "thay"), ("bo", "bo")]
HEADER = re.compile(r"^(\d{1,3}[a-zđ]?|[a-zđ]{1,2}\d?)\s*[\.\)]\s*(.*)$", re.I)
SECTION = re.compile(r"^Đi[êề]u\s+(\d{1,3}[a-zđ]?)\s*[\.:]\s*(.*)$", re.I)
QUOTED = re.compile(r"[“\"]([^”\"]{1,400})[”\"]")


def verb_of(text):
    f = fold(text)
    for words, op in VERBS:
        if f.startswith(words + " ") or f.startswith(words + ","):
            return op
    return None


def mentions(text):
    """[(kind, num)] in order: kind is dieu, khoan, diem; plus ("sau", None)
    where "vào sau" / "vào trước" splits what is added from where."""
    f = QUOTED.sub(" ", text)
    f = fold(f)
    out = []
    pattern = re.compile(r"\b(dieu|khoan|diem)\s+(\d{1,3}[a-z]?|[a-z]{1,2}\d?)\b|\bvao (sau|truoc|cuoi)\b")
    for m in pattern.finditer(f):
        if m[3]:
            out.append(("sau", m[3]))
        else:
            out.append((m[1], m[2].replace("d", "đ") if m[1] == "diem" and m[2] == "dd" else m[2]))
    return out


def group(found, context):
    """Targets from mentions: "điểm a, điểm b khoản 2 Điều 5 và khoản 3 Điều 7"
    gives (5, 2, a), (5, 2, b), (7, 3, None). Mentions after the last article
    take the context article."""
    targets, pending_points, pending = [], [], []
    for kind, num in found:
        if kind == "diem":
            pending_points.append(num)
        elif kind == "khoan":
            if pending_points:
                pending += [(num, p) for p in pending_points]
                pending_points = []
            else:
                pending.append((num, None))
        elif kind == "dieu":
            if pending_points:  # "điểm a Điều 5": an article without clauses
                pending += [(None, p) for p in pending_points]
                pending_points = []
            targets += [(num, c, p) for c, p in pending] or [(num, None, None)]
            pending = []
    if pending_points:
        pending += [(context[1] if context else None, p) for p in pending_points]
    if pending and context:
        targets += [(context[0], c, p) for c, p in pending]
    return targets


def parse_header(text, context):
    """An instruction from its header line, or None."""
    op = verb_of(text)
    if not op:
        return None
    f = fold(text)
    if op == "bo" and not re.match(r"bo (cum tu|tu|dau|cac tu|nhung tu)", f):
        return None
    instr = {"op": op, "text": text, "targets": [], "after": None, "pairs": [], "units": []}
    head = QUOTED.sub(" ", text)
    found = mentions(head)
    if op in ("thay", "bo"):
        phrases = QUOTED.findall(text)
        if op == "thay":
            instr["pairs"] = [(phrases[i], phrases[i + 1]) for i in range(0, len(phrases) - 1, 2)]
        else:
            instr["pairs"] = [(p, "") for p in phrases]
        tail = re.split(r"\b(?:tại|ở|của)\b", head, maxsplit=1)
        instr["targets"] = group(mentions(tail[1]) if len(tail) > 1 else found, context)
        return instr
    split = next((i for i, (k, _) in enumerate(found) if k == "sau"), None)
    if split is not None:
        added, where = found[:split], found[split + 1:]
        where_targets = group(where, context)
        instr["after"] = where_targets[0] if where_targets else None
        if instr["after"]:
            art = instr["after"][0]
            if added and added[-1][0] != "dieu":
                added = added + [("dieu", art)]
        instr["targets"] = group(added, context)
    else:
        instr["targets"] = group(found, context)
    # "một số khoản của Điều 7": a heading for the sub-items below it
    instr["heading_only"] = bool(re.search(r"\bmot so (dieu|khoan|diem)", f)) or not instr["targets"]
    return instr


def is_open(p):
    return p[:1] in vanban.QUOTES_OPEN or p[:1] == '"'


def closes(p):
    return bool(re.search(r"[”\"»]\s*[\.;,]?\s*(\(\d+\))?$", p))


def expects_wording(instr):
    return instr["op"] in ("sua", "bosung") and bool(re.search(r"như sau\s*:?\s*$", instr["text"]))


def shouting(p):
    letters = [c for c in p if c.isalpha()]
    return len(letters) > 8 and sum(c.isupper() for c in letters) > 0.8 * len(letters) and not SECTION.match(p)


def looks_like_next(p):
    """A paragraph that can only be the next instruction or article of the
    amending document, never quoted wording."""
    if is_open(p):
        return False
    if m := SECTION.match(p):
        return bool(re.search(r"hieu luc thi hanh|trach nhiem thi hanh|dieu khoan thi hanh|"
                              r"(sua doi|bo sung).{0,20}mot so dieu cua", fold(m[2])))
    m = HEADER.match(p)
    if not m or not verb_of(m[2]):
        return False
    return bool(re.search(r"như sau\s*:\s*$", m[2])) or verb_of(m[2]) in ("bai", "thay", "bo")


def unquote(paras):
    out = []
    for i, p in enumerate(paras):
        if i == 0:
            p = p.lstrip("“\"«„‟ ")
        if i == len(paras) - 1:
            p = re.sub(r"[”\"»]\s*[\.;,]?\s*$", "", p)
        out.append(p.strip())
    return [p for p in out if p]


AMENDS_DOC = re.compile(r"(sua doi|bo sung|bai bo|thay the)[^.]{0,60}\b(cua|tai) (cac )?"
                        r"(nghi dinh|luat|bo luat|thong tu|quyet dinh|nghi quyet|phap lenh)\b")
CLOSING = re.compile(r"hieu luc|trach nhiem thi hanh|dieu khoan (thi hanh|chuyen tiep)|to chuc thuc hien|quy dinh chuyen tiep")


def sections(text):
    """[{"heading", "numbers", "instructions"}]: one per document amended.
    A section starts at an article or chapter of the amending document that
    names a document ("Điều 1. Sửa đổi, bổ sung một số điều của Nghị định số
    52/2024/NĐ-CP", "Chương I SỬA ĐỔI, BỔ SUNG MỘT SỐ ĐIỀU CỦA NGHỊ ĐỊNH SỐ
    23/2025/NĐ-CP"). Instructions are numbered items, or the articles of the
    amending document themselves ("Điều 3. Sửa đổi, bổ sung Điều 13"). Quoted
    wording goes with the instruction before it."""
    paras = vanban.paragraphs(text)
    out = []
    state = {"current": None, "art": None, "item": None, "last": None}

    def start(heading, numbers):
        sec = {"heading": heading, "numbers": numbers, "instructions": []}
        out.append(sec)
        state.update(current=sec, art=None, item=None, last=None)
        return sec

    def add(instr, heading=None):
        if state["current"] is None:
            start(heading or "", [])
        state["current"]["instructions"].append(instr)
        state["last"] = instr

    i = 0
    while i < len(paras):
        p = paras[i]
        if is_open(p):
            if state["last"] is not None:
                j = i
                while j < len(paras) - 1 and not closes(paras[j]):
                    if looks_like_next(paras[j + 1]):  # the closing quote was lost
                        break
                    j += 1
                state["last"]["units"] += vanban.to_units(unquote(paras[i:j + 1]))
                i = j + 1
            else:
                i += 1
            continue
        if state["last"] is not None and not state["last"]["units"] and expects_wording(state["last"]) \
                and not looks_like_next(p) and not SECTION.match(p) and not vanban.DIVISION.match(p) \
                and not (HEADER.match(p) and verb_of(HEADER.match(p)[2])):
            paras[i] = "“" + p  # the opening quote was lost
            continue
        fp = fold(p)
        if vanban.DIVISION.match(p) and (len(p) < 40 or vanban.is_division(p)):
            while len(p) < 40 and i + 1 < len(paras) and shouting(paras[i + 1]):
                p = paras[i] = p + " " + paras.pop(i + 1)  # "Chương I" and its title on lines apart
            fp = fold(p)
            if re.search(r"\b(sua doi|bo sung|bai bo|thay the)\b", fp) and vanban.numbers_in(p):
                start(p, vanban.numbers_in(p))
            elif CLOSING.search(fp):
                state.update(current=None, last=None)
            i += 1
            continue
        m = SECTION.match(p)
        if m:
            body, fb = m[2], fold(m[2])
            state.update(art=None, item=None, last=None)
            names_doc = AMENDS_DOC.search(fb) and not re.match(r"(sua doi|bo sung|bai bo|thay the)[^.]{0,30}\b(dieu|khoan|diem) \d", fb)
            if names_doc:
                start(p, vanban.numbers_in(body))
                i += 1
                continue
            instr = parse_header(body, None)
            if instr is None:
                if CLOSING.search(fb):
                    state.update(current=None)
                i += 1
                continue
            nums = vanban.numbers_in(body)
            cur = state["current"]
            if nums and (cur is None or nums[0] not in cur["numbers"]):
                cur = start(p, nums[:1])
            heading_only = instr.pop("heading_only", False)
            t = instr["targets"]
            if heading_only or (instr["op"] in ("thay", "bo") and not instr["pairs"]):
                nxt = paras[i + 1] if i + 1 < len(paras) else ""
                if is_open(nxt) and t and instr["op"] in ("sua", "bosung"):
                    add(instr, p)
                state["art"] = (t[0][0], t[0][1]) if t else None
            else:
                nxt = paras[i + 1] if i + 1 < len(paras) else ""
                hn = HEADER.match(nxt)
                if instr["op"] in ("sua", "bosung") and hn and verb_of(hn[2]) and not is_open(nxt):
                    # "Điều 1. Sửa đổi, bổ sung khoản 3, khoản 4 của Điều 5" with its own items below
                    state["art"] = (t[0][0], None) if t else None
                else:
                    add(instr, p)
                    if t and t[0][1] is None:
                        state["art"] = (t[0][0], None)
            i += 1
            continue
        if state["current"] is None and not out:
            i += 1
            continue
        hm = HEADER.match(p)
        if hm and state["current"] is not None:
            letter = bool(re.match(r"[a-zđ]", hm[1], re.I)) and not hm[1][0].isdigit()
            text_ = hm[2]
            if re.search(r"như sau\s*:\s*[“\"]", text_):  # header and quote on one line
                head, rest = re.split(r"(?<=như sau:)\s*", text_, maxsplit=1)
                paras[i:i + 1] = [p[:len(p) - len(text_)] + head, rest]
                continue
            ctx = state["item"] if letter and state["item"] else state["art"]
            has_article = any(k == "dieu" for k, _ in mentions(text_))
            instr = parse_header(text_, None if has_article else ctx)
            if instr:
                if not letter:
                    state["item"] = None
                heading_only = instr.pop("heading_only", False)
                t = instr["targets"]
                if heading_only and instr["op"] in ("sua", "bosung"):
                    nxt = paras[i + 1] if i + 1 < len(paras) else ""
                    if is_open(nxt) and t:
                        add(instr)
                    elif not letter:
                        state["item"] = (t[0][0], t[0][1]) if t else None
                elif instr["op"] in ("thay", "bo") and not instr["pairs"]:
                    pass
                elif t:
                    add(instr)
                    if not letter and t[0][1] is None and instr["op"] in ("sua", "bosung"):
                        state["item"] = (t[0][0], None)
                else:
                    state["last"] = None
            elif not state["current"]["numbers"] and not state["current"]["instructions"]:
                state["current"]["numbers"] = vanban.numbers_in(p)
        i += 1
    merged = []
    for sec in out:  # one document can come back in several chapters
        same = next((m for m in merged if sec["numbers"] and m["numbers"][:1] == sec["numbers"][:1]), None)
        if same:
            same["instructions"] += sec["instructions"]
        elif sec["instructions"]:
            merged.append(sec)
    return merged


# --- Applying ----------------------------------------------------------------

def clause_of(key):
    return key.split(".")[0] if key not in ("h", "") else None


def belongs(key, clause, point):
    if point:
        return key == (f"{clause}.{point}" if clause else point)
    return clause_of(key) == clause


def unit_range(units, clause, point):
    """Indices of the units of a clause or point, with their trailing
    continuation paragraphs."""
    idx = []
    for n, (key, _) in enumerate(units):
        if belongs(key, clause, point):
            idx.append(n)
    return idx


def insert_at(units, clause, point):
    """Index after the units of a clause/point (for "vào sau")."""
    idx = unit_range(units, clause, point)
    return idx[-1] + 1 if idx else None


def ordered_insert(units, new_key):
    """Where a new clause goes when no place is named: after the last clause
    that sorts before it."""
    want = vanban.num_value(clause_of(new_key) or new_key)
    pos = len(units)
    for n, (key, _) in enumerate(units):
        c = clause_of(key)
        if c and vanban.num_value(c) > want:
            return n
    return pos


def find_article(doc, num):
    return next((a for a in doc["articles"] if a["num"] == num), None)


def norm(text):
    return " ".join(text.split())


def apply(old, instructions):
    """(new document, results): results[i] is "ok" or why it failed."""
    new = copy.deepcopy(old)
    results = []
    for ins in instructions:
        try:
            results.append(apply_one(new, ins))
        except Exception as e:  # one bad instruction must not stop the rest
            results.append(f"lỗi: {e}")
    return new, results


def apply_one(doc, ins):
    op, targets = ins["op"], ins["targets"]
    if not targets:
        return "không rõ điều nào"
    if op in ("thay", "bo"):
        if not ins["pairs"]:
            return "không đọc được cụm từ"
        missing = []
        for art_num, clause, point in targets:
            art = find_article(doc, art_num)
            if not art:
                missing.append(f"Điều {art_num}")
                continue
            for old, new in ins["pairs"]:
                hit = False
                for unit in art["units"]:
                    if clause and not belongs(unit[0], clause, point) and unit[0] != "":
                        continue
                    t = norm(unit[1])
                    if norm(old) in t:
                        unit[1] = t.replace(norm(old), norm(new))
                        hit = True
                if not hit:
                    missing.append(f"“{old}” ở Điều {art_num}")
        return "ok" if not missing else "không thấy " + ", ".join(missing)
    if op == "bai":
        missing = []
        for art_num, clause, point in targets:
            art = find_article(doc, art_num)
            if not art:
                missing.append(f"Điều {art_num}")
                continue
            if clause is None and point is None:
                art["units"] = []
                art["removed"] = True
                continue
            idx = unit_range(art["units"], clause, point)
            if not idx:
                missing.append(describe((art_num, clause, point)))
                continue
            art["units"] = [u for n, u in enumerate(art["units"]) if n not in idx]
        return "ok" if not missing else "không thấy " + ", ".join(missing)
    units = ins["units"]
    if not units:
        return "không đọc được nội dung mới"
    art_num = targets[0][0]
    whole = units[0][0] == "h"
    if whole:
        new_num = vanban.ARTICLE.match(units[0][1])[1]
        art = find_article(doc, new_num)
        if art:
            art["units"] = units
            art.pop("removed", None)
            return "ok"
        # a new article: after the named one, or in number order
        after = ins["after"][0] if ins["after"] else None
        pos = next((n + 1 for n, a in enumerate(doc["articles"]) if a["num"] == after), None)
        if pos is None:
            want = vanban.num_value(new_num)
            pos = next((n for n, a in enumerate(doc["articles"]) if vanban.num_value(a["num"]) > want),
                       len(doc["articles"]))
        doc["articles"].insert(pos, {"num": new_num, "units": units, "added": True})
        return "ok"
    art = find_article(doc, art_num)
    if not art:
        return f"không thấy Điều {art_num}"
    points = [t for t in targets if t[2]]
    if points and all(t[1] for t in points):
        clause = points[0][1]
        units = [[f"{clause}.{k}" if k and "." not in k and not k[0].isdigit() else k, t] for k, t in units]
    if ins["after"]:
        _, a_clause, a_point = ins["after"]
        pos = insert_at(art["units"], a_clause, a_point)
        if pos is None:
            return f"không thấy {describe(ins['after'])}"
        art["units"][pos:pos] = units
        return "ok"
    old_idx = sorted({n for _, c, p in targets for n in unit_range(art["units"], c, p)})
    if old_idx:
        first = old_idx[0]
        art["units"] = [u for n, u in enumerate(art["units"]) if n not in old_idx]
        art["units"][first:first] = units
        return "ok"
    if op in ("bosung", "sua"):
        pos = ordered_insert(art["units"], units[0][0])
        art["units"][pos:pos] = units
        return "ok" if op == "bosung" else "ok (khoản mới)"
    return f"không thấy {describe(targets[0])}"


def describe(target):
    art, clause, point = target
    parts = []
    if point:
        parts.append(f"điểm {point}")
    if clause:
        parts.append(f"khoản {clause}")
    if art:
        parts.append(f"Điều {art}")
    return " ".join(parts)
