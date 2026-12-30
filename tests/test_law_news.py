"""Offline tests. The two HTML files follow the site's page structure with rows
copied from it on 24/12/2026; the JPGs are pieces of real scanned documents."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from datetime import date
from unittest import mock

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import law_news  # noqa: E402
import law_text  # noqa: E402
import ocr_repair  # noqa: E402

DATA = os.path.join(HERE, "data")
CONFIG = json.loads(Path(ROOT, "config.json").read_text(encoding="utf-8"))
HAS_OCR = bool(shutil.which("tesseract") and shutil.which("pdftoppm"))


def data(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return f.read()


def doc(number="1/2026/NĐ-CP", listed="2027-01-05", dates=(), **more):
    parts = [{"date": d, "text": f"Nghị định này có hiệu lực từ {d}.", "sure": True} for d in dates]
    base = {"id": number.split("/")[0], "number": number, "issued": "2026-12-01", "title": f"Về việc {number}",
            "pdf": None, "topic": "Thuế", "tries": 1, "read": True, "told": False, "reminded": [],
            "listed": listed, "parts": parts, "article": "9", "quotes": [p["text"] for p in parts], "scope": []}
    base.update(more)
    base["check"] = law_news.date_check(base)
    return base


class SitePages(unittest.TestCase):
    def test_list(self):
        docs = law_news.parse_list(data("danh-sach.html"))
        self.assertEqual([d["id"] for d in docs], ["220850", "220843", "220839", "220849", "220775"])
        self.assertEqual(docs[2]["number"], "77/2026/TT-BKHCN")
        self.assertEqual(docs[2]["issued"], "2026-12-23")
        self.assertTrue(docs[2]["pdf"].endswith("/77-bkhcn.signed.pdf"))
        self.assertNotIn("Tài liệu", docs[0]["title"])

    def test_number_cell_also_holds_the_date(self):
        # As on the site's narrow layout, found on the first run on GitHub.
        for cell in ("452/2026/NĐ-CP 23/12/2026", "452/2026/NĐ-CP23/12/2026", "452/2026/NĐ-CP"):
            self.assertEqual(law_news.parse_number(cell, "23/12/2026"), "452/2026/NĐ-CP")
        for cell in ("56/2026/QH16 1/12/2026", "56/2026/QH161/12/2026"):
            self.assertEqual(law_news.parse_number(cell, "1/12/2026"), "56/2026/QH16")

    def test_unreadable_numbers_are_an_error_not_an_empty_week(self):
        with self.assertRaisesRegex(law_news.SourceError, "không đọc được số hiệu nào"):
            law_news.recognised([{"number": "???"}], "luật")

    def test_detail(self):
        info = law_news.parse_detail(data("chi-tiet.html"))
        self.assertEqual(info["Số ký hiệu"], "436/2026/NĐ-CP")  # Cyrillic "СР" made Latin
        self.assertEqual(law_news.parse_vn_date(info["Ngày có hiệu lực"]), date(2027, 3, 1))
        self.assertTrue(info["pdf"].endswith("436_2026_ndcp_05122026-signed.signed.pdf"))

    def test_pdf_only_from_the_government_file_host(self):
        self.assertFalse(law_news.is_pdf("https://example.com/a.pdf"))
        self.assertFalse(law_news.is_pdf("http://datafiles.chinhphu.vn/a.pdf"))

    def test_which_numbers_count(self):
        for good in ("47/2026/QH16", "413/2026/NĐ-CP", "57/2026/QĐ-TTg", "113/2026/TT-BGDĐT", "22/2026/TT-BTP"):
            self.assertRegex(good, law_news.NUMBER)
        for bad in ("14/2026/L-CTN", "55/2026/QĐ-UBND", "2371/QĐ-TTg", "09/VBHN-BTC"):
            self.assertNotRegex(bad, law_news.NUMBER)

    def test_topics(self):
        def topic(title):
            return law_news.topic_of(title, CONFIG)
        self.assertEqual(topic("Sửa đổi, bổ sung một số điều của các Nghị định trong lĩnh vực đường bộ"), "Giao thông")
        self.assertEqual(topic("Luật Đất đai"), "Nhà đất và giấy tờ")
        self.assertEqual(topic("Sửa đổi Nghị định quy định về thanh toán không dùng tiền mặt"),
                         "Dữ liệu, mạng và thanh toán")
        self.assertIsNone(topic("Quy định về quản lý thuốc thú y"))
        self.assertIsNone(topic("Quy định yêu cầu kỹ thuật, cấu trúc, định dạng dữ liệu phục vụ kết nối"))


class Text(unittest.TestCase):
    AMENDING = """
Điều 1. Sửa đổi, bổ sung Điều 50 của Luật cũ
“Điều 50. Hiệu lực thi hành
Luật này có hiệu lực thi hành từ ngày 01 tháng 7 năm 2027.”.
Điều 2. Hiệu lực thi hành
1. Luật này có hiệu lực thi hành kể từ ngày 01 tháng 3 năm
2027, trừ quy định tại khoản 2 Điều này.
2. Khoản 3 Điều 1 của Luật này có hiệu lực thi hành từ ngày l0 tháng I0 năm 2026.
3. Nghị định số 5/2020/NĐ-CP hết hiệu lực kể từ ngày 05 tháng 4 năm 2027.
                    CHỦ TỊCH QUỐC HỘI
"""

    def test_split_dates_and_quoted_law(self):
        clause = law_text.effective_clause(self.AMENDING, date(2026, 8, 24))
        self.assertEqual(clause["article"], "2")
        self.assertEqual(clause["main"], date(2027, 3, 1))
        self.assertEqual([p["date"] for p in clause["parts"]], [date(2027, 3, 1), date(2026, 10, 10)])
        self.assertIn("năm 2027, trừ quy định", clause["quotes"][0])

    def test_effective_on_signing(self):
        text = "Điều 9. Điều khoản thi hành\nNghị định này có hiệu lực thi hành kể từ ngày ký ban hành.\n"
        self.assertEqual(law_text.effective_clause(text, date(2026, 12, 22))["main"], date(2026, 12, 22))

    def test_transitional_wording_is_not_a_date(self):
        text = "Điều 3. Chuyển tiếp\n1. Hồ sơ nhận trước ngày Nghị định này có hiệu lực thi hành thì làm theo quy định cũ.\n"
        self.assertIsNone(law_text.effective_clause(text, date(2026, 12, 22)))

    def test_wrong_marks_and_brackets_from_ocr(self):
        text = ("Điều 44. Hiệu lực thi hành\n1. Luật này có hiệu lực thí hành từ ngày 01 tháng 7 năm 2027.\n"
                "2. Việc cấp chứng thư được thực hiện từ ngày 0] tháng 3 năm 2027.\n")
        clause = law_text.effective_clause(text, date(2026, 11, 20))
        self.assertEqual([p["date"] for p in clause["parts"]], [date(2027, 7, 1), date(2027, 3, 1)])
        self.assertIn("thí hành", clause["quotes"][0])  # quoted as read, not corrected

    def test_dates_are_shown_in_digits_and_nonsense_lines_are_cut(self):
        text = ("Điều 30. Điều khoản thi hành\n1. Nghị định này có hiệu lực thi hành từ ngày 01 tháng 01 năm 2027.\n"
                "2. Điều 4 có hiệu lực thi hành kể từ ngày l6 tháng I1 năm 2026 và\nZ:CÊG s.xx Wỷốn ng 4 .^T 4xãxsÄ\n")
        clause = law_text.effective_clause(text, date(2026, 11, 16))
        self.assertEqual(clause["quotes"][1],
                         "2. Điều 4 có hiệu lực thi hành kể từ ngày 16 tháng 11 năm 2026 và […]")
        for line in ("TM. CHÍNH PHỦ", "Thuế giá trị gia tăng (VAT) 10%", "Điều 4, 5, 6 và 7 của Nghị định này",
                     "QUỐC HỘI NƯỚC CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", "người khuyết tật, nghiêng nguyện quyết"):
            self.assertFalse(law_text.garbled(line), line)

    def test_an_illegible_date_is_reported(self):
        text = ("Điều 9. Hiệu lực\n1. Nghị định này có hiệu lực từ ngày 01 tháng 3 năm 2027.\n"
                "2. Khoản 2 Điều 5 áp dụng từ ngày 0# tháng 1? năm 2026.\n"
                "3. Tổ chức nộp hồ sơ thực hiện từ ngày Nghị định này có hiệu lực.\n")
        clause = law_text.effective_clause(text, date(2026, 12, 1))
        self.assertEqual((len(clause["parts"]), clause["illegible"], len(clause["quotes"])), (1, 1, 2))
        d = doc(dates=["2027-03-01"], listed="2027-03-01", illegible=1)
        self.assertIn("không đọc được", law_news.date_note(d, ["2027-03-01"]))

    def test_a_form_in_the_annex_is_not_the_documents_own_clause(self):
        # Nghị định 436/2026: its annex is a form for a licensing decision.
        text = ("Điều 31. Hiệu lực thi hành\nNghị định này có hiệu lực thi hành từ ngày 01 tháng 3 năm 2027.\n"
                "Nơi nhận:\nPHỤ LỤC\nĐiều 3. Quyết định này có hiệu lực kể từ ngày ký.....(3)\n")
        self.assertEqual(law_text.effective_clause(text, date(2026, 12, 5), "Nghị định")["main"], date(2027, 3, 1))

    def test_impossible_dates_are_dropped(self):
        text = "Điều 2. Hiệu lực\nThông tư này có hiệu lực từ ngày 31 tháng 02 năm 2027.\n"
        clause = law_text.effective_clause(text, date(2026, 12, 22))
        self.assertEqual((clause["main"], clause["parts"]), (None, []))


@unittest.skipUnless(HAS_OCR, "needs tesseract and poppler-utils")
class RealScans(unittest.TestCase):
    """Whole path on pieces of real scans: PDF -> OCR -> dates -> check."""

    def read(self, *names, issued, listed, **more):
        from subprocess import run
        d = doc(listed=listed, issued=issued, **more)
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "doc.pdf")
            write_image_pdf(pdf, [os.path.join(DATA, n) for n in names])
            self.assertEqual(run(["pdfinfo", pdf], capture_output=True).returncode, 0)
            law_news.read_document(d, pdf)
        return d

    def test_two_dates_in_decree_413(self):
        d = self.read("413-hieu-luc.jpg", issued="2026-11-16", listed="2027-01-01")
        self.assertTrue(d["scanned"])
        self.assertEqual((d["article"], d["check"]), ("30", "khop"))
        self.assertEqual(law_news.effect_days(d), {"2027-01-01": True, "2026-11-16": True})

    def test_decree_418(self):
        d = self.read("424-pham-vi.jpg", "418-hieu-luc.jpg", issued="2026-11-20", listed="2027-01-05")
        self.assertEqual((d["main"], d["check"]), ("2027-01-05", "khop"))
        self.assertEqual([label for label, _ in d["scope"]], ["Phạm vi điều chỉnh (Điều 1)", "Đối tượng áp dụng (Điều 2)"])

    def test_law_43_has_an_earlier_part(self):
        d = self.read("luat43-hieu-luc.jpg", issued="2026-11-20", listed="2027-07-01",
                      number="43/2026/QH16", title="Luật Định danh và xác thực điện tử")
        self.assertEqual(law_news.effect_days(d), {"2027-07-01": True, "2027-03-01": True})

    def test_handwritten_date_falls_back_to_the_site_and_says_so(self):
        d = self.read("113-ngay-viet-tay.jpg", issued="2026-12-22", listed="2027-02-06", number="113/2026/TT-BGDĐT")
        self.assertEqual(d["check"], "chua_doc")
        self.assertIn("chưa đọc được", law_news.date_note(d, ["2027-02-06"]))


def write_image_pdf(path, images):
    """A PDF with one JPEG per page and no text, like the site's scans."""
    objs, kids = [], []
    for img in images:
        raw = Path(img).read_bytes()
        i = next(k for k in range(len(raw)) if raw[k] == 0xFF and raw[k + 1] in (0xC0, 0xC2) and k > 1)
        h, w = int.from_bytes(raw[i + 5:i + 7], "big"), int.from_bytes(raw[i + 7:i + 9], "big")
        pw, ph = w * 72 // 130, h * 72 // 130
        n = 3 + len(objs)
        content = f"q {pw} 0 0 {ph} 0 0 cm /I Do Q".encode()
        kids.append(n)
        objs += [f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {pw} {ph}]/Contents {n + 1} 0 R/Resources<</XObject<</I {n + 2} 0 R>>>>>>".encode(),
                 b"<</Length %d>>stream\n%s\nendstream" % (len(content), content),
                 b"<</Type/XObject/Subtype/Image/Width %d/Height %d/ColorSpace/DeviceGray/BitsPerComponent 8/Filter/DCTDecode/Length %d>>stream\n%s\nendstream" % (w, h, len(raw), raw)]
    objs = [b"<</Type/Catalog/Pages 2 0 R>>",
            ("<</Type/Pages/Count %d/Kids[%s]>>" % (len(kids), " ".join(f"{k} 0 R" for k in kids))).encode()] + objs
    out, offsets = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, o)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    with open(path, "wb") as f:
        f.write(out)


class Choosing(unittest.TestCase):
    NOW = date(2026, 12, 28)

    def pick(self, *docs, now=None):
        news = law_news.choose({d["id"]: d for d in docs}, CONFIG, now or self.NOW)
        return {k: [(x[1], x[2]["id"]) for x in v] for k, v in news.items() if v}

    def test_sections(self):
        got = self.pick(doc("1/2026/NĐ-CP", "2027-01-05", ["2027-01-05"]), doc("2/2026/NĐ-CP", "2026-12-22", ["2026-12-22"]),
                        doc("3/2026/NĐ-CP", "2027-03-01", ["2027-03-01"]), doc("4/2026/NĐ-CP", "2026-10-01", ["2026-10-01"]),
                        doc("5/2026/NĐ-CP", None))
        self.assertEqual(got, {"soon": [(["2027-01-05"], "1")], "just": [(["2026-12-22"], "2")],
                               "later": [(["2027-03-01"], "3")], "old": [(["2026-10-01"], "4")], "unknown": [([], "5")]})

    def test_each_date_is_told_once_before_it(self):
        land = doc("47/2026/QH16", "2027-07-01", ["2027-07-01", "2028-01-01", "2027-01-01"])
        self.assertEqual(self.pick(land), {"soon": [(["2027-01-01"], "47")]})
        land.update(told=True, reminded=["2027-01-01"])
        self.assertEqual(self.pick(land), {})
        self.assertEqual(self.pick(land, now=date(2027, 6, 21)), {"soon": [(["2027-07-01"], "47")]})

    def test_a_date_for_part_of_the_document_says_so(self):
        land = doc("47/2026/QH16", "2027-07-01", ["2027-07-01", "2027-01-01"], main="2027-07-01")
        news = law_news.choose({"47": land}, CONFIG, self.NOW)
        text = law_news.build(news, [], CONFIG, self.NOW)[2]
        self.assertIn("Từ 01/01/2027 chỉ một phần văn bản có hiệu lực. Ngày chính là 01/07/2027.", text)

    def test_laws_and_resolutions_share_numbers(self):
        def kind(number, title):
            return law_news.kind_of({"number": number, "title": title})
        self.assertEqual(kind("62/2026/QH16", "Luật sửa đổi, bổ sung một số điều của Luật Kế toán"), "Luật")
        self.assertEqual(kind("62/2026/QH16", "Về việc điều chỉnh địa giới đơn vị hành chính"), "Nghị quyết")
        self.assertEqual(kind("57/2026/QĐ-TTg", "Về"), "Quyết định")

    def test_article_list_of_an_amending_document_is_left_out(self):
        d = doc(scope=[["Các điều", "Điều 1. Sửa đỗi, bỗ sung Điều 4; Điều 2. Sửa đổi Điều 6"]])
        self.assertEqual(law_news.excerpts(d), [])
        d = doc(scope=[["Phạm vi điều chỉnh (Điều 1)", "Một. 4. […]"]])
        self.assertEqual(law_news.excerpts(d), [("Phạm vi điều chỉnh (Điều 1)", ["Một. […]"])])

    def test_disagreement_is_shown(self):
        d = doc("6/2026/NĐ-CP", "2027-01-05", ["2027-01-15"])
        self.assertIn("Hai nguồn khác nhau: trang thông tin ghi 05/01/2027, bản gốc đọc được 15/01/2027",
                      law_news.date_note(d, ["2027-01-05"]))

    def test_email_escapes_and_quotes(self):
        d = doc("7/2026/NĐ-CP", "2027-01-05", ["2027-01-05"], title="A <b> & B")
        news = law_news.choose({"7": d}, CONFIG, self.NOW)
        subject, html, text = law_news.build(news, ["Ghi chú"], CONFIG, self.NOW)
        self.assertEqual(subject, "Luật mới: 1 văn bản áp dụng từ 5/1")
        self.assertIn("A &lt;b&gt; &amp; B", html)
        self.assertIn("docid=7", text)
        # Georgia has no Vietnamese: Gmail showed "đê´n" and "Să´p" in headings.
        self.assertNotRegex(html, r"Georgia|Times|(?<!sans-)serif")
        self.assertIn("Hiệu lực (Điều 9)", text)


    def test_email_counts_the_unsure_numbers_and_names_the_documents(self):
        unsure = doc("111/2026/TT-BTC", "2027-01-05", ["2027-01-05"],
                     quotes=["Thông tư này có hiệu lực từ ngày 05 tháng 01 năm 2027.", "Bãi bỏ khoản [?] Điều [?]."],
                     scope=[["Phạm vi điều chỉnh (Điều 1)", "Quy định mức phí tại [?] tỉnh."]])
        sure = doc("8/2026/NĐ-CP", "2027-01-06", ["2027-01-06"])
        later = doc("9/2026/NĐ-CP", "2027-03-01", ["2027-03-01"], title="Sửa Nghị định [?]/2025",
                    quotes=["Không hiện trong email [?]."])
        news = law_news.choose({d["id"]: d for d in (unsure, sure, later)}, CONFIG, self.NOW)
        spots = law_news.unreadable_spots(news)
        self.assertEqual([(d["id"], n) for d, n in spots], [("111", 3), ("9", 1)])  # a row's quotes aren't shown
        subject, html, text = law_news.build(news, [], CONFIG, self.NOW)
        line = ("Có 4 chỗ [?] (chữ số máy đọc chưa chắc) ở 2 văn bản: Thông tư 111/2026/TT-BTC (3 chỗ), "
                "Nghị định 9/2026/NĐ-CP (1 chỗ). Nên mở bản gốc của các văn bản này trước khi dùng.")
        self.assertIn("! " + line, text)
        self.assertLess(text.index(line), text.index("== Sắp có hiệu lực =="))  # near the top
        self.assertIn('docid=111" style="color:', html)
        self.assertIn("(3 chỗ)", html)

    def test_no_line_when_every_number_was_read(self):
        news = law_news.choose({"8": doc("8/2026/NĐ-CP", "2027-01-06", ["2027-01-06"])}, CONFIG, self.NOW)
        self.assertEqual(law_news.unreadable_spots(news), [])
        self.assertNotIn("chữ số máy đọc chưa chắc", law_news.build(news, [], CONFIG, self.NOW)[2])

class Commands(unittest.TestCase):
    def setUp(self):
        self.dir, self.old = tempfile.mkdtemp(), os.getcwd()
        shutil.copy(os.path.join(ROOT, "config.json"), self.dir)
        os.chdir(self.dir)
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(os.chdir, self.old)
        for target, value in (("law_news.PAUSE", 0), ("law_news.today", lambda: date(2026, 12, 28)),
                              ("botkit.time.sleep", lambda s: None)):
            p = mock.patch(target, value)
            p.start()
            self.addCleanup(p.stop)
        env = mock.patch.dict(os.environ, {"GMAIL_ADDRESS": "a@example.com", "GMAIL_APP_PASSWORD": "x",
                                           "LAW_RECIPIENT": "b@example.com"})
        env.start()
        self.addCleanup(env.stop)
        for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_EVENT_NAME", "LAST_TRY", "GITHUB_ACTIONS"):
            os.environ.pop(name, None)

    def site(self, url, **kwargs):
        resp = requests.Response()
        resp.status_code, resp.url = 200, url
        if "he-thong-van-ban" in url:
            resp._content = data("danh-sach.html").encode()
        elif "docid" in url:
            resp._content = data("chi-tiet.html").replace("01-03-2027", "05-01-2027").encode()
        else:
            resp._content = b"%PDF-1.4"
        resp.encoding = "utf-8"
        return resp

    def run_command(self, name):
        out = io.StringIO()
        with redirect_stdout(out):
            law_news.COMMANDS[name]()
        return out.getvalue()

    def fake_read(self, d, path):
        clause = "Thông tư này có hiệu lực từ ngày 05 tháng 01 năm 2027."
        d.update(article="9", quotes=[clause], scope=[], parts=[{"date": "2027-01-05", "text": clause, "sure": True}],
                 check="khop")
        return 3

    def test_a_week_with_news_then_a_quiet_one(self):
        sent = []
        with mock.patch("requests.get", self.site), mock.patch("law_news.read_document", self.fake_read), \
                mock.patch("botkit.send_email", lambda msg, *a, **k: sent.append(msg)):
            self.run_command("generate")
            self.assertNotIn("true", json.dumps(json.loads(Path("state/documents.json").read_text())["documents"]["220775"]["told"]))
            self.run_command("send")
            self.assertEqual(len(sent), 1)
            self.assertIn("This week", self.run_command("due"))
            with mock.patch("law_news.today", lambda: date(2027, 1, 4)):
                self.assertIn("không gửi email", self.run_command("generate"))
                self.run_command("send")
            self.assertEqual(len(sent), 1)

    def test_the_week_goes_to_the_morning_summary(self):
        with mock.patch("requests.get", self.site), mock.patch("law_news.read_document", self.fake_read):
            self.run_command("generate")
            self.run_command("digest")
            self.check_saved_week()

    def check_saved_week(self):
        saved = json.loads(Path("docs/digest.json").read_text())
        block = saved["blocks"][-1]
        self.assertEqual((block["type"], block["heading"]), ("links", "Sắp có hiệu lực"))
        self.assertIn("docid=220775", block["items"][0]["url"])
        self.assertIn("5/1", block["items"][0]["meta"])
        self.assertIn("tư vấn pháp lý", saved["note"])
        self.assertTrue(json.loads(Path("state/documents.json").read_text())["documents"]["220775"]["told"])
        self.assertIn("This week", self.run_command("due"))
        with mock.patch("law_news.today", lambda: date(2027, 1, 4)):  # a quiet week saves nothing
            self.run_command("generate")
            self.run_command("digest")
        self.assertEqual(json.loads(Path("docs/digest.json").read_text())["generated_at"], saved["generated_at"])

    def test_a_document_at_odds_with_the_site_is_read_once_more(self):
        os.makedirs("state")
        old = doc("111/2026/TT-BGDĐT", "2027-01-05", ["2026-12-18"], id="220775")
        self.assertEqual(old["check"], "khac")
        Path("state/documents.json").write_text(json.dumps({"documents": {"220775": old}}))
        with mock.patch("requests.get", self.site), mock.patch("law_news.read_document", self.fake_read):
            self.run_command("generate")
        new = json.loads(Path("state/documents.json").read_text())["documents"]["220775"]
        self.assertEqual((new["check"], new["tries"]), ("khop", 2))

    def old_scan(self):
        """A law told in an older version's email, with that reading's slips."""
        os.makedirs("state")
        old = doc("47/2026/QH16", "2027-01-05", ["2027-01-05"], id="1", told=True, scanned=True, article="109", read=True,
                  title="Luật Đất đai", pdf="https://datafiles.chinhphu.vn/47.signed.pdf",
                  quotes=["1. trừ khoản 4 và khoản Š Điều này, kê từ ngày 05 tháng 01 năm 2027."])
        Path("state/documents.json").write_text(json.dumps({"documents": {"1": old}}))

    def test_an_old_scan_is_read_again_before_its_reminder(self):
        def better(d, path):
            d.update(article="109", quotes=["1. trừ khoản 4 và khoản 5 Điều này."], reader=law_news.READER)
            return 3
        self.old_scan()
        with mock.patch("requests.get", self.site), mock.patch("law_news.read_document", better):
            self.run_command("generate")
        self.assertIn("khoản 5 Điều này", Path("email/body.txt").read_text())
        self.assertTrue(json.loads(Path("state/documents.json").read_text())["documents"]["1"]["told"])

    def test_the_old_reading_stays_when_the_new_one_differs_or_fails(self):
        def worse(d, path):
            d.update(article="1", parts=[], quotes=["khác"], check="chua_doc", reader=law_news.READER)
            return 3

        def fails(d, path):
            raise law_news.SourceError("hỏng")
        for reading in (worse, fails):
            shutil.rmtree("state", ignore_errors=True)
            self.old_scan()
            with mock.patch("requests.get", self.site), mock.patch("law_news.read_document", reading):
                self.run_command("generate")
            # Shown with the slips that have one possible reading put right.
            self.assertIn("khoản [?] Điều này, kể từ ngày 05 tháng 01", Path("email/body.txt").read_text())

    def test_a_preview_sends_nothing_and_marks_nothing(self):
        sent = []
        with mock.patch("requests.get", self.site), mock.patch("law_news.read_document", self.fake_read), \
                mock.patch("botkit.send_email", lambda *a, **k: sent.append(a)), \
                mock.patch.dict(os.environ, {"PREVIEW": "true"}):
            self.run_command("generate")
            self.assertTrue(os.path.exists("email/body.html"))
            self.run_command("send")
        self.assertEqual(sent, [])
        self.assertFalse(os.path.exists("latest.json") or os.path.exists("state/week_done.json"))
        self.assertFalse(json.loads(Path("state/documents.json").read_text())["documents"]["220775"]["told"])

    def test_refused_by_the_site(self):
        def refuse(url, **kwargs):
            resp = requests.Response()
            resp.status_code, resp.url = 403, url
            return resp
        with mock.patch("requests.get", refuse):
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(SystemExit) as stop:
                law_news.cmd_check()
            self.assertEqual(stop.exception.code, 1)
            self.assertIn("từ chối máy này (HTTP 403)", out.getvalue())
            with mock.patch.dict(os.environ, {"LAST_TRY": "false"}), redirect_stdout(io.StringIO()), \
                    self.assertRaises(SystemExit) as stop:
                law_news.cmd_check()
            self.assertEqual(stop.exception.code, 0)
        self.assertEqual(json.loads(Path("state/status.json").read_text())["status"], "loi")

    def test_a_block_page_is_not_an_empty_week(self):
        def challenge(url, **kwargs):
            resp = self.site(url)
            resp._content = b"<html><body>Checking your browser</body></html>"
            return resp
        with mock.patch("requests.get", challenge), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as stop:
            law_news.cmd_generate()
        self.assertEqual(stop.exception.code, 1)
        self.assertFalse(os.path.exists("state/week_done.json"))

    def test_source_check_passes(self):
        with mock.patch("requests.get", self.site):
            self.assertIn("✅", self.run_command("check"))


class Repair(unittest.TestCase):
    def setUp(self):
        self.usage = ocr_repair.Usage()

    def merge(self, *readings):
        return ocr_repair.polish(ocr_repair.merge(readings, self.usage), self.usage)

    def test_slips_seen_in_the_first_email(self):
        for seen, right in [
                ("đại diện chủ SỞ hữu toàn dân", "đại diện chủ sở hữu toàn dân"),
                ("Sửa đỗi, bỗ sung Điều 7", "Sửa đổi, bổ sung Điều 7"),
                ("quy định chỉ tiết khoản 3", "quy định chi tiết khoản 3"),
                ("có hiệu lực thi hành kê từ ngày 05 tháng I2 năm 2027", "có hiệu lực thi hành kể từ ngày 05 tháng 12 năm 2027"),
                ("Cơ quan, tô chức, cá nhân", "Cơ quan, tổ chức, cá nhân"),
                ("nhập khâu qua nên tảng thương mại", "nhập khẩu qua nền tảng thương mại"),
                ("Bộ Quôc phòng", "Bộ Quốc phòng"),
                ("(sau đây gọi là Nghị định sỐ 88/2026/NĐ- CP)", "(sau đây gọi là Nghị định số 88/2026/NĐ-CP)"),
                ("trừ khoản 4 và khoản Š Điều này", "trừ khoản 4 và khoản [?] Điều này")]:
            self.assertEqual(ocr_repair.polish(seen, self.usage), right)

    def test_correct_text_is_left_alone(self):
        for text in ["Luật này được ban hành để áp dụng từ ngày 01 tháng 01 năm 2028.",
                     "a) Bộ trưởng Bộ Nội vụ, UBND cấp tỉnh; đ) Điểm đ khoản 1 Điều 5;",
                     "Nghị định số 26/2023/NĐ-CP và Thông tư số 42/2021/TT-BGDĐT",
                     "QUỸ BẢO HIỂM XÃ HỘI - MỨC ĐÓNG", "Chương II, Mục 1, Phụ lục IX"]:
            self.assertEqual(self.merge(text, text, text), text)
            self.assertEqual(ocr_repair.polish(text, self.usage), text)

    def test_the_word_most_readings_saw(self):
        self.assertEqual(self.merge("trừ khoản 4 và khoản Š Điều này", "trừ khoản 4 và khoản 5 Điều này",
                                    "trừ khoản 4 và khoản 5 Điều này"), "trừ khoản 4 và khoản 5 Điều này")
        # Two readings lost a mark; the usual spelling of the phrase decides.
        self.assertEqual(self.merge("học phô thông", "học phổ thông", "học phô thông"), "học phổ thông")

    def test_a_number_is_never_guessed(self):
        self.assertEqual(self.merge("tại khoản 3 Điều 9", "tại khoản 8 Điều 9", "tại khoản 5 Điều 9"), "tại khoản [?] Điều 9")
        self.assertEqual(self.merge("ngày 01 tháng 3 năm 2026", "ngày 01 tháng 3 năm 2096", "ngày 01 tháng 3 năm 2026"),
                         "ngày 01 tháng 3 năm 2026")

    def test_what_is_not_the_articles_own_text_is_cut(self):
        text = """Điều 1. Phạm vi điều chỉnh
Nghị định này quy định về: I. Hàng hóa.
Điều 2. Đối tượng áp dụng
I. Người lao động.
2. Người sử dụng lao động theo
Chương II Nghị định này.
Chương II
TỔ CHỨC VÀ HOẠT ĐỘNG
Điều 9. Điều khoản thi hành 1.Nghị quyết này có hiệu lực thi hành từ ngày 21 tháng 11 năm 2026. .
LZ Nghị quyết này được dìác hội nước Cộng hòa xã hội chủ nghĩa Việt Nam khóa XVI thông qua."""
        scope = law_text.scope(text)
        self.assertEqual(scope[1][1], "1. Người lao động. 2. Người sử dụng lao động theo Chương II Nghị định này.")
        clause = law_text.effective_clause(text, date(2026, 11, 21), "Nghị quyết")
        self.assertEqual(clause["quotes"], ["1. Nghị quyết này có hiệu lực thi hành từ ngày 21 tháng 11 năm 2026."])


if __name__ == "__main__":
    unittest.main()
