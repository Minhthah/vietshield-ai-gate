## Phân tích lỗi (viết tay, dựa trên `results.json` của lượt chạy này)

### Lỗi tiêu biểu và nguyên nhân

Mọi văn bản đều là dữ liệu giả do `build_dataset.py` sinh ra.

| # | Mẫu | Cấu hình | Hiện tượng | Nguyên nhân |
|---|---|---|---|---|
| 1 | tpl-0117, tpl-0125 (log) | A, E, F, G, H | Log sạch bị **BLOCK** | `request_id=<uuid>` và `commit=<sha>` được Tầng 1 entropy coi là SECRET_KEY. Ký tự `=` thuộc tập ký tự ứng viên, nên chuỗi ứng viên là `commit=<hex>`. Chuỗi đó không còn là hex thuần và không còn khớp mẫu UUID, nên bộ lọc UUID/hash bị vượt qua. **Lỗi luật, chưa sửa** (Bước 4 không sửa luật). |
| 2 | tpl-0119…0124 (log có email) | A, E, F, G, H | Gold MASK nhưng dự đoán BLOCK | Cùng nguyên nhân với #1. Che thừa thành chặn, nghĩa là người dùng không hỏi được về log. |
| 3 | tpl-0100, 0104, 0106, 0107 | Mọi cấu hình | Mật khẩu viết trong câu bị **lọt** (gold BLOCK, dự đoán ALLOW) | "Mật khẩu email công ty của em là …": giữa từ khóa và "là" có 5 từ, vượt giới hạn 4 từ của luật `password_phrase`. Mô hình cũng không bắt được. **Đây là 4/4 ca lọt còn lại của G/H.** |
| 4 | tpl-0086, 0096, 0098 (Java) | A, E, F | Gold BLOCK nhưng dự đoán REROUTE | `private static final String PASS = "…"`: tên biến `PASS` không có trong danh sách từ khóa của luật gán giá trị (chỉ có password/passwd/pwd). Ở G/H, mô hình gán nhãn PASSWORD cho một mẩu, và từ khóa "PASS" đi trước nên được giữ, kết quả **BLOCK đúng**, dù span bị cắt ("Minh" thay vì "Minh!6329z"). |
| 5 | tpl-0114 (code sạch) | Mọi cấu hình | Code bị **gửi ra ngoài** (ALLOW thay vì REROUTE) | Đoạn Python 3 dòng không có `def`/`import`, nên điểm chấm code dưới ngưỡng 3. |
| 6 | tpl-0051, 0003, 0015 | F, C | Tên đường bị gắn VN_PERSON ("Nguyễn Thị Minh Khai", "Lý Tự Trọng") | Địa chỉ dạng "30/3B Nguyễn Thị Minh Khai, Tân Định" không có chữ "đường", và tên đường trùng mẫu "họ + tên" của lite. |
| 7 | tpl-0001, 0020, 0021 | F | Địa chỉ bị cắt mất phần quận/tỉnh | Chuỗi thành phần của lite cần từ khóa ("quận", "TP") ở mỗi phần; "…, Sơn Trà, TP.HCM" không có từ khóa nên chuỗi dừng sớm. |
| 8 | tpl-0002, 0006, 0015 | F, G, H | ORG_NAME bị cắt: "Công ty CP Đầu" (lite), "CP Đầu tư Tân Phú" (mô hình) | Lite dừng ở chữ thường "tư"; mô hình bỏ phần "Công ty". |
| 9 | tpl-0029, 0035, 0061 | F | "Bệnh viện Đa" thay cho "Bệnh viện Đa khoa X" | Như #8: "khoa" viết thường làm lite dừng. |
| 10 | tpl-0050, 0053, 0059 | F | Bỏ sót tổ chức chỉ có tên thương hiệu ("NovaTech", "Mekong Agri", "Phương Bắc JSC") | Lite chỉ nhận tổ chức có tiền tố (Công ty, Ngân hàng…). Ở H, mô hình bắt được một phần, nên ORG_NAME F1 của H là 0.87 so với 0.79 của F. |
| 11 | tpl-0078, 0083 | F | Bỏ sót "Mạnh Kiên", "Lạc Khánh Nhân" | Họ hiếm không có trong danh sách của lite, và "khách" (khác "khách hàng") không phải tiền tố xưng hô. Đây là phép thử độc lập có chủ đích. |
| 12 | tpl-0031, 0038, 0042 (y tế) | Mọi cấu hình | Bỏ sót "viêm phổi cộng đồng", "thoái hóa cột sống", "gout cấp" | Bệnh nằm ngoài từ điển lite và không có dấu ":". Mô hình không có nhãn y tế, nên MEDICAL_INFO đúng bằng lite ở mọi cấu hình (F1 0.81). |
| 13 | tpl-0170, tpl-0182 (sạch) | G, H | Mẫu sạch bị **MASK** | Mô hình gán ORG_NAME cho "Của Toàn Công Ty" (tiêu đề viết hoa từng chữ) và cho "Bộ luật Lao động 2019". Đây là 2 ca che nhầm mà F không mắc. |
| 14 | tpl-0010, 0013, 0026 | G | "MST" bị gán ORG_NAME | Mô hình nhầm từ viết tắt "MST" (mã số thuế) là tổ chức. |
| 15 | Nhiều mẫu hợp đồng | D | EMAIL/DATE_OF_BIRTH/CCCD bị vụn: "tram", "pham", "06" | Hậu xử lý của Tầng 2 chỉ gộp mẩu cùng type khi giữa chúng là khoảng trắng. Mẩu email nối nhau bằng "." và "@", mẩu ngày nối bằng "/", nên không được gộp. **Lỗi hậu xử lý, chưa sửa**, và là nguyên nhân chính khiến F1 chặt của D chỉ đạt 0.40. Ở G/H, Tầng 1 đã bắt EMAIL/DOB nên ít ảnh hưởng. |

### Lỗi phát hiện được, đề xuất sửa ở bước sau

Bước 4 không sửa luật, nên các lỗi này **chưa sửa**. Sau khi sửa phải đo lại trên hard_cases, không chỉ trên tập template.

1. Tầng 1 entropy: bỏ phần `key=` ra khỏi ứng viên trước khi xét UUID/hex (#1, #2).
2. `password_phrase`: nới khoảng cách từ khóa → "là" lên khoảng 6 từ; thêm `pass`/`PASS` vào luật gán giá trị (#3, #4).
3. Hậu xử lý Tầng 2: gộp mẩu cùng type khi giữa chúng là `.@-/_` không có khoảng trắng (#15).
4. Lite địa chỉ/tổ chức: cho phép thành phần không có từ khóa ở cuối chuỗi địa chỉ, và cho phép chữ thường trong tên tổ chức ("Đầu tư", "Đa khoa") (#7, #8, #9).
