# Detection Engine: type, tier, token, offset

Tài liệu cho **TV1 (gateway-proxy)** và **TV3 (browser-extension / dashboard)**.
Hợp đồng gốc là `gateway-proxy/schemas.py`. File này chỉ nói rõ các **giá trị** mà detection-engine trả về.

## 1. `detected_entities[].type`

| type | Ý nghĩa | Tầng phát hiện | Token |
|---|---|---|---|
| `VN_PERSON` | Họ tên người | T2 | `[PERSON_n]` |
| `VN_ADDRESS` | Địa chỉ | T2 | `[ADDRESS_n]` |
| `ORG_NAME` | Tên tổ chức, công ty | T2 | `[ORG_n]` |
| `MEDICAL_INFO` | Thông tin y tế, sức khỏe | T2 | `[MEDICAL_n]` |
| `FINANCIAL_INFO` | Thông tin tài chính, số tài khoản | T1 (khi có từ khóa "STK", "số tài khoản"), T2 | `[FINANCIAL_n]` |
| `VN_CCCD` | Số CCCD/CMND 12 số | T1 | `[VN_ID_n]` |
| `VN_PHONE` | Số di động Việt Nam | T1 | `[PHONE_n]` |
| `VN_TAX_ID` | Mã số thuế (10 số hoặc 10-3 số) | T1 | `[TAX_ID_n]` |
| `BANK_CARD` | Số thẻ đã qua kiểm tra Luhn | T1 | `[BANK_CARD_n]` |
| `SECRET_KEY` | API key, token, private key; mật khẩu/PIN/CVV khi **có từ khóa** ("mật khẩu", "password", "PIN", "CVV") | T1; T2 (nhãn PASSWORD/PIN/CVV của mô hình, cũng bắt buộc có từ khóa) | `[REDACTED_KEY]` (không đánh số) |
| `SOURCE_CODE` | Đoạn mã nguồn | T1 | `[SOURCE_CODE]` (không đánh số) |
| `PROMPT_INJECTION` | Tấn công OWASP LLM01/07/08 | T3 | `[PROMPT_INJECTION]` (không đánh số) |
| `EMAIL` (**mới**) | Địa chỉ email | T1; T2 (nhãn EMAIL) | `[EMAIL_n]` |
| `DATE_OF_BIRTH` (**mới**) | Ngày sinh. Chỉ nhận khi có ngữ cảnh "ngày sinh / sinh ngày / DOB / date of birth" ngay trước; ngày ký hợp đồng hay ngày giao hàng **không** bị che. | T1; T2 (nhãn DATEOFBIRTH, cũng bắt buộc có từ khóa) | `[DOB_n]` |

`EMAIL` và `DATE_OF_BIRTH` là PII nên dẫn tới `MASK_AND_ALLOW`, nhưng **không** gắn tag `PDPL_91_2025_SENSITIVE`. Mật khẩu/PIN/CVV là `SECRET_KEY` nên dẫn tới **BLOCK**.

- **`n`** đánh số từ 1, **đếm riêng theo từng type**, theo thứ tự xuất hiện trong văn bản.
- **Cùng một giá trị thì cùng một token.** Số được so sau khi bỏ dấu cách, chấm, gạch (`090 123 4567`, `0901234567` và `+84 901234567` đều là `[PHONE_1]`). Chữ được so không phân biệt hoa thường.
- `[REDACTED_KEY]` **không** được lưu vào vault (vault.py đã bỏ qua token này), nên không bao giờ khôi phục được.
- `SOURCE_CODE` và `PROMPT_INJECTION` là **tín hiệu cấp văn bản**. Chúng không bị thay trong `sanitized_text` và có thể chồng lên các entity khác (ví dụ một đoạn code có chứa CCCD).

## 2. `detected_entities[].tier`

| tier | Tầng |
|---|---|
| `T1_REGEX` | Tầng 1: regex, Luhn, chấm điểm code |
| `T1_ENTROPY` | Tầng 1: chuỗi có entropy Shannon cao (chỉ dùng cho `SECRET_KEY`) |
| `T2_NER` | Tầng 2: mô hình NER tiếng Việt, hoặc heuristic ở chế độ lite |
| `T3_OWASP` | Tầng 3: OWASP LLM Guard |

Khi các span chồng nhau thì T1 thắng T3, T3 thắng T2. Cùng tầng thì span dài hơn thắng.

`T2_NER` có thể đến từ **mô hình** hoặc **heuristic lite**. Response không ghi rõ nguồn nào, nhưng `GET /health` có trường `tiers.t2.mode`:

| `tiers.t2.mode` | Ý nghĩa |
|---|---|
| `model` | Mô hình OpenMed đã nạp. `MEDICAL_INFO` vẫn đến từ lite, vì mô hình không có nhãn y tế. |
| `loading` | Mô hình đang nạp (khoảng 20 s sau khi khởi động). Trong lúc này request được xử lý bằng lite. |
| `lite` | Chạy heuristic. Nếu chọn `model` mà tải lỗi, `fallback_reason` ghi lý do. |
| `off` | `TIER2_ENABLED=false`. Chỉ chạy Tầng 1 và Tầng 3. |

Khi Tầng 2 bị bỏ qua hoặc giảm cấp (timeout, hàng đợi đầy, văn bản quá dài cho mô hình), response **vẫn là 200** với kết quả của Tầng 1+3. Lý do chỉ được ghi vào log của detection-engine (`degraded=tier2_timeout | tier2_busy | tier2_too_long_lite | tier2_model_loading`). Hợp đồng API không có trường cho thông tin này.

## 3. `action` và `sanitized_text`

| action | Khi nào | `sanitized_text` |
|---|---|---|
| `ALLOW` | Không phát hiện gì | Nguyên văn prompt |
| `MASK_AND_ALLOW` | Có PII | Prompt đã thay PII bằng token. Đây là bản để gửi ra AI. |
| `REROUTE_LOCAL` | Có `SOURCE_CODE`, hoặc có dữ liệu nhạy cảm khi `mode=sovereign_route` | **Nguyên văn prompt.** Dữ liệu ở lại mô hình nội bộ và gateway không lưu vault cho action này. |
| `BLOCK` | Có `PROMPT_INJECTION`/`SECRET_KEY`, hoặc có bất kỳ phát hiện nào khi `mode=strict_block`, hoặc prompt vượt `MAX_PROMPT_CHARS` | Bản xem trước đã che PII và key. Chuỗi rỗng nếu prompt quá dài. **Không được gửi đi.** |

`risk_score`: BLOCK ≥ 90; REROUTE_LOCAL từ 70 đến 85; MASK_AND_ALLOW từ 40 đến 80 (tùy loại và số lượng); ALLOW = 0.

## 4. `compliance_tags`

| tag | Khi nào |
|---|---|
| `PDPL_91_2025_SENSITIVE` | Có `VN_CCCD`, `MEDICAL_INFO`, `FINANCIAL_INFO` hoặc `BANK_CARD` |
| `PDPL_91_2025_CROSS_BORDER` | action khác `ALLOW` **và** `target_ai` là dịch vụ nước ngoài. Mặc định mọi host đều tính là nước ngoài, trừ `localhost`, `ollama`, `*.vn`, `*.local`, `*.internal`, `*.lan` (cấu hình bằng `DOMESTIC_AI_HOSTS` và `DOMESTIC_AI_SUFFIXES`). |
| `AI_LAW_134_2025_AUDIT` | Có ít nhất một phát hiện |
| `OWASP_LLM01`, `OWASP_LLM07`, `OWASP_LLM08` | Tầng 3 kết luận vi phạm nhóm tương ứng |

## 5. Offset `start` / `end`. Đọc kỹ phần này

- `start` và `end` là chỉ số **code point Unicode kiểu Python**, khoảng nửa mở `[start, end)`, tính trên `prompt_text` **gốc** (không phải văn bản đã chuẩn hóa).
- Luôn đúng: `prompt_text[start:end] == original` (trong Python).
- **JavaScript đếm chuỗi theo UTF-16.** Mọi ký tự ngoài BMP (emoji 😀, một số chữ Hán hiếm) chiếm 2 đơn vị trong JS nhưng chỉ 1 trong Python, nên offset sẽ **lệch** sau ký tự đó.
  - **Khuyến nghị cho client JS:** dùng thẳng `sanitized_text` để hiển thị hoặc thay thế văn bản. **Không** tự cắt ghép chuỗi bằng `start`/`end`.
  - Nếu thật sự cần offset, hãy đổi theo code point: `Array.from(text).slice(start, end).join("")`.
- Gateway xóa `original` (gán `null`) trước khi trả về client. Client không bao giờ thấy giá trị thật.
- Văn bản gốc chứa surrogate lẻ (JSON hợp lệ nhưng không phải UTF-8 hợp lệ) sẽ được thay bằng U+FFFD (1 ký tự thay 1 ký tự), nên offset không đổi.

## 6. `reason`

Câu tiếng Việt ngắn, **không bao giờ trích nguyên văn prompt**. Ví dụ:
- `Chặn: vi phạm LLM01 Prompt Injection, LLM07 lộ System Prompt.`
- `Đã che 2 thực thể dữ liệu cá nhân (số CCCD, số điện thoại) trước khi gửi.`

## 7. Nhận biết gateway đang rơi về mock

`mock_inspector.py` trả type `VN_ID`/`PHONE`/`PERSON`/`SECRET`, tier `personal`/`critical` và tag `PDPL_PII`. Detection-engine **không bao giờ** trả các giá trị này. Nếu dashboard thấy chúng thì gateway đang chạy ở chế độ dự phòng.
