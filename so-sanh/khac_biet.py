"""Word-by-word comparison of the old and new text of each changed article."""
import difflib
import re

import vanban

TOKEN = re.compile(r"\s+|\w+|[^\w\s]", re.U)


def tokens(text):
    return TOKEN.findall(text)


def word_diff(old, new):
    """(old_parts, new_parts): [[kind, text]] with kind "=" (same), "-"
    (only in old) or "+" (only in new)."""
    a, b = tokens(old), tokens(new)
    sm = difflib.SequenceMatcher(None, [t.lower() if t.strip() else " " for t in a],
                                 [t.lower() if t.strip() else " " for t in b], autojunk=False)
    left, right = [], []

    def add(parts, kind, text):
        if not text:
            return
        if parts and parts[-1][0] == kind:
            parts[-1][1] += text
        else:
            parts.append([kind, text])

    ops = [list(op) for op in sm.get_opcodes()]
    # One short word left alike between two changes reads better as part of
    # the change: "hoặc chuyên ngành khác" -> "và các ngành, nhóm ngành".
    for n in range(1, len(ops) - 1):
        tag, i1, i2, _, _ = ops[n]
        if tag == "equal" and ops[n - 1][0] != "equal" and ops[n + 1][0] != "equal" \
                and sum(1 for t in a[i1:i2] if t.strip()) <= 1:
            ops[n][0] = "replace"
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            add(left, "=", "".join(a[i1:i2]))
            add(right, "=", "".join(b[j1:j2]))
        else:
            add(left, "-", "".join(a[i1:i2]))
            add(right, "+", "".join(b[j1:j2]))
    # A whitespace-only change is no change.
    for parts in (left, right):
        for p in parts:
            if p[0] != "=" and not p[1].strip():
                p[0] = "="
    return left, right


def align(old_units, new_units):
    """Pairs of (old unit or None, new unit or None), in reading order, by
    unit key where keys match, else by position."""
    def keyed(units):
        out, seen = [], {}
        for key, text in units:
            k = key or "_"
            seen[k] = seen.get(k, 0) + 1
            out.append((f"{k}#{seen[k]}", text))
        return out

    a, b = keyed(old_units), keyed(new_units)
    sm = difflib.SequenceMatcher(None, [k for k, _ in a], [k for k, _ in b], autojunk=False)
    pairs = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            pairs += [(a[i][1], b[j][1]) for i, j in zip(range(i1, i2), range(j1, j2))]
        elif tag == "replace" and i2 - i1 == j2 - j1:
            pairs += [(a[i][1], b[j][1]) for i, j in zip(range(i1, i2), range(j1, j2))]
        else:
            pairs += [(a[i][1], None) for i in range(i1, i2)]
            pairs += [(None, b[j][1]) for j in range(j1, j2)]
    return pairs


def compare_article(old_art, new_art):
    """{"num", "status", "rows"}; a row is {"old": parts|None, "new": parts|None,
    "same": bool}."""
    old_units = old_art["units"] if old_art else []
    new_units = new_art["units"] if new_art else []
    rows = []
    for o, n in align(old_units, new_units):
        if o is not None and n is not None:
            left, right = word_diff(o, n)
            same = all(k == "=" for k, _ in left + right)
            rows.append({"old": left, "new": right, "same": same})
        elif o is not None:
            rows.append({"old": [["-", o]], "new": None, "same": False})
        else:
            rows.append({"old": None, "new": [["+", n]], "same": False})
    if not old_art or old_art.get("removed"):
        status = "mới" if new_art and not (new_art.get("removed")) else "bãi bỏ"
    elif new_art is None or new_art.get("removed"):
        status = "bãi bỏ"
    else:
        status = "sửa"
    num = (new_art or old_art)["num"]
    heading = next((t for k, t in (new_units or old_units) if k == "h"), f"Điều {num}")
    return {"num": num, "heading": heading.split("\n")[0], "status": status, "rows": rows}


def changed_articles(old_doc, new_doc):
    """Comparisons of the articles that differ, in the new order."""
    old_by = {a["num"]: a for a in old_doc["articles"]}
    out = []
    for art in new_doc["articles"]:
        before = old_by.get(art["num"])
        if before is not None and before["units"] == art["units"] and not art.get("removed"):
            continue
        comp = compare_article(before, art)
        if comp["status"] == "sửa" and all(r["same"] for r in comp["rows"]):
            continue
        out.append(comp)
    return out
