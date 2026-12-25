"""Builds the comparison pages: for each new amending document on
vanban.chinhphu.vn, the old wording of every article it changes beside the
new wording.

  python cap_nhat.py update   read the lists, read new documents, rebuild site/data
  python cap_nhat.py build    rebuild site/data from what is already read
  python cap_nhat.py probe    save raw pages of the site to probe/, to see how it is built

Uses the law bot's own reader (../law_news.py, ../law_text.py,
../ocr_repair.py) for the site and for OCR; it does not change them.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, ROOT)

import khac_biet  # noqa: E402
import sua_doi  # noqa: E402
import vanban  # noqa: E402

STATE_FILE = os.path.join(HERE, "state.json")
TEXT_DIR = os.path.join(HERE, "van-ban")
DATA_DIR = os.path.join(HERE, "site", "data")
PROBE_DIR = os.path.join(HERE, "probe")
LAW_BOT_STATE = os.path.join(ROOT, "state", "documents.json")

PAGE_BUDGET = int(os.environ.get("PAGE_BUDGET", "900"))  # scanned pages per run
MAX_PAGES = 120                 # pages read per document
TIME_LIMIT = 100 * 60           # seconds; the rest waits for the next run
MAX_TRIES = 3
STARTED = time.monotonic()


def law():
    """The law bot's reader, imported only when the site is read."""
    import law_news
    return law_news


def today():
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()


def is_amending(title):
    f = vanban.fold(title)
    return bool(re.search(r"\bsua doi\b|\bbo sung mot so\b|\bbai bo mot so\b|\bthay the (phu luc|mot so)\b", f))


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"docs": {}, "catalog": {}}


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=False)
        f.write("\n")


def slug(number):
    return re.sub(r"[^0-9A-Za-z]+", "-", vanban.fold(number)).strip("-")


# --- Reading the site -----------------------------------------------------------

def read_lists(state):
    """Add every document on the lists to the catalog, and the amending ones
    to the documents to compare."""
    ln = law()
    found = 0
    for label, url in ln.LISTS.items():
        try:
            docs = ln.recognised(ln.parse_list(ln.fetch(url, f"danh sách {label}").text), label)
        except ln.SourceError as e:
            print(f"::warning::{e}")
            continue
        for d in docs:
            state["catalog"].setdefault(d["number"], {k: d[k] for k in ("id", "title", "issued", "pdf")})
            if is_amending(d["title"]) and d["id"] not in state["docs"]:
                state["docs"][d["id"]] = {**d, "status": "chờ đọc", "tries": 0}
                found += 1
    # Documents the law bot already knows (it keeps those it has emailed).
    if os.path.exists(LAW_BOT_STATE):
        with open(LAW_BOT_STATE, encoding="utf-8") as f:
            for d in json.load(f).get("documents", {}).values():
                if d.get("number") and d.get("pdf"):
                    state["catalog"].setdefault(d["number"], {k: d.get(k) for k in ("id", "title", "issued", "pdf")})
                    if is_amending(d.get("title", "")) and d["id"] not in state["docs"]:
                        state["docs"][d["id"]] = {k: d.get(k) for k in ("id", "number", "title", "issued", "pdf")}
                        state["docs"][d["id"]].update(status="chờ đọc", tries=0)
                        found += 1
    print(f"Lists: {len(state['catalog'])} documents known, {found} new amending ones.")


def search(number, state):
    """The site's entry for a document number, or None. Tries the catalog,
    then the site's own search form."""
    if number in state["catalog"]:
        return state["catalog"][number]
    ln = law()
    try:
        html = search_page(number)
    except Exception as e:  # requests errors, a changed form
        print(f"::warning::Không tìm được {number} trên cổng: {e}")
        return None
    for d in ln.parse_list(html):
        state["catalog"].setdefault(d["number"], {k: d[k] for k in ("id", "title", "issued", "pdf")})
    return state["catalog"].get(number)


def search_page(number):
    """The list the site shows after its search form is sent with the
    number as keyword and its year chosen. The form is an ASP.NET postback:
    every field of the page goes back with it."""
    import requests
    from bs4 import BeautifulSoup
    ln = law()
    session = requests.Session()
    session.headers.update(ln.HEADERS)
    # Each list's form searches within that list's kind of document.
    suffix = number.split("/")[-1]
    kind = ("văn bản của Quốc hội" if "QH" in suffix else "thông tư" if suffix.startswith("TT")
            else "quyết định của Thủ tướng" if suffix.startswith("QĐ") else "nghị định")
    url = ln.LISTS[kind]
    page = session.get(url, timeout=60)
    page.raise_for_status()
    soup = BeautifulSoup(page.text, "html.parser")
    form = soup.find("form")
    fields = {}
    for i in form.find_all("input"):
        if i.get("name") and i.get("type") in ("hidden", "text", None):
            fields[i["name"]] = i.get("value") or ""
    names = {n.rsplit("$", 1)[-1]: n for n in [i.get("name") for i in form.find_all(["input", "select"])] if n}
    missing = [k for k in ("txtSearchKeyword", "btnSearch") if k not in names]
    if missing:
        raise ValueError(f"trang tìm kiếm không còn ô {', '.join(missing)}")
    year = number.split("/")[1] if number.count("/") >= 2 else "0"
    fields[names["txtSearchKeyword"]] = number
    for key, value in (("drdDocYear", year), ("drdRecordPerPage", "50"), ("drdDocCategory", "0"), ("drdDocOrg", "0")):
        if key in names:
            fields[names[key]] = value
    fields[names["btnSearch"]] = "Tìm kiếm"
    time.sleep(ln.PAUSE)
    resp = session.post(urljoin(url, form.get("action") or url), data=fields, timeout=90)
    resp.raise_for_status()
    time.sleep(ln.PAUSE)
    return resp.text


def text_of(entry, label, budget):
    """(text, scanned pages used) of a document, read once and kept in
    van-ban/<id>.txt."""
    path = os.path.join(TEXT_DIR, f"{entry['id']}.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read(), 0
    ln = law()
    pdf = entry.get("pdf")
    if not pdf:
        info = ln.parse_detail(ln.fetch(ln.detail_url(entry["id"]), f"trang của {label}").text)
        pdf = entry["pdf"] = info.get("pdf")
    if not pdf:
        raise ln.SourceError(f"Không thấy tệp PDF của {label}.")
    resp = ln.fetch(pdf, f"tệp PDF của {label}")
    if not resp.content.startswith(b"%PDF") or len(resp.content) > ln.MAX_PDF_BYTES:
        raise ln.SourceError(f"Tệp của {label} không phải PDF đọc được.")
    with tempfile.TemporaryDirectory() as tmp:
        file = os.path.join(tmp, "doc.pdf")
        with open(file, "wb") as f:
            f.write(resp.content)
        count = ln.page_count(file)
        if count > MAX_PAGES:
            # Long documents are mostly annexes; the articles come first.
            print(f"  {label}: {count} trang, chỉ đọc {MAX_PAGES} trang đầu")
            ln.run(["pdfseparate", "-f", "1", "-l", str(MAX_PAGES), file, os.path.join(tmp, "p%d.pdf")])
            short = os.path.join(tmp, "short.pdf")
            ln.run(["pdfunite", *[os.path.join(tmp, f"p{n}.pdf") for n in range(1, MAX_PAGES + 1)], short])
            file = short
        result = ln.read_pdf(file)
    import ocr_repair
    import law_text
    text = "\n".join(result["pages"])
    if result["scanned"]:
        text = ocr_repair.polish(text, ocr_repair.Usage(text))
    text = "\n".join(l for l in text.split("\n") if not law_text.garbled(l))
    os.makedirs(TEXT_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return text, (len(result["pages"]) if result["scanned"] else 0)


def out_of_budget(budget):
    return budget <= 0 or time.monotonic() - STARTED > TIME_LIMIT


def read_documents(state):
    """Read the amending documents still to do, then the old documents they
    amend, newest first, within the page and time budget."""
    ln = law()
    budget = PAGE_BUDGET
    errors = (ln.SourceError, subprocess.SubprocessError)
    docs = sorted(state["docs"].values(), key=lambda d: d.get("issued") or "", reverse=True)
    for doc in docs:
        if doc["status"] not in ("chờ đọc", "lỗi") or doc.get("tries", 0) >= MAX_TRIES:
            continue
        if out_of_budget(budget):
            print(f"Budget used up; {doc['number']} and older wait for the next run.")
            break
        doc["tries"] = doc.get("tries", 0) + 1
        try:
            _, used = text_of(doc, doc["number"], budget)
            budget -= used
            doc["status"] = "xong"
            doc.pop("error", None)
        except errors as e:
            doc["status"], doc["error"] = "lỗi", str(e)
            print(f"::warning::{doc['number']}: {e}")
    tries = state.setdefault("old_tries", {})
    for doc in docs:
        text = cached_text(doc["id"]) if doc["status"] == "xong" else None
        if text is None:
            continue
        wanted = []
        for sec in sua_doi.sections(text):
            number = target_number(sec, doc)
            if number and number not in wanted:
                wanted.append(number)
        doc["targets"] = wanted
        for number in wanted:
            entry = state["catalog"].get(number)
            if entry and cached_text(entry.get("id")) is not None:
                continue
            if tries.get(number, 0) >= MAX_TRIES or out_of_budget(budget):
                continue
            tries[number] = tries.get(number, 0) + 1
            entry = search(number, state)
            if not entry:
                print(f"  {number}: không thấy trên cổng (sửa bởi {doc['number']})")
                continue
            try:
                _, used = text_of(entry, number, budget)
                budget -= used
                print(f"  {number}: read ({used} scanned pages)")
            except errors as e:
                print(f"::warning::{number}: {e}")
    print(f"Pages left in the budget: {budget}")


# --- Building the pages ------------------------------------------------------------

def cached_text(doc_id):
    path = os.path.join(TEXT_DIR, f"{doc_id}.txt")
    if not doc_id or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def source_url(entry):
    return f"https://vanban.chinhphu.vn/?pageid=27160&docid={entry['id']}" if entry.get("id") else None


def target_number(sec, doc):
    """The document a section amends: named in the section, or else in the
    title. Of several in the title, one of the same kind as the amending
    document comes first (a circular amends circulars)."""
    if sec["numbers"]:
        return sec["numbers"][0]
    numbers = vanban.numbers_in(doc["title"])
    kind = doc["number"].split("/")[-1]
    return next((n for n in numbers if n.split("/")[-1] == kind), numbers[0] if numbers else None)


def compare(doc, state):
    """The page data of one amending document."""
    text = cached_text(doc["id"])
    out = {"id": doc["id"], "number": doc["number"], "title": doc["title"], "issued": doc.get("issued"),
           "pdf": doc.get("pdf"), "url": source_url(doc), "sections": []}
    if text is None:
        return out
    secs = []
    for sec in sua_doi.sections(text):  # one part per amended document
        number = target_number(sec, doc)
        same = next((x for x in secs if number and x[0] == number), None)
        if same:
            same[1]["instructions"] += sec["instructions"]
        else:
            secs.append((number, sec))
    for number, sec in secs:
        entry = state["catalog"].get(number) if number else None
        part = {"heading": vanban.clean(sec["heading"]), "target": None, "articles": [], "instructions": []}
        if entry:
            part["target"] = {"number": number, "title": entry.get("title"), "pdf": entry.get("pdf"),
                              "url": source_url(entry)}
        elif number:
            part["target"] = {"number": number, "title": None, "pdf": None, "url": None}
        old_text = cached_text(entry and entry.get("id"))
        if old_text:
            old = vanban.articles(old_text)
            new, results = sua_doi.apply(old, sec["instructions"])
            part["articles"] = khac_biet.changed_articles(old, new)
        else:
            results = ["chưa có văn bản cũ"] * len(sec["instructions"])
            part["articles"] = [only_new(ins) for ins in sec["instructions"] if ins["units"]]
        part["instructions"] = [{"text": vanban.clean(i["text"]), "result": r}
                                for i, r in zip(sec["instructions"], results)]
        out["sections"].append(part)
    return out


def only_new(ins):
    """The new wording alone, when the old document could not be read."""
    rows = [{"old": None, "new": [["+", t]], "same": False} for _, t in ins["units"]]
    return {"num": ins["targets"][0][0] if ins["targets"] else "?", "heading": vanban.clean(ins["text"]),
            "status": "chỉ có chữ mới", "rows": rows}


def build(state):
    index = []
    for doc in sorted(state["docs"].values(), key=lambda d: (d.get("issued") or "", d["number"]), reverse=True):
        data = compare(doc, state) if doc["status"] == "xong" else None
        if data:
            save_json(os.path.join(DATA_DIR, f"{doc['id']}.json"), data)
        ok = sum(r["result"].startswith("ok") for s in (data or {}).get("sections", []) for r in s["instructions"])
        total = sum(len(s["instructions"]) for s in (data or {}).get("sections", []))
        index.append({"id": doc["id"], "number": doc["number"], "title": doc["title"], "issued": doc.get("issued"),
                      "status": doc["status"], "error": doc.get("error"),
                      "amends": [s["target"]["number"] for s in (data or {}).get("sections", []) if s["target"]],
                      "articles": sum(len(s["articles"]) for s in (data or {}).get("sections", [])),
                      "applied": ok, "instructions": total})
    save_json(os.path.join(DATA_DIR, "index.json"), {"updated": today().isoformat(), "documents": index})
    print(f"Built {len(index)} entries.")


# --- Commands ----------------------------------------------------------------------

def cmd_update():
    state = load_state()
    read_lists(state)
    read_documents(state)
    save_json(STATE_FILE, state)
    build(state)


def cmd_build():
    build(load_state())


def cmd_probe():
    """Keep the raw pages, and print what matters in them to the log: the
    search form, the document page's fields, and whether the keyword search
    filters the list."""
    from bs4 import BeautifulSoup
    ln = law()
    os.makedirs(PROBE_DIR, exist_ok=True)
    listing = ln.fetch(ln.LISTS["nghị định"], "danh sách").text
    docs = ln.parse_list(listing)
    target = next((d for d in docs if d["number"].startswith("436/")), docs[0] if docs else None)
    pages = {"danh-sach": listing}
    for name, url in [("chi-tiet", ln.detail_url(target["id"]) if target else None)] + \
            [(f"thu-{n}", u) for n, u in enumerate(os.environ.get("PROBE_URLS", "").split())]:
        if url:
            try:
                pages[name] = ln.fetch(url, name).text
                print(f"== {name}: {url}")
            except ln.SourceError as e:
                print(f"== {name}: {e}")
    for number in ("52/2024/NĐ-CP", "84/2015/QH13", "26/2023/NĐ-CP"):
        try:
            pages[f"tim-{slug(number)}"] = search_page(number)
            print(f"== tìm {number}: ok")
        except Exception as e:
            print(f"== tìm {number}: {type(e).__name__}: {e}")
    for name, html in pages.items():
        with open(os.path.join(PROBE_DIR, name + ".html"), "w", encoding="utf-8") as f:
            f.write(html)
        soup = BeautifulSoup(html, "html.parser")
        print(f"\n===== {name} ({len(html)} chars)")
        found = ln.parse_list(html)
        print("list:", [d["number"] for d in found[:12]], len(found))
        if name == "danh-sach":
            for form in soup.find_all("form"):
                print("FORM", form.get("action"), form.get("method"), form.get("id"))
            for i in soup.find_all(["input", "select", "button"]):
                opts = [o.get("value") for o in i.find_all("option")][:8] if i.name == "select" else ""
                print(" ", i.name, i.get("type"), "name=", i.get("name"), "id=", i.get("id"),
                      "value=", (i.get("value") or "")[:30], "onclick=", (i.get("onclick") or "")[:120], opts)
            for sc in soup.find_all("script"):
                t = sc.get_text()
                for m in re.finditer(r"(?i)(keyword|search|timkiem|maxresults|location\.href|window\.location)", t):
                    print("  JS:", " ".join(t[max(0, m.start() - 200):m.end() + 300].split()))
            for a in soup.find_all("a", href=True):
                if re.search(r"page=|pageindex|maxresults", a["href"], re.I):
                    print("  PAGER", a["href"])
                    break
        if name.startswith("tim-"):
            print("  rows:", [(d["number"], d["id"], d["title"][:60], bool(d["pdf"])) for d in found[:8]])
            box = soup.find(id=re.compile("txtSearch$"))
            print("  data-link:", box.get("data-link") if box else None)
        if name == "chi-tiet":
            for row in soup.find_all("tr"):
                cells = row.find_all("td", recursive=False)
                if len(cells) == 2 and not row.find("table"):
                    links = [a["href"] for a in cells[1].find_all("a", href=True)][:6]
                    print(" ", " ".join(cells[0].get_text(" ").split())[:40], "|",
                          " ".join(cells[1].get_text(" ").split())[:200], links)


COMMANDS = {"update": cmd_update, "build": cmd_build, "probe": cmd_probe}

if __name__ == "__main__":
    COMMANDS[sys.argv[1] if len(sys.argv) > 1 else "update"]()
