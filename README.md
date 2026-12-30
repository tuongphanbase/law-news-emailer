# Luật mới mỗi tuần -> Email (chạy trên GitHub Actions)

Trang web: https://tuongphanbase.github.io/law-news-emailer/

Mỗi sáng thứ Hai, bot gửi một email về các văn bản pháp luật **sắp có hiệu lực
trong 14 ngày tới** và các văn bản mới ban hành, theo những chủ đề bạn chọn.
Miễn phí, không cần khóa API, không chạy gì trên máy của bạn.

> Từ 30/12/2026 bot không gửi email riêng nữa. Lượt chạy hằng tuần lưu tin vào
> `docs/digest.json` (`python law_news.py digest`), và email "Tổng hợp buổi sáng"
> của [emailer-dashboard](https://github.com/tuongphanbase/emailer-dashboard)
> sáng hôm sau có mục "Luật mới trong tuần": ngày, tên văn bản và đường dẫn tới
> bản gốc. Các đoạn trích điều khoản không đưa vào để email tổng hợp không quá dài.
> Muốn gửi email đầy đủ bằng tay thì chạy `generate` rồi `send`.

Bot **chỉ trích từ văn bản**: ngày hiệu lực, điều khoản hiệu lực, phạm vi điều
chỉnh và đối tượng áp dụng. Bot không tóm tắt và không khuyên bạn phải làm gì.
Đây không phải tư vấn pháp lý.

## Bot làm gì

1. Đọc bốn danh sách (Quốc hội, nghị định, thông tư, quyết định của Thủ tướng) trên
   [vanban.chinhphu.vn](https://vanban.chinhphu.vn), mỗi danh sách 50 văn bản
   mới nhất. Bỏ qua lệnh công bố, văn bản hợp nhất, dự thảo và văn bản cấp tỉnh.
2. Giữ các văn bản có trích yếu khớp từ khóa trong `config.json`.
3. Với mỗi văn bản mới, tải bản PDF gốc. Phần lớn là bản quét, nên bot đọc chữ
   bằng Tesseract (tiếng Việt), rồi tìm điều khoản hiệu lực. Các trang được trích
   được đọc ba lần rồi ghép lại (xem "Chữ từ bản quét").
4. So ngày trong bản gốc với ngày ghi trên cổng. Hai ngày khác nhau, hoặc ngày
   không đọc chắc được (ví dụ viết tay), thì email nói rõ ngay dưới văn bản đó.
5. Gửi email. Tuần không có gì mới thì **không gửi**.

| Mục trong email | Văn bản nào |
|---|---|
| Sắp có hiệu lực | Có một mốc hiệu lực trong 14 ngày tới |
| Vừa có hiệu lực | Bot mới thấy lần đầu, đã áp dụng trong 14 ngày qua |
| Mới ban hành, áp dụng sau | Bot mới thấy lần đầu, còn hơn 14 ngày |
| Chưa rõ ngày hiệu lực | Cả cổng lẫn bản gốc đều không cho ra ngày |

Mỗi văn bản được báo một lần khi mới thấy, và một lần nữa trước **từng** mốc hiệu
lực của nó (nhiều luật có vài điều áp dụng sớm hơn phần còn lại).

## Cài đặt

1. **Gmail App Password**: bật xác minh 2 bước, rồi tạo mật khẩu ở
   https://myaccount.google.com/apppasswords.
2. **Secrets** (Settings -> Secrets and variables -> Actions -> New repository
   secret):
   - `GMAIL_ADDRESS`: địa chỉ Gmail dùng để gửi
   - `GMAIL_APP_PASSWORD`: mật khẩu ứng dụng 16 ký tự
   - `LAW_RECIPIENT`: người nhận (nhiều địa chỉ thì cách nhau bằng dấu phẩy)

   Thiếu một trong ba thì bot vẫn đọc và soạn email, nhưng bỏ bước gửi và cảnh báo.
3. **Chạy thử**: Actions -> Weekly law bulletin -> Run workflow. Ô "Chỉ soạn thử"
   được chọn sẵn nên lần chạy này **không gửi email**; bản nháp nằm ở mục Artifacts.
   Bỏ chọn ô đó thì email được gửi thật. Lần chạy theo lịch luôn gửi.

### Nếu bước "Kiểm tra nguồn" đỏ

Lần chạy đầu ngày 24/12/2026 cho thấy máy chủ GitHub đọc được cổng Chính phủ.

- "từ chối máy này" hoặc "không trả lời": cổng đang chặn. Nếu kéo dài, bot cần
  chạy từ một máy ở Việt Nam (ví dụ self-hosted runner). Bot không tìm cách lách.
- "không đọc được số hiệu nào" hoặc "không thấy bảng": cổng đã đổi giao diện, cần
  sửa `parse_list()` trong `law_news.py`.

## Chữ từ bản quét

Máy đọc đúng chữ cái nhưng hay nhầm dấu ("tô chức", "khoản Š"). `ocr_repair.py` xử lý:

- Trang được trích đọc ba lần. Chỗ ba lần đọc khác nhau thì lấy chữ được nhiều lần
  đọc thấy nhất, có tham khảo `tu_thuong_gap.txt`. Chữ được chọn luôn là chữ mà ít
  nhất một lần đọc đã thấy.
- Vài cụm từ chỉ có một cách viết ("bổ sung", "tổ chức", "kể từ ngày") được sửa dấu
  theo danh sách `FIXED`, kể cả khi cả ba lần đọc đều sai.
- Chữ số thì không đoán: không có hai lần đọc giống nhau thì hiện `[?]`.
  Đầu email có một dòng đếm số chỗ `[?]` và kể tên văn bản có chúng, để biết
  văn bản nào nên mở bản gốc xem lại (không có chỗ nào thì không có dòng này).

Khi cách đọc tốt lên, tăng `READER` trong `law_news.py`: văn bản cũ còn mốc hiệu lực
sắp tới sẽ được đọc lại, và giữ bản cũ nếu lần đọc mới ra ngày khác.

## Đổi chủ đề

Sửa `config.json`:

- `chu_de`: tên chủ đề và các cụm từ phải có trong trích yếu
- `loai_tru`: cụm từ làm văn bản bị bỏ qua
- `so_ngay_bao_truoc`: báo trước bao nhiêu ngày (mặc định 14)

Văn bản đã bỏ qua vì chưa có chủ đề sẽ được xét lại nếu còn trong 50 văn bản mới nhất.

## Lịch chạy

Thứ Hai 7:17, 10:17, 14:17 và thứ Ba 7:17 (giờ Việt Nam). GitHub hay chạy trễ
hoặc bỏ lịch, nên có bốn lần thử; khi tuần đó xong rồi thì các lần sau tự dừng.
Chỉ lần cuối và lần chạy bằng tay mới báo đỏ khi không đọc được nguồn.

## Tệp bot tự ghi

| Tệp | Nội dung |
|---|---|
| `state/documents.json` | Các văn bản đã thấy, ngày, đoạn trích, đã báo hay chưa |
| `state/week_done.json` | Tuần gần nhất đã xong |
| `state/status.json` | Kết quả lần chạy gần nhất |
| `latest.json` | Tiêu đề và nội dung email gần nhất |

Repo này công khai nên các tệp trên cũng công khai; chúng chỉ chứa văn bản pháp
luật, không chứa địa chỉ email.

Văn bản chỉ được đánh dấu "đã báo" sau khi email gửi đi thật.

## Giới hạn

- Chữ từ bản quét do máy đọc, có thể sai dấu. Khi cần dùng, hãy mở văn bản gốc.
- Lọc theo từ khóa trong trích yếu, nên có thể sót văn bản đặt tên khác lạ.
- Nếu một danh sách có hơn 50 văn bản mới trong một tuần, email sẽ ghi là có thể sót.

## Kiểm thử

```
sudo apt-get install poppler-utils tesseract-ocr tesseract-ocr-vie
pip install -r requirements.txt
python -m unittest discover tests
```

Không cần mạng. `tests/data` có các mảnh của bản quét thật (Luật 43/2026/QH16,
Nghị định 413, 418, 424, Thông tư 113) và hai trang HTML dựng lại theo cấu trúc
bảng của cổng (không phải bản lưu nguyên trang).

`botkit.py` dùng chung với các bot email khác, đừng sửa riêng ở đây.

Nguồn văn bản: www.chinhphu.vn
