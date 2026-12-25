# So sánh luật trước và sau khi sửa

Trang: https://tuongphanbase.github.io/law-news-emailer/

Mỗi văn bản sửa đổi (nghị định, luật, thông tư, quyết định của Thủ tướng) mới trên
vanban.chinhphu.vn được đặt cạnh văn bản mà nó sửa: chữ cũ bên trái, chữ mới bên phải,
chỗ bỏ tô đỏ, chỗ thêm tô xanh.

Cách làm: đọc cả hai bản PDF (bản quét thì đọc bằng Tesseract, dùng chung bộ đọc của bot
luật ở thư mục gốc), tách điều, khoản, điểm, đọc từng chỗ sửa ("Sửa đổi, bổ sung khoản 2
Điều 5 như sau", "Bổ sung Điều 4a vào sau Điều 4", "Bãi bỏ...", "Thay thế cụm từ..."),
rồi ghép vào chữ cũ. Chữ "sau" vì thế là chữ cũ đã ghép phần sửa, không phải văn bản hợp
nhất chính thức. Chỗ nào không ghép được thì trang ghi rõ.

- `cap_nhat.py update`: đọc danh sách, đọc văn bản mới, dựng lại `site/data/`.
- `cap_nhat.py build`: chỉ dựng lại trang từ chữ đã đọc (`van-ban/<docid>.txt`).
- `cap_nhat.py probe`: lưu trang gốc của cổng vào `probe/` (tải về từ Artifacts).
- Workflow `.github/workflows/so-sanh.yml`: thứ Hai và thứ Năm 09:47 giờ Việt Nam (mỗi lần đọc tối đa 900 trang quét, nghỉ 1,5 giây giữa các lượt tải), và mỗi
  lần đẩy mã vào `so-sanh/`. Không gửi email.

Thư mục này không sửa tệp nào của bot luật. Nó gọi các hàm `fetch`, `parse_list`,
`recognised`, `parse_detail`, `detail_url`, `page_count`, `read_pdf`, `LISTS`, `SITE`,
`MAX_PDF_BYTES`, `SourceError` của `law_news.py`, `garbled` của `law_text.py` và
`Usage`, `polish` của `ocr_repair.py`: đổi tên các hàm này thì sửa cả ở đây.

Kiểm thử: `python -m unittest discover -s so-sanh/tests`
