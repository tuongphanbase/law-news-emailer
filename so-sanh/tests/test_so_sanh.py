import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import khac_biet  # noqa: E402
import sua_doi  # noqa: E402
import vanban  # noqa: E402

OLD = """CHÍNH PHỦ
Số: 52/2024/NĐ-CP
NGHỊ ĐỊNH
Quy định về thanh toán không dùng tiền mặt
Chương I
QUY ĐỊNH CHUNG
Điều 1. Phạm vi điều chỉnh
Nghị định này quy định về thanh toán không dùng tiền mặt.
Điều 2. Đối tượng áp dụng
1. Ngân hàng Nhà nước Việt Nam.
2. Các tổ chức cung ứng dịch vụ thanh toán.
3. Các tổ chức, cá nhân khác có liên quan.
2
Điều 3. Giải thích từ ngữ
Trong Nghị định này, các từ ngữ dưới đây được hiểu như sau:
1. Tài khoản thanh toán là tài khoản do khách hàng mở tại ngân hàng.
2. Phương tiện thanh toán gồm:
a) Séc;
b) Lệnh chi, ủy nhiệm chi;
c) Thẻ ngân hàng.
3. Ví điện tử là dịch vụ do tổ chức cung ứng dịch vụ trung gian thanh toán cung ứng.
Điều 4. Nguyên tắc mở tài khoản
1. Khách hàng được mở tài khoản tại Ngân hàng Nhà nước.
2. Việc mở tài khoản phải tuân thủ quy định của Ngân hàng Nhà nước.
Điều 5. Hiệu lực thi hành
Nghị định này có hiệu lực từ ngày 01 tháng 7 năm 2024.
Nơi nhận:
- Ban Bí thư Trung ương Đảng;
MẪU SỐ 01
Điều 1. Ông/bà ...
"""

AMEND = """CHÍNH PHỦ
Số: 436/2026/NĐ-CP
NGHỊ ĐỊNH
Sửa đổi, bổ sung một số điều của Nghị định số 52/2024/NĐ-CP ngày 15 tháng 5 năm 2024
của Chính phủ quy định về thanh toán không dùng tiền mặt
Điều 1. Sửa đổi, bổ sung một số điều của Nghị định số 52/2024/NĐ-CP ngày 15 tháng 5
năm 2024 của Chính phủ quy định về thanh toán không dùng tiền mặt
1. Sửa đổi, bổ sung khoản 3 Điều 2 như sau:
“3. Các tổ chức, cá nhân trong nước và nước ngoài có liên quan.”.
2. Sửa đổi, bổ sung một số khoản của Điều 3 như sau:
a) Sửa đổi, bổ sung điểm c khoản 2 như sau:
“c) Thẻ ngân hàng, gồm thẻ ghi nợ và thẻ tín dụng;”.
b) Bổ sung khoản 4 vào sau khoản 3 như sau:
“4. Mã QR thanh toán là mã do ngân hàng tạo ra để
khách hàng thanh toán.”.
3. Thay thế cụm từ “Ngân hàng Nhà nước” bằng cụm từ “Ngân hàng Nhà nước Việt Nam” tại khoản 2 Điều 4.
4. Bãi bỏ khoản 1 Điều 4.
5. Bổ sung Điều 4a vào sau Điều 4 như sau:
“Điều 4a. Tài khoản thanh toán chung
1. Tài khoản thanh toán chung là tài khoản có hai chủ tài khoản trở lên.
2. Ngân hàng hướng dẫn việc mở tài khoản thanh toán chung.”.
Điều 2. Hiệu lực thi hành
1. Nghị định này có hiệu lực thi hành từ ngày 01 tháng 3 năm 2027.
Nơi nhận:
"""


class StructureTest(unittest.TestCase):
    def test_articles(self):
        doc = vanban.articles(OLD)
        self.assertEqual([a["num"] for a in doc["articles"]], ["1", "2", "3", "4", "5"])
        units = doc["articles"][2]["units"]
        self.assertEqual([k for k, _ in units], ["h", "", "1", "2", "2.a", "2.b", "2.c", "3"])
        self.assertIn("Chương I", doc["divisions"]["1"])

    def test_page_number_dropped(self):
        doc = vanban.articles(OLD)
        self.assertNotIn("\n2", doc["articles"][1]["units"][-1][1])

    def test_numbers(self):
        self.assertEqual(vanban.numbers_in("của Nghị định số 52/2024/NÐ-CP ngày"), ["52/2024/NĐ-CP"])


class AmendTest(unittest.TestCase):
    def setUp(self):
        self.sections = sua_doi.sections(AMEND)

    def test_sections(self):
        self.assertEqual(len(self.sections), 1)
        self.assertEqual(self.sections[0]["numbers"], ["52/2024/NĐ-CP"])
        ops = [(i["op"], i["targets"]) for i in self.sections[0]["instructions"]]
        self.assertEqual(ops, [
            ("sua", [("2", "3", None)]),
            ("sua", [("3", "2", "c")]),
            ("bosung", [("3", "4", None)]),
            ("thay", [("4", "2", None)]),
            ("bai", [("4", "1", None)]),
            ("bosung", [("4a", None, None)]),
        ])
        self.assertEqual(self.sections[0]["instructions"][2]["after"], ("3", "3", None))
        self.assertIn("khách hàng thanh toán", self.sections[0]["instructions"][2]["units"][0][1])

    def test_apply(self):
        old = vanban.articles(OLD)
        new, results = sua_doi.apply(old, self.sections[0]["instructions"])
        self.assertEqual(results, ["ok"] * 6)
        art3 = sua_doi.find_article(new, "3")
        self.assertEqual([k for k, _ in art3["units"]], ["h", "", "1", "2", "2.a", "2.b", "2.c", "3", "4"])
        self.assertIn("thẻ tín dụng", dict(art3["units"])["2.c"])
        art4 = sua_doi.find_article(new, "4")
        self.assertEqual(len(art4["units"]), 2)
        self.assertIn("Ngân hàng Nhà nước Việt Nam.", art4["units"][1][1])
        self.assertEqual([a["num"] for a in new["articles"]], ["1", "2", "3", "4", "4a", "5"])
        # the old document is untouched
        self.assertEqual(len(sua_doi.find_article(old, "4")["units"]), 3)

    def test_compare(self):
        old = vanban.articles(OLD)
        new, _ = sua_doi.apply(old, self.sections[0]["instructions"])
        changes = khac_biet.changed_articles(old, new)
        self.assertEqual([(c["num"], c["status"]) for c in changes],
                         [("2", "sửa"), ("3", "sửa"), ("4", "sửa"), ("4a", "mới")])
        row = [r for r in changes[0]["rows"] if not r["same"]][0]
        self.assertIn(["+", "trong nước và nước ngoài"], row["new"])

    def test_missing_target(self):
        old = vanban.articles(OLD)
        ins = sua_doi.parse_header("Bãi bỏ khoản 9 Điều 4.", None)
        _, results = sua_doi.apply(old, [ins])
        self.assertEqual(results, ["không thấy khoản 9 Điều 4"])

    def test_header_targets(self):
        t = sua_doi.parse_header("Sửa đổi, bổ sung điểm a, điểm b khoản 2 Điều 5 và khoản 3 Điều 7 như sau:", None)
        self.assertEqual(t["targets"], [("5", "2", "a"), ("5", "2", "b"), ("7", "3", None)])
        t = sua_doi.parse_header("Thay thế cụm từ “Bộ Lao động” bằng cụm từ “Bộ Nội vụ” tại khoản 1 Điều 3, Điều 9.", None)
        self.assertEqual(t["pairs"], [("Bộ Lao động", "Bộ Nội vụ")])
        self.assertEqual(t["targets"], [("3", "1", None), ("9", None, None)])


CHAPTERS = """Chương I

SỬA ĐỔI, BỔ SUNG MỘT SÓ ĐIỀU CỦA NGHỊ ĐỊNH SỐ 52/2024/NĐ-CP

Điều 1. Sửa đổi, bổ sung Điều 1
“Điều 1. Phạm vi điều chỉnh
Nghị định này quy định về thanh toán và ví điện tử.”.
Điều 2. Sửa đổi, bổ sung một số khoản Điều 2
1. Sửa đổi, bổ sung khoản 2 như sau:
2. Các tổ chức cung ứng dịch vụ thanh toán và trung gian thanh toán.”.
Chương HH
SỬA ĐỔI, BỔ SUNG MỘT SỐ ĐIỀU CỦA NGHỊ ĐỊNH SỐ 24/2020/NĐ-
CP
Điều 3. Bãi bỏ khoản 3 Điều 9
Chương III
ĐIỀU KHOẢN THI HÀNH
Điều 4. Hiệu lực thi hành
"""


class ChapterTest(unittest.TestCase):
    def test_chapters(self):
        secs = sua_doi.sections(CHAPTERS)
        self.assertEqual([s["numbers"] for s in secs], [["52/2024/NĐ-CP"], ["24/2020/NĐ-CP"]])
        first = secs[0]["instructions"]
        self.assertEqual([(i["op"], i["targets"]) for i in first], [("sua", [("1", None, None)]), ("sua", [("2", "2", None)])])
        self.assertIn("trung gian thanh toán", first[1]["units"][0][1])  # its opening quote was lost
        self.assertEqual(secs[1]["instructions"][0]["targets"], [("9", "3", None)])
        old = vanban.articles(OLD)
        new, results = sua_doi.apply(old, first)
        self.assertEqual(results, ["ok", "ok"])


class DiffTest(unittest.TestCase):
    def test_word_diff(self):
        left, right = khac_biet.word_diff("Thời hạn là 10 ngày làm việc.", "Thời hạn là 05 ngày làm việc.")
        self.assertEqual(left, [["=", "Thời hạn là "], ["-", "10"], ["=", " ngày làm việc."]])
        self.assertEqual(right, [["=", "Thời hạn là "], ["+", "05"], ["=", " ngày làm việc."]])


if __name__ == "__main__":
    unittest.main()
