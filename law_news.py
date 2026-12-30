"""Weekly email about Vietnamese legal documents that take effect soon.

    python law_news.py check      # can this machine read the government site?
    python law_news.py due        # GitHub Actions: is this week's email still to do?
    python law_news.py generate   # read new documents, write ./email/ if there is news
    python law_news.py digest     # save it to docs/digest.json and remember what was told
    python law_news.py send       # send ./email/ and remember what was told

Since 30/12/2026 the workflow runs `digest`, not `send`: the week's news goes in
the "Tổng hợp buổi sáng" email of emailer-dashboard, the morning after the
weekly run, with no email of its own. `send` is kept for an email sent by hand.

Source: vanban.chinhphu.vn (Cổng Thông tin điện tử Chính phủ). Everything in
the email is quoted from the site or from the document itself; nothing is
summarised. See README.md.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import formataddr
from html import escape
from urllib.parse import parse_qs, urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

import botkit
import law_text
import ocr_repair

SITE = "https://vanban.chinhphu.vn"
LISTS = {  # each shows the 50 newest documents
    # By issuer: the list by type is half promulgation orders, so it holds fewer laws.
    "văn bản của Quốc hội": f"{SITE}/he-thong-van-ban?classid=1&mode=1&orggroupid=1",
    "nghị định": f"{SITE}/he-thong-van-ban?classid=1&mode=1&typegroupid=4",
    "thông tư": f"{SITE}/he-thong-van-ban?classid=1&mode=1&typegroupid=6",
    "quyết định của Thủ tướng": f"{SITE}/he-thong-van-ban?classid=1&mode=1&orggroupid=3",
}
FILE_HOST = "datafiles.chinhphu.vn"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; law-news-emailer; weekly)", "Accept-Language": "vi"}

CONFIG_FILE = "config.json"
STATE_FILE = os.path.join("state", "documents.json")
WEEK_FILE = os.path.join("state", "week_done.json")
STATUS_FILE = os.path.join("state", "status.json")
LATEST_FILE = "latest.json"
EMAIL_DIR = "email"

JUST_IN_EFFECT_DAYS = 14   # a document first seen this long after its date is still told
PAUSE = 1.5                # seconds between requests
MAX_PDF_BYTES = 60_000_000
MAX_PAGES = 200            # per document
READ_BETTER_SECONDS = 3600  # after this long, the rest of the re-reading waits
PAGE_BUDGET = 1500         # scanned pages per run; the rest wait for the next run
MAX_ATTEMPTS = 3           # tries at a document's PDF, one per run
OCR_WORKERS = os.cpu_count() or 2
STARTED = time.monotonic()
# Raise this when reading gets better: scans with a date still to come are
# then read again, so the reminder doesn't repeat the old reading's slips.
READER = 4

# Laws, decrees, circulars and the Prime Minister's numbered decisions. This
# leaves out promulgation orders (L-CTN), provincial decisions and plans.
NUMBER = re.compile(r"^\d+[a-z]?/\d{4}/(?:QH\d{2}|UBTVQH\d{2}|NĐ-CP|QĐ-TTg|TT-[A-ZĐ]+|TTLT-[A-ZĐ-]+)$")


class SourceError(Exception):
    """The site could not be read; the message says why, for a person."""


def today():
    return datetime.now(ZoneInfo(os.environ.get("TIMEZONE") or "Asia/Ho_Chi_Minh")).date()


def previewing():
    """True for a run that writes the email but must not send it."""
    return os.environ.get("PREVIEW") == "true"


# --- Reading the site ----------------------------------------------------------


def fetch(url, label, attempts=3):
    """GET url, or raise SourceError saying which kind of failure it was."""
    host = urlparse(url).hostname
    try:
        resp = botkit.http_get(url, headers=HEADERS, timeout=[30, 60, 90], attempts=attempts, wait=15, label=label)
    except requests.exceptions.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        if code in (401, 403, 406, 418, 429, 451):
            raise SourceError(f"{host} từ chối máy này (HTTP {code}) khi đọc {label}.") from e
        raise SourceError(f"{host} báo lỗi HTTP {code} khi đọc {label}.") from e
    except requests.exceptions.SSLError as e:
        raise SourceError(f"Chứng chỉ bảo mật của {host} không hợp lệ khi đọc {label}.") from e
    except requests.exceptions.Timeout as e:
        raise SourceError(f"{host} không trả lời (hết giờ chờ) khi đọc {label}. "
                          "Có thể cổng chặn máy ở nước ngoài.") from e
    except requests.exceptions.RequestException as e:
        raise SourceError(f"Không kết nối được {host} khi đọc {label} ({type(e).__name__}). "
                          "Có thể cổng chặn máy ở nước ngoài.") from e
    time.sleep(PAUSE)
    return resp


def parse_vn_date(text):
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", text or "")
    try:
        return date(int(m[3]), int(m[2]), int(m[1])) if m else None
    except ValueError:
        return None


def doc_id(href):
    value = parse_qs(urlparse(href or "").query).get("docid", [""])[0]
    return value if value.isdigit() else None


def own_text(node):
    return law_text.clean(" ".join(node.get_text(" ").split()))


def is_pdf(url):
    parts = urlparse(url)
    return parts.scheme == "https" and parts.hostname == FILE_HOST and parts.path.lower().endswith(".pdf")


def parse_number(cell, issued):
    """"452/2026/NĐ-CP" from the first cell, which also holds the issue date
    for narrow screens ("452/2026/NĐ-CP 23/12/2026")."""
    text = cell.replace("\u200b", "").strip()
    if issued:
        text = text.replace(issued, " ")
    return re.sub(r"\s+", "", re.sub(r"(?<!\d)\d{1,2}[/-]\d{1,2}[/-]\d{4}\b", " ", text))


def recognised(docs, label):
    """The documents whose number is one the bot follows. None at all means
    the page has changed, not that there is no news."""
    good = [d for d in docs if NUMBER.match(d["number"])]
    if not docs:
        raise SourceError(f"Trang danh sách {label} mở được nhưng không thấy bảng văn bản "
                          "(cổng đổi giao diện, hoặc trả về một trang chặn).")
    if not good:
        raise SourceError(f"Danh sách {label} có {len(docs)} văn bản nhưng không đọc được số hiệu nào, "
                          f"ví dụ {docs[0]['number']!r}. Cổng có thể đã đổi giao diện.")
    return good


def parse_list(html):
    """[{id, number, issued, title, pdf}] from a document list page."""
    docs, seen = [], set()
    soup = BeautifulSoup(html, "html.parser")
    for link in soup.find_all("a", href=True):
        docid = doc_id(link["href"])
        row = link.find_parent("tr")
        if not docid or docid in seen or row is None:
            continue
        cells = row.find_all("td", recursive=False)
        if len(cells) < 3:
            continue
        issued = parse_vn_date(own_text(cells[1]))
        number = parse_number(own_text(cells[0]), own_text(cells[1]))
        titles = [own_text(a) for a in cells[2].find_all("a", href=True) if doc_id(a["href"]) == docid]
        if not issued or not any(titles) or "/" not in number:
            continue
        seen.add(docid)
        pdfs = [u for a in cells[2].find_all("a", href=True) if is_pdf(u := urljoin(SITE, a["href"]))]
        docs.append({"id": docid, "number": number, "issued": issued.isoformat(),
                     "title": max(titles, key=len), "pdf": main_pdf(pdfs)})
    return docs


def main_pdf(urls):
    """The document itself comes first and is the signed copy; the rest are
    annexes and forms."""
    signed = [u for u in urls if ".signed.pdf" in u.lower()]
    return (signed or urls or [None])[0]


def parse_detail(html):
    """{label: value} from a document's own page, plus "pdf"."""
    soup = BeautifulSoup(html, "html.parser")
    info, pdfs = {}, []
    for row in soup.find_all("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 2 or row.find("table"):
            continue
        label = own_text(cells[0]).rstrip(":")
        if label and len(label) < 40:
            info.setdefault(label, own_text(cells[1]))
            if label.startswith("Tài liệu"):
                pdfs += [u for a in cells[1].find_all("a", href=True) if is_pdf(u := urljoin(SITE, a["href"]))]
    info["pdf"] = main_pdf(pdfs)
    return info


def detail_url(docid):
    return f"{SITE}/?pageid=27160&docid={docid}"


def kind_of(doc):
    """The National Assembly numbers its laws and its resolutions separately
    but alike (62/2026/QH16 is both), so there the title decides."""
    number, title = doc["number"], doc["title"].lower()
    if "QH" in number.split("/")[-1]:
        return next((k for k in ("Bộ luật", "Luật", "Pháp lệnh") if title.startswith(k.lower())), "Nghị quyết")
    return {"NĐ": "Nghị định", "TT": "Thông tư", "QĐ": "Quyết định"}[number.split("/")[-1][:2]]


# --- Reading the document ------------------------------------------------------


def run(cmd, timeout=300):
    return subprocess.run(cmd, check=True, capture_output=True, timeout=timeout).stdout


def page_count(pdf):
    m = re.search(rb"^Pages:\s+(\d+)", run(["pdfinfo", pdf]), re.M)
    return int(m[1]) if m else 0


def ocr_page(pdf, page, dpi=200, psm=4):
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "p")
        run(["pdftoppm", "-r", str(dpi), "-gray", "-png", "-singlefile", "-f", str(page), "-l", str(page), pdf, base])
        env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
        out = subprocess.run(["tesseract", base + ".png", "-", "-l", "vie", "--psm", str(psm), "--dpi", str(dpi)],
                             check=True, capture_output=True, timeout=300, env=env)
        return out.stdout.decode("utf-8", "replace")


def read_pdf(pdf):
    """{"pages": [text], "scanned": bool}. Scans go through OCR."""
    count = min(page_count(pdf), MAX_PAGES)
    text = run(["pdftotext", "-layout", "-l", str(count), pdf, "-"]).decode("utf-8", "replace")
    pages = text.split("\f")[:count]
    letters = sum(len(re.findall(r"\w", p)) for p in pages)
    # A scan often carries a short digital signature stamp: that isn't its text.
    if count and letters / count > 400 and re.search(r"Điều\s+\d", law_text.clean(text)):
        return {"pages": pages, "scanned": False}
    with ThreadPoolExecutor(OCR_WORKERS) as pool:
        return {"pages": list(pool.map(lambda n: ocr_page(pdf, n), range(1, count + 1))), "scanned": True}


def quoted_pages(pages):
    """The pages the email quotes: about taking effect, and the opening ones."""
    numbers = [n for n, text in enumerate(pages) if "co hieu luc" in law_text.fold(" ".join(text.split()))][-8:]
    numbers = numbers or list(range(len(pages)))[-4:]
    return numbers, sorted({*numbers, *range(min(4, len(pages)))})


def read_again(pdf, pages, title, issued, kind):
    """Read the quoted pages twice more, larger. Returns (second, best): the
    effective clause as the second reading alone has it (OCR rarely makes the
    same slip twice, so a date both readings agree on is safe), and the text
    put together from all three readings, for quoting."""
    about_effect, quoted = quoted_pages(pages)
    with ThreadPoolExecutor(OCR_WORKERS) as pool:
        larger = {psm: pool.map(lambda n, psm=psm: ocr_page(pdf, n + 1, dpi=300, psm=psm), quoted) for psm in (6, 4)}
        block, column = (dict(zip(quoted, larger[psm])) for psm in (6, 4))
    second = law_text.effective_clause(
        "\n".join(block[n] if n in about_effect else text for n, text in enumerate(pages)), issued, kind)
    usage = ocr_repair.Usage(f"{title}\n" + "\n".join(pages))
    best = [ocr_repair.merge([text, block[n], column[n]], usage) if n in block else text for n, text in enumerate(pages)]
    return second, ocr_repair.polish("\n".join(best), usage)


def read_document(doc, pdf_path):
    """Add what the PDF says to doc: dates, the effective clause, the scope."""
    issued = date.fromisoformat(doc["issued"])
    listed = date.fromisoformat(doc["listed"]) if doc.get("listed") else None
    result = read_pdf(pdf_path)
    text = "\n".join(result["pages"])
    clause = law_text.effective_clause(text, issued, kind_of(doc))
    for key in ("article", "quotes", "parts", "main", "illegible"):
        doc.pop(key, None)  # from an earlier reading
    doc["scanned"] = result["scanned"]
    best = text
    safe = {p["date"] for p in clause["parts"]} if clause else set()
    if result["scanned"]:
        second, best = read_again(pdf_path, result["pages"], doc["title"], issued, kind_of(doc))
        safe = (safe & {p["date"] for p in second["parts"]} if second else set()) | {listed}
        # Keep the reading that lost the least.
        clause = max((c for c in (clause, second) if c),
                     key=lambda c: (len(c["parts"]), -c["illegible"]), default=None)
        # Quote the three readings put together, if they say the same dates.
        joined = law_text.effective_clause(best, issued, kind_of(doc))
        if clause and joined and all(joined[k] == clause[k] for k in ("article", "main", "illegible")) \
                and [p["date"] for p in joined["parts"]] == [p["date"] for p in clause["parts"]]:
            clause = joined
    doc["scope"] = law_text.scope(best)
    doc["reader"] = READER
    if clause:
        doc["illegible"] = clause["illegible"]
        doc["article"], doc["quotes"] = clause["article"], clause["quotes"]
        doc["parts"] = [{"date": p["date"].isoformat(), "text": p["text"], "sure": p["date"] in safe}
                        for p in clause["parts"]]
        doc["main"] = clause["main"].isoformat() if clause["main"] else None
    doc["check"] = date_check(doc)
    return len(result["pages"]) if result["scanned"] else 0


def date_check(doc):
    """How the site's effective date compares with the document's own clause."""
    dates = {p["date"] for p in doc.get("parts", [])}
    if not dates:
        return "chua_doc"
    if not doc.get("listed"):
        return "chi_ban_goc"
    return "khop" if doc["listed"] in dates else "khac"


def effect_days(doc):
    """{day: sure} on which something in this document starts to apply."""
    days = {p["date"]: p["sure"] for p in doc.get("parts", [])}
    if doc.get("listed"):
        days[doc["listed"]] = True if doc["check"] == "khop" else days.get(doc["listed"], False)
    return days


# --- Collecting ----------------------------------------------------------------


def load_config():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)


def topic_of(title, config):
    """The first topic one of whose phrases is in the title, or None."""
    low = law_text.clean(title).lower()
    if any(law_text.clean(x).lower() in low for x in config.get("loai_tru", [])):
        return None
    for topic, phrases in config["chu_de"].items():
        if any(re.search(rf"(?<!\w){re.escape(law_text.clean(p).lower())}(?!\w)", low) for p in phrases):
            return topic
    return None


def collect(state, config):
    """Read the lists, then each new document on the chosen topics. Returns
    the notes the email should carry about anything that could not be read."""
    notes, found, failures = [], {}, []
    lists = state["lists"] = {}  # for the run's log and state/status.json
    last_run = state.get("last_run")
    for label, url in LISTS.items():
        try:
            docs = parse_list(fetch(url, f"danh sách {label}").text)
            good = recognised(docs, label)
        except SourceError as e:
            print(f"::warning::{e}")
            failures.append(e)
            notes.append(f"Tuần này chưa đọc được danh sách {label}.")
            continue
        chosen = sum(bool(topic_of(d["title"], config)) for d in good)
        lists[label] = {"rows": len(docs), "followed": len(good), "on_topic": chosen}
        print(f"{label}: {lists[label]}, {docs[-1]['issued']} to {docs[0]['issued']}")
        if last_run and min(d["issued"] for d in docs) > last_run:
            notes.append(f"Danh sách {label} dài hơn 50 văn bản kể từ lần đọc trước, có thể sót văn bản cũ hơn.")
        found.update({d["id"]: d for d in good})
    if len(failures) == len(LISTS):
        raise failures[0]

    known = state.setdefault("documents", {})
    for docid, d in found.items():
        topic = topic_of(d["title"], config)
        if topic and docid not in known:
            known[docid] = {**d, "topic": topic, "tries": 0, "check": "chua_doc", "told": False, "reminded": []}

    budget = PAGE_BUDGET
    # Not read yet, or read but at odds with the site: that one gets a second try.
    waiting = [d for d in known.values() if (not d.get("read") and d["tries"] < MAX_ATTEMPTS)
               or (d["check"] == "khac" and d["tries"] < 2 and not d["told"])]
    for doc in sorted(waiting, key=lambda d: d["issued"], reverse=True):
        if budget <= 0:
            notes.append("Còn văn bản chưa đọc kịp, bot sẽ đọc tiếp ở lần chạy sau.")
            break
        doc["tries"] += 1
        try:
            info = parse_detail(fetch(detail_url(doc["id"]), f"trang của {doc['number']}").text)
            listed = parse_vn_date(info.get("Ngày có hiệu lực"))
            doc["listed"] = listed.isoformat() if listed else None
            doc["pdf"] = info["pdf"] or doc["pdf"]
            if not doc["pdf"]:
                raise SourceError(f"{doc['number']} không có tệp PDF.")
            budget -= read_pdf_of(doc)
            doc["read"] = True
            print(f"  {doc['number']}: {doc['check']}, {sorted(effect_days(doc))}")
        except (SourceError, subprocess.SubprocessError) as e:
            print(f"::warning::{doc['number']}: {e}")
    if budget > 0:
        read_better(known, budget)
    state["last_run"] = today().isoformat()
    return notes


def read_better(known, budget):
    """Read again the scans an older version of the reader read, if they will
    be quoted in a later email. What was read before stays unless this reading
    finds the same dates."""
    day = today().isoformat()
    old = [d for d in known.values() if d.get("read") and d.get("scanned") and d.get("reader", 0) < READER
           and any(x >= day and x not in d["reminded"] for x in effect_days(d))]
    for doc in sorted(old, key=lambda d: min(x for x in effect_days(d) if x >= day)):
        if budget <= 0 or time.monotonic() - STARTED > READ_BETTER_SECONDS:
            break
        fresh = json.loads(json.dumps(doc))
        try:
            budget -= read_pdf_of(fresh)
        except (SourceError, subprocess.SubprocessError) as e:
            print(f"::warning::{doc['number']} (đọc lại): {e}")
            continue
        same = effect_days(fresh) == effect_days(doc)
        print(f"  {doc['number']}: read again, {'better text' if same else 'other dates, kept the first reading'}")
        doc.update(fresh if same else {**repaired(doc), "reader": READER})


def repaired(doc):
    """The quotes of a scan an older reader read, with the slips that have
    only one possible reading put right."""
    fix = ocr_repair.Usage()
    return {"quotes": [ocr_repair.polish(q, fix) for q in doc.get("quotes", [])],
            "scope": [[label, ocr_repair.polish(q, fix)] for label, q in doc.get("scope", [])]}


def read_pdf_of(doc):
    """Download doc's PDF and read it. Returns the number of scanned pages."""
    resp = fetch(doc["pdf"], f"tệp PDF của {doc['number']}")
    if not resp.content.startswith(b"%PDF") or len(resp.content) > MAX_PDF_BYTES:
        raise SourceError(f"Tệp của {doc['number']} không phải PDF đọc được.")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "doc.pdf")
        with open(path, "wb") as f:
            f.write(resp.content)
        return read_document(doc, path)


# --- Choosing what to tell -----------------------------------------------------


def choose(documents, config, now):
    """Split the untold news into the email's sections.

    Each document is told once when it is first seen, and each of its dates
    once more in the days before it."""
    ahead = (now + timedelta(days=config["so_ngay_bao_truoc"])).isoformat()
    day, back = now.isoformat(), (now - timedelta(days=JUST_IN_EFFECT_DAYS)).isoformat()
    news = {"soon": [], "just": [], "later": [], "unknown": [], "old": []}
    for doc in documents.values():
        days = sorted(effect_days(doc))
        near = [d for d in days if day <= d <= ahead and d not in doc["reminded"]]
        if near:
            news["soon"].append((near[0], near, doc))
        elif doc["told"]:
            continue
        elif not days:
            if doc.get("read") or doc["tries"] >= MAX_ATTEMPTS:
                news["unknown"].append(("", [], doc))
        elif future := [d for d in days if d > ahead]:
            news["later"].append((future[0], future, doc))
        elif days[-1] >= back:
            news["just"].append((days[-1], days[-1:], doc))
        else:
            news["old"].append((days[-1], days, doc))
    for items in news.values():
        items.sort(key=lambda x: (x[0], x[2]["number"]))
    return news


# --- The email -----------------------------------------------------------------

INK, TEAL, RULE = "#14161a", "#0b5d63", "#cfdcdc"
WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật"]


def short(day, now):
    d = date.fromisoformat(day)
    return f"{d.day}/{d.month}" if d.year == now.year or 0 <= (d - now).days < 60 else f"{d.day}/{d.month}/{d.year}"


def kind_and_number(doc):
    return f"{kind_of(doc)} {doc['number']}"


def date_note(doc, days):
    """What a reader must know about how far to trust this document's date."""
    if doc["check"] == "chua_doc":
        return "Ngày lấy từ trang thông tin của cổng; bot chưa đọc được điều khoản hiệu lực trong bản gốc."
    if doc["check"] == "khac":
        listed, own = parse_iso(doc["listed"]), ", ".join(parse_iso(p["date"]) for p in doc["parts"])
        return f"Hai nguồn khác nhau: trang thông tin ghi {listed}, bản gốc đọc được {own}. Hãy mở văn bản gốc."
    unsure = [parse_iso(d) for d in days if not effect_days(doc).get(d)]
    if unsure:
        return f"Ngày {', '.join(unsure)} do máy đọc từ bản quét, chưa chắc đúng. Hãy mở văn bản gốc."
    if doc.get("illegible"):
        return "Điều khoản hiệu lực còn một mốc ngày mà máy không đọc được. Hãy mở văn bản gốc."
    return ""


def parse_iso(day):
    return date.fromisoformat(day).strftime("%d/%m/%Y") if day else "không rõ"


def part_only(doc, day):
    """True when this date is for part of the document, not the main one."""
    main = doc.get("main") or doc.get("listed")
    return bool(main and day and day != main and len(effect_days(doc)) > 1 and doc["check"] != "khac")


def excerpts(doc):
    """[(label, [quote])] shown under a document."""
    out = []
    if doc.get("scanned") and doc.get("reader", 0) < READER:  # not read again yet
        doc = {**doc, **repaired(doc)}
    if doc.get("quotes"):
        out.append((f"Hiệu lực (Điều {doc['article']})", [law_text.shorten(q) for q in doc["quotes"][:5]]))
    for label, quote in doc.get("scope", []):
        # The articles of an amending document only say "Sửa đổi Điều 14".
        if not (label == "Các điều" and law_text.fold(quote).startswith("dieu 1. sua do")):
            out.append((label, [re.sub(r"\s+\d{1,2}\.(?= \[…\]$)", "", quote)]))
    return out


def unreadable_spots(news):
    """[(doc, n)]: the documents whose text in this email holds [?], the
    numbers no two OCR readings agreed on, in the email's order. Counted in
    what the email shows: the title, and the quotes under a full entry."""
    out, seen = [], set()
    for key in ("soon", "just", "later", "unknown"):
        for _, _, doc in news[key]:
            if doc["id"] in seen:
                continue
            seen.add(doc["id"])
            shown = [doc["title"]]
            if key in ("soon", "just"):  # rows in the other sections show only the title
                shown += [q for _, quotes in excerpts(doc) for q in quotes]
            n = sum(x.count(ocr_repair.UNREADABLE) for x in shown)
            if n:
                out.append((doc, n))
    return out


def unreadable_line(spots):
    """The sentence that counts the [?] in the email, or "" when there are none."""
    if not spots:
        return ""
    total = sum(n for _, n in spots)
    which = ", ".join(f"{kind_and_number(doc)} ({n} chỗ)" for doc, n in spots)
    return (f"Có {total} chỗ [?] (chữ số máy đọc chưa chắc) ở {len(spots)} văn bản: {which}. "
            "Nên mở bản gốc của các văn bản này trước khi dùng.")


def subject_line(news, now):
    soon = news["soon"]
    if soon:
        first, last = short(soon[0][0], now), short(soon[-1][0], now)
        when = f"từ {first} đến {last}" if first != last else f"từ {first}"
        return f"Luật mới: {len(soon)} văn bản áp dụng {when}"
    fresh = len(news["just"]) + len(news["later"]) + len(news["unknown"])
    return f"Luật mới: {fresh} văn bản vừa ban hành"


def build(news, notes, config, now):
    """(subject, html, text)"""
    subject = subject_line(news, now)
    p, t = [], []
    p.append(f'''<!doctype html><html lang="vi"><head><meta charset="utf-8"></head><body style="margin:0;padding:16px;background:#e6eeee;color:{INK};font:16px/1.55 Arial,Helvetica,sans-serif">
<div style="max-width:640px;margin:0 auto;background:#ffffff">
<div style="background:{TEAL};color:#ffffff;padding:24px"><div style="font-size:14px">Luật mới mỗi tuần, {WEEKDAYS[now.weekday()].lower()} {now:%d/%m/%Y}</div>
<div style="font-size:26px;font-weight:bold;line-height:1.25;margin-top:8px">{escape(subject.removeprefix("Luật mới: ").capitalize())}</div></div>
<div style="padding:4px 24px 20px">''')
    t.append(f"{subject}\n{now:%d/%m/%Y}")
    spots = unreadable_spots(news)
    if spots:
        which = ", ".join(f'<a href="{detail_url(doc["id"])}" style="color:{TEAL}">{escape(kind_and_number(doc))}</a> ({n} chỗ)'
                          for doc, n in spots)
        total = sum(n for _, n in spots)
        p.append(f'<div style="font-size:14px;margin-top:16px;padding:8px 10px;background:#fff4cf">Có {total} chỗ [?] '
                 f'(chữ số máy đọc chưa chắc) ở {len(spots)} văn bản: {which}. Nên mở bản gốc của các văn bản này trước khi dùng.</div>')
        t.append(f"! {unreadable_line(spots)}")

    def heading(title):
        p.append(f'<h2 style="margin:24px 0 10px;font:bold 21px/1.25 Arial,Helvetica,sans-serif;color:{TEAL}">{title}</h2>')
        t.append(f"\n== {title} ==")

    def block(first, days, doc):
        note, link = date_note(doc, days), detail_url(doc["id"])
        when = date.fromisoformat(first)
        p.append(f'''<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="width:100%;table-layout:fixed;border-top:1px solid {RULE}"><tr>
<td width="76" valign="top" style="width:76px;vertical-align:top;padding:14px 10px 14px 0"><div style="font-size:25px;line-height:1.1;font-weight:bold;color:{TEAL}">{short(first, now)}</div><div style="font-size:13px;color:#4a5558">{WEEKDAYS[when.weekday()]}</div></td>
<td valign="top" style="vertical-align:top;overflow-wrap:break-word;padding:14px 0"><div style="font-size:17px;font-weight:bold;line-height:1.35">{escape(doc["title"])}</div>
<div style="font-size:14px;margin-top:4px"><a href="{link}" style="color:{TEAL}">{escape(kind_and_number(doc))}</a>, ban hành {parse_iso(doc["issued"])}</div>''')
        t.append(f"\n[{short(first, now)}] {doc['title']}\n{kind_and_number(doc)}, ban hành {parse_iso(doc['issued'])}\n{link}")
        if note:
            p.append(f'<div style="font-size:14px;margin-top:8px;padding:8px 10px;background:#fff4cf">{escape(note)}</div>')
            t.append(f"! {note}")
        if part_only(doc, first):
            line = f"Từ {parse_iso(first)} chỉ một phần văn bản có hiệu lực. Ngày chính là {parse_iso(doc.get('main') or doc['listed'])}."
            p.append(f'<div style="font-size:15px;margin-top:8px">{line}</div>')
            t.append(line)
        for label, quotes in excerpts(doc):
            lines = "".join(f'<div style="margin-top:4px">{escape(q)}</div>' for q in quotes)
            p.append(f'<div style="font-size:15px;margin-top:10px"><b>{escape(label)}</b>{lines}</div>')
            t.append(f"{label}:\n" + "\n".join(f"  {q}" for q in quotes))
        p.append("</td></tr></table>")

    def row(first, days, doc):
        note, link = date_note(doc, days[:1]), detail_url(doc["id"])
        label = short(first, now) if first else "?"
        title = doc["title"] + (" (một phần văn bản)" if part_only(doc, first) else "")
        p.append(f'''<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="width:100%;table-layout:fixed;border-top:1px solid {RULE};font-size:15px"><tr>
<td width="76" valign="top" style="width:76px;vertical-align:top;padding:9px 10px 9px 0;font-weight:bold;color:{TEAL}">{label}{"*" if note and first else ""}</td>
<td valign="top" style="vertical-align:top;overflow-wrap:break-word;padding:9px 0">{escape(title)} <a href="{link}" style="color:{TEAL};font-size:14px">{escape(kind_and_number(doc))}</a></td></tr></table>''')
        t.append(f"- {label}{'*' if note and first else ''}: {title} ({kind_and_number(doc)}) {link}")
        return bool(note and first)

    starred = False
    if news["soon"]:
        heading("Sắp có hiệu lực")
        for item in news["soon"]:
            block(*item)
    if news["just"]:
        heading("Vừa có hiệu lực")
        for item in news["just"]:
            block(*item)
    if news["later"]:
        heading("Mới ban hành, áp dụng sau")
        starred = any([row(*item) for item in news["later"]])
    if news["unknown"]:
        heading("Chưa rõ ngày hiệu lực")
        for item in news["unknown"]:
            row(*item)

    foot = list(notes)
    if starred:
        foot.append("* Ngày chưa đối chiếu được giữa trang thông tin và bản gốc.")
    foot.append("Các đoạn trên trích từ văn bản, không phải tóm tắt. Phần lớn văn bản là bản quét nên chữ do máy đọc và "
                "máy sửa lỗi dấu, vẫn có thể sai; […] và [?] là chỗ máy không đọc được. Khi cần dùng, hãy đọc văn bản gốc. Đây không phải tư vấn pháp lý.")
    foot.append(f"Chủ đề đang theo dõi: {', '.join(config['chu_de'])}. Sửa trong config.json.")
    foot.append("Nguồn: www.chinhphu.vn.")
    p.append('<div style="margin-top:22px;padding-top:12px;border-top:1px solid ' + RULE + ';font-size:13px;color:#4a5558">'
             + "".join(f'<p style="margin:0 0 8px">{escape(x)}</p>' for x in foot) + "</div></div></div></body></html>")
    t.append("\n" + "\n".join(foot))
    return subject, "\n".join(p), "\n".join(t)


# --- The morning summary ---------------------------------------------------------

DIGEST_SECTIONS = (("soon", "Sắp có hiệu lực"), ("just", "Vừa có hiệu lực"),
                   ("later", "Mới ban hành, áp dụng sau"), ("unknown", "Chưa rõ ngày hiệu lực"))


def digest_parts(news, notes, now):
    """(blocks, text, note): the week's news for emailer-dashboard's morning
    summary (docs/digest.json). One list per section of the email: the
    document, linked to its page, with its number and date; the quotes stay
    out, as they would make the summary too long."""
    blocks, text = [], []
    line = unreadable_line(unreadable_spots(news))
    if line:
        blocks.append({"type": "lines", "lines": [line]})
        text.append(line)
    for key, title in DIGEST_SECTIONS:
        items = []
        for first, days, doc in news[key]:
            label = short(first, now) if first else "chưa rõ ngày"
            name = doc["title"] + (" (một phần văn bản)" if part_only(doc, first) else "")
            note = date_note(doc, days[:1])
            items.append({"title": name, "url": detail_url(doc["id"]),
                          "meta": f"{kind_and_number(doc)}, {label}" + ("*" if note and first else "")})
            text.append(f"{label}: {name} ({kind_and_number(doc)}) {detail_url(doc['id'])}")
        if items:
            blocks.append({"type": "links", "heading": title, "items": items})
    foot = list(notes) + ["* Ngày chưa đối chiếu được giữa trang thông tin và bản gốc, hoặc do máy đọc từ bản quét. "
                          "Bấm vào văn bản để đọc bản gốc. Nguồn: www.chinhphu.vn. Đây không phải tư vấn pháp lý."]
    return blocks, text, " ".join(foot)


def remember_told(meta):
    """Mark what the week's email or summary told, once it is out."""
    state = botkit.load_json(STATE_FILE) or {"documents": {}}
    for docid in meta["told"]:
        state["documents"][docid]["told"] = True
    for docid, days in meta["reminded"]:
        state["documents"][docid]["reminded"] += days
    botkit.save_json(STATE_FILE, state)


# --- Commands ------------------------------------------------------------------


def week_of(day):
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def mark_week(now):
    botkit.save_json(WEEK_FILE, {"week": week_of(now), "date": now.isoformat()})


def summary(line):
    """Print a line, and show it on the run's page on GitHub."""
    print(line)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n\n")


def cmd_due():
    done = (botkit.load_json(WEEK_FILE) or {}).get("week") == week_of(today())
    due = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch" or not done
    print("due" if due else "This week's bulletin is already done.")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"due={'true' if due else 'false'}\n")


def cmd_check():
    """One list, one page and the start of one PDF, with a plain verdict."""
    try:
        docs = recognised(parse_list(fetch(LISTS["nghị định"], "danh sách nghị định", attempts=2).text), "nghị định")
        info = parse_detail(fetch(detail_url(docs[0]["id"]), "trang chi tiết", attempts=2).text)
        if not info.get("Ngày có hiệu lực"):
            raise SourceError("Trang chi tiết mở được nhưng không thấy dòng Ngày có hiệu lực.")
        pdf = info["pdf"] or docs[0]["pdf"]
        if not pdf or not fetch(pdf, "tệp PDF", attempts=2).content.startswith(b"%PDF"):
            raise SourceError("Không tải được tệp PDF của văn bản.")
    except SourceError as e:
        summary(f"❌ Kiểm tra nguồn: {e}")
        last_try = (os.environ.get("LAST_TRY") or "true").lower() == "true"
        print(f"::{'error' if last_try else 'warning'} title=Không đọc được cổng Chính phủ::{e}")
        botkit.save_json(STATUS_FILE, {"status": "loi", "message": str(e), "date": today().isoformat()})
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write("ok=false\n")
        sys.exit(1 if last_try else 0)
    summary(f"✅ Kiểm tra nguồn: đọc được {len(docs)} nghị định, mới nhất là {docs[0]['number']}, và tệp PDF của nó.")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("ok=true\n")


def cmd_generate():
    shutil.rmtree(EMAIL_DIR, ignore_errors=True)
    config, now = load_config(), today()
    state = botkit.load_json(STATE_FILE) or {}
    try:
        notes = collect(state, config)
    except SourceError as e:
        summary(f"❌ {e}")
        botkit.save_json(STATUS_FILE, {"status": "loi", "message": str(e), "date": now.isoformat()})
        sys.exit(1)
    news = choose(state["documents"], config, now)
    for _, _, doc in news["old"]:  # already in force before the bot first saw it
        doc["told"] = True
    lists = state.pop("lists")
    botkit.save_json(STATE_FILE, state)
    counts = {k: len(v) for k, v in news.items()}
    botkit.save_json(STATUS_FILE, {"status": "ok", "date": now.isoformat(),
                                   "documents": len(state["documents"]), "lists": lists, "news": counts, "notes": notes})
    told = [x for k in ("soon", "just", "later", "unknown") for x in news[k]]
    if not told:
        summary("Tuần này không có văn bản mới trong các chủ đề đang theo dõi, nên không gửi email.")
        if not previewing():
            mark_week(now)
        return
    subject, html, text = build(news, notes, config, now)
    os.makedirs(EMAIL_DIR, exist_ok=True)
    for name, content in (("subject.txt", subject), ("body.html", html), ("body.txt", text)):
        with open(os.path.join(EMAIL_DIR, name), "w", encoding="utf-8") as f:
            f.write(content)
    botkit.save_json(os.path.join(EMAIL_DIR, "meta.json"), {
        "told": [doc["id"] for _, _, doc in told],
        "reminded": [[doc["id"], days] for _, days, doc in news["soon"]]})
    blocks, lines, note = digest_parts(news, notes, now)
    botkit.save_json(os.path.join(EMAIL_DIR, "digest.json"), {"blocks": blocks, "text": lines, "note": note})
    summary(f"Email đã soạn: {subject} ({counts})")
    if line := unreadable_line(unreadable_spots(news)):
        summary(line)


def cmd_send():
    if previewing():
        print("A preview: nothing is sent.")
        return
    draft = botkit.read_draft(EMAIL_DIR)
    if draft["meta"] is None:
        print("No email was generated - nothing to send.")
        return
    sender, password, recipient = botkit.require_env("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "LAW_RECIPIENT")
    recipients = botkit.split_recipients(recipient)
    msg = botkit.build_email(draft["subject"], formataddr(("Luật mới", sender)), ", ".join(recipients),
                             draft["text"], draft["html"], charset="utf-8")
    botkit.send_email(msg, sender, password, recipients)
    print(f"Sent to {len(recipients)} recipient(s).")

    # Remember what was told only once the email actually went out.
    remember_told(draft["meta"])
    botkit.save_json(LATEST_FILE, {"subject": draft["subject"], "preview": draft["text"][:1500],
                                   "sent_at": datetime.now(ZoneInfo("UTC")).isoformat(timespec="seconds")})
    mark_week(today())


def cmd_digest():
    """Save the week's news to docs/digest.json for the morning summary
    email, and remember it as told. A week with no news saves nothing: the
    summary then has no law section."""
    if previewing():
        print("A preview: nothing is saved.")
        return
    meta = botkit.load_json(os.path.join(EMAIL_DIR, "meta.json"))
    part = botkit.load_json(os.path.join(EMAIL_DIR, "digest.json"))
    if meta is None or part is None:
        print("No news this week - nothing to save.")
        return
    botkit.save_digest(blocks=part["blocks"], text=part["text"], note=part["note"])
    remember_told(meta)
    mark_week(today())
    summary(f"Đã lưu vào {botkit.DIGEST_FILE} cho email tổng hợp buổi sáng: {len(meta['told'])} văn bản.")


COMMANDS = {"check": cmd_check, "due": cmd_due, "generate": cmd_generate, "digest": cmd_digest, "send": cmd_send}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        sys.exit("Usage: python law_news.py [check|due|generate|digest|send]")
    COMMANDS[sys.argv[1]]()
