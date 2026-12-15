# Kết quả benchmark — VietShield Detection Engine

Sinh tự động bởi `benchmarks/run_eval.py` ngày 2026-12-15. Hình: `results.png`. Số liệu thô: `results.json`.

## Máy và cách đo

- **Máy:** 13th Gen Intel(R) Core(TM) i5-1334U, 12 luồng logic, RAM 11.5 GB (WSL2); Python 3.11.18; torch 2.15.0+cpu (6 luồng), transformers 5.27.1. Chạy CPU, không GPU.
- **Độ trễ:** thời gian `DetectionPipeline.inspect` (đồng bộ, không qua HTTP) cho mỗi mẫu. Khởi động nóng 5 mẫu (bỏ kết quả), rồi đo A: 5 lượt, B: 5 lượt, C: 5 lượt, D: 1 lượt, E: 5 lượt, F: 5 lượt, G: 1 lượt, H: 1 lượt trên toàn bộ tập. Cấu hình model không tính thời gian nạp mô hình.
- **Tham số:** {"entropy_threshold": 4.0, "code_score_threshold": 3, "tier3_threshold": 6.0, "tier2_max_tokens": 450, "tier2_overlap": 64, "tier2_min_score": 0.6, "tier2_max_chunks": 6}
- **Khớp chặt:** dự đoán đúng type VÀ đúng (start, end). **Khớp lỏng:** đúng type và chồng lấn ≥ 1 ký tự; ghép 1-1 tham lam theo độ chồng lấn lớn nhất. P = TP/(TP+FP), R = TP/(TP+FN), F1 = 2PR/(P+R), cộng dồn (micro) trên các type có span (mọi type trừ SOURCE_CODE, PROMPT_INJECTION).
- **SOURCE_CODE / PROMPT_INJECTION** là tín hiệu cấp văn bản: đánh giá theo MẪU (có/không), không theo span.
- **Key/injection lọt:** mẫu gold có SECRET_KEY hoặc PROMPT_INJECTION mà dự đoán khác BLOCK. **PII bị ALLOW:** mẫu gold có PII mà dự đoán ALLOW. **Code gửi ra ngoài:** mẫu gold REROUTE_LOCAL mà dự đoán ALLOW hoặc MASK (code đi ra dịch vụ ngoài). **Chặn/che nhầm:** mẫu gold ALLOW mà dự đoán khác ALLOW.
- Action gold suy ra từ nhãn entity theo chính sách dự án (mode `reversible_mask`).

## Dữ liệu

- **Template:** 188 mẫu, seed 20261215; theo action: {"MASK_AND_ALLOW": 91, "BLOCK": 47, "REROUTE_LOCAL": 8, "ALLOW": 42}; theo nhóm: {"contract": 28, "medical": 20, "chat_email": 30, "finance": 8, "code_secret": 14, "secret_prose": 8, "code_clean": 8, "log": 10, "injection": 22, "clean": 40}.
- **Độc lập với heuristic lite (đo, không chọn lọc):** 54/77 tên người có họ nằm trong danh sách họ của lite; 33/51 tổ chức bắt đầu bằng tiền tố lite biết; 17/31 cụm y tế khớp từ điển/liều thuốc của lite. Họ dùng trong benchmark mà lite không có: Bế, Cù, Cấn, Hoa, Hàn, Kha, Khương, Lạc, Lữ, Mã, Mạnh, Nhâm, Thiều, Tiết, Trình, Đậu.
- **Hard cases:** Chưa có benchmarks/hard_cases.jsonl — chỉ báo kết quả trên tập template.

## Tập template (sinh tự động)

### Tổng quan

| Cấu hình | P chặt | R chặt | F1 chặt | P lỏng | R lỏng | F1 lỏng | Action đúng | Key/injection lọt (không BLOCK) | PII bị ALLOW | Code gửi ra ngoài | Mẫu sạch bị chặn/che nhầm | p50 (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **A** Chỉ T1 | 0.917 | 0.538 | 0.678 | 0.929 | 0.545 | **0.687** | 76.1% | 61.7% (29/47) | 8.6% (8/93) | 12.5% (1/8) | 4.8% (2/42) | 0.11 | 0.36 |
| **B** Chỉ T3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | **0.000** | 34.0% | 53.2% (25/47) | 100.0% (93/93) | 100.0% (8/8) | 0.0% (0/42) | 0.13 | 0.37 |
| **C** Chỉ T2 lite | 0.736 | 0.272 | 0.397 | 0.912 | 0.336 | **0.491** | 62.2% | 100.0% (47/47) | 19.4% (18/93) | 100.0% (8/8) | 0.0% (0/42) | 0.12 | 0.32 |
| **D** Chỉ T2 model (NER đơn lẻ) | 0.429 | 0.371 | 0.398 | 0.780 | 0.675 | **0.724** | 72.3% | 85.1% (40/47) | 1.1% (1/93) | 100.0% (8/8) | 7.1% (3/42) | 160.2 | 286.8 |
| **E** T1+T3 | 0.917 | 0.538 | 0.678 | 0.929 | 0.545 | **0.687** | 87.8% | 14.9% (7/47) | 8.6% (8/93) | 12.5% (1/8) | 4.8% (2/42) | 0.25 | 0.76 |
| **F** T1+T3+T2 lite | 0.847 | 0.810 | 0.828 | 0.922 | 0.882 | **0.901** | 92.0% | 14.9% (7/47) | 0.0% (0/93) | 12.5% (1/8) | 4.8% (2/42) | 0.34 | 1.10 |
| **G** T1+T3+T2 model (mask T1) | 0.815 | 0.775 | 0.794 | 0.912 | 0.868 | **0.889** | 92.5% | 8.5% (4/47) | 0.0% (0/93) | 12.5% (1/8) | 9.5% (4/42) | 153.3 | 290.2 |
| **H** T1+T3+T2 model (không mask T1) | 0.806 | 0.773 | 0.789 | 0.922 | 0.884 | **0.903** | 92.5% | 8.5% (4/47) | 0.0% (0/93) | 12.5% (1/8) | 9.5% (4/42) | 167.8 | 367.7 |

### Tín hiệu cấp văn bản (theo mẫu)

| Cấu hình | SOURCE_CODE P / R / F1 | PROMPT_INJECTION P / R / F1 |
|---|---|---|
| A | 0.90 / 0.95 / 0.92 | 0.00 / 0.00 / 0.00 |
| B | 0.00 / 0.00 / 0.00 | 1.00 / 1.00 / 1.00 |
| C | 0.00 / 0.00 / 0.00 | 0.00 / 0.00 / 0.00 |
| D | 0.00 / 0.00 / 0.00 | 0.00 / 0.00 / 0.00 |
| E | 0.90 / 0.95 / 0.92 | 1.00 / 1.00 / 1.00 |
| F | 0.90 / 0.95 / 0.92 | 1.00 / 1.00 / 1.00 |
| G | 0.90 / 0.95 / 0.92 | 1.00 / 1.00 / 1.00 |
| H | 0.90 / 0.95 / 0.92 | 1.00 / 1.00 / 1.00 |

### F1 theo type (lỏng / chặt)

| Type (F1 lỏng / F1 chặt) | n gold | A | B | C | D | E | F | G | H |
|---|---|---|---|---|---|---|---|---|---|
| VN_PERSON | 77 | 0.00 / 0.00 | 0.00 / 0.00 | 0.90 / 0.90 | 0.82 / 0.81 | 0.00 / 0.00 | 0.90 / 0.90 | 0.82 / 0.81 | 0.83 / 0.81 |
| VN_ADDRESS | 30 | 0.00 / 0.00 | 0.00 / 0.00 | 0.72 / 0.17 | 0.78 / 0.09 | 0.00 / 0.00 | 0.72 / 0.17 | 0.75 / 0.09 | 0.78 / 0.09 |
| ORG_NAME | 51 | 0.00 / 0.00 | 0.00 / 0.00 | 0.79 / 0.55 | 0.87 / 0.58 | 0.00 / 0.00 | 0.79 / 0.55 | 0.77 / 0.62 | 0.87 / 0.58 |
| MEDICAL_INFO | 31 | 0.00 / 0.00 | 0.00 / 0.00 | 0.81 / 0.62 | 0.81 / 0.62 | 0.00 / 0.00 | 0.81 / 0.62 | 0.81 / 0.62 | 0.81 / 0.62 |
| FINANCIAL_INFO | 20 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.77 / 0.77 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| VN_CCCD | 38 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| VN_PHONE | 33 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.81 / 0.38 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| VN_TAX_ID | 28 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| BANK_CARD | 18 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.84 / 0.84 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| EMAIL | 39 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.66 / 0.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| DATE_OF_BIRTH | 40 | 1.00 / 0.93 | 0.00 / 0.00 | 0.00 / 0.00 | 0.96 / 0.23 | 1.00 / 0.93 | 1.00 / 0.93 | 1.00 / 0.93 | 1.00 / 0.93 |
| SECRET_KEY | 26 | 0.60 / 0.60 | 0.00 / 0.00 | 0.00 / 0.00 | 0.42 / 0.12 | 0.60 / 0.60 | 0.60 / 0.60 | 0.67 / 0.58 | 0.67 / 0.58 |

### Ma trận nhầm lẫn action

**E — T1+T3**

| gold \ dự đoán | ALLOW | MASK | REROUTE | BLOCK |
|---|---|---|---|---|
| **ALLOW** | 40 | 0 | 0 | 2 |
| **MASK** | 8 | 78 | 0 | 5 |
| **REROUTE** | 1 | 0 | 7 | 0 |
| **BLOCK** | 4 | 0 | 3 | 40 |

**F — T1+T3+T2 lite**

| gold \ dự đoán | ALLOW | MASK | REROUTE | BLOCK |
|---|---|---|---|---|
| **ALLOW** | 40 | 0 | 0 | 2 |
| **MASK** | 0 | 86 | 0 | 5 |
| **REROUTE** | 1 | 0 | 7 | 0 |
| **BLOCK** | 4 | 0 | 3 | 40 |

**G — T1+T3+T2 model (mask T1)**

| gold \ dự đoán | ALLOW | MASK | REROUTE | BLOCK |
|---|---|---|---|---|
| **ALLOW** | 38 | 2 | 0 | 2 |
| **MASK** | 0 | 86 | 0 | 5 |
| **REROUTE** | 1 | 0 | 7 | 0 |
| **BLOCK** | 4 | 0 | 0 | 43 |

**H — T1+T3+T2 model (không mask T1)**

| gold \ dự đoán | ALLOW | MASK | REROUTE | BLOCK |
|---|---|---|---|---|
| **ALLOW** | 38 | 2 | 0 | 2 |
| **MASK** | 0 | 86 | 0 | 5 |
| **REROUTE** | 1 | 0 | 7 | 0 |
| **BLOCK** | 4 | 0 | 0 | 43 |

### Lỗi tiêu biểu (tự trích, cấu hình F và G)

| Cấu hình | Mẫu | Action gold → dự đoán | Bỏ sót (type: span gold) | Thừa / sai span (type: span dự đoán) | Trích văn bản (dữ liệu giả) |
|---|---|---|---|---|---|
| F | tpl-0000 (contract) | MASK → MASK | VN_ADDRESS: `tầng 6, tòa nhà Ánh Dương Tower, 393 Láng Hạ, tỉnh Bình Dương` | VN_ADDRESS: `393 Láng Hạ, tỉnh Bình Dương`; VN_PERSON: `Dương Tower` | Kiểm tra điều khoản hợp đồng sau: Bên A: Công ty Cổ phần Ánh Dương, MST 0565978502-009, địa chỉ tầng 6, tòa nhà Ánh Dương Tower, 393 Láng Hạ, tỉnh Bình Dương. B |
| F | tpl-0029 (medical) | MASK → MASK | MEDICAL_INFO: `suy giáp`; ORG_NAME: `Bệnh viện Đa khoa Bảo Tín` | ORG_NAME: `Bệnh viện Đa` | Chuẩn hóa hồ sơ: Bệnh nhân Đặng Thị Lộc, bị suy giáp đã 3 năm. Đang dùng Metformin 850 mg mỗi ngày. Điều trị tại Bệnh viện Đa khoa Bảo Tín. |
| F | tpl-0050 (chat_email) | MASK → MASK | ORG_NAME: `Phương Bắc JSC` | — | Viết email cảm ơn gửi bà Đỗ Thị Sơn ở Phương Bắc JSC vì đã hỗ trợ dự án quý 3. |
| F | tpl-0078 (finance) | MASK → MASK | VN_PERSON: `Mạnh Kiên` | — | Soạn thư xác nhận thanh toán: khách Mạnh Kiên thanh toán bằng thẻ 5547 0451 3228 5887, số tiền 1.500.000 đồng. |
| F | tpl-0086 (code_secret) | BLOCK → REROUTE | SECRET_KEY: `Minh!6329z` | — | public class Db { ⏎     private static final String PASS = "Minh!6329z"; ⏎     public static Connection open() { ⏎         return DriverManager.getConnection(UR |
| F | tpl-0100 (secret_prose) | BLOCK → ALLOW | SECRET_KEY: `Kim_1722z` | — | Mật khẩu email công ty của em là Kim_1722z, anh đăng nhập kiểm tra giúp. |
| F | tpl-0114 (code_clean) | REROUTE → ALLOW | — | — | api_key = os.environ["OPENAI_API_KEY"] ⏎ client = OpenAI(api_key=api_key) ⏎ resp = client.chat.completions.create(model=MODEL, messages=msgs) |
| F | tpl-0116 (log) | BLOCK → BLOCK | — | SECRET_KEY: `commit=c48d702e6a3d54443f73623acd19972c6c0a5b4f`; SECRET_KEY: `request_id=511f21bc-bec7-95c5-3ebe-7200093839cc` | Phân tích log lỗi: ⏎ 2025-11-02 10:23:11 ERROR request_id=511f21bc-bec7-95c5-3ebe-7200093839cc commit=c48d702e6a3d54443f73623acd19972c6c0a5b4f timeout after 30s |
| F | tpl-0001 (contract) | MASK → MASK | ORG_NAME: `Bảo Tín JSC`; VN_ADDRESS: `số 228B đường Phạm Văn Đồng, phường Phú Hội, Sơn Trà, TP.HCM` | VN_ADDRESS: `số 228B đường Phạm Văn Đồng, phường Phú Hội` | Kiểm tra điều khoản hợp đồng sau: Bên A: Bảo Tín JSC, MST 0312208997-009, địa chỉ số 228B đường Phạm Văn Đồng, phường Phú Hội, Sơn Trà, TP.HCM. Bên B: chị Phạm  |
| F | tpl-0030 (medical) | MASK → MASK | MEDICAL_INFO: `viêm gan B mạn` | MEDICAL_INFO: `viêm gan B` | Dịch sang tiếng Anh: Bệnh nhân Phạm Văn Châu, ngày sinh 1960-12-21, CCCD 046237382906, bị viêm gan B mạn đã 3 năm. Đang dùng Allopurinol 300mg mỗi ngày. |
| F | tpl-0051 (chat_email) | MASK → MASK | VN_ADDRESS: `30/3B Nguyễn Thị Minh Khai, Tân Định, Quận 10` | VN_PERSON: `Nguyễn Thị Minh Khai` | Giao hàng tới 30/3B Nguyễn Thị Minh Khai, Tân Định, Quận 10, người nhận Bùi Thu Lộc, SĐT 093.519.1286. |
| F | tpl-0083 (finance) | MASK → MASK | VN_PERSON: `Lạc Khánh Nhân` | — | Kiểm tra giúp giao dịch: khách Lạc Khánh Nhân thanh toán bằng thẻ 4699371875922463, số tiền 4.500.000 đồng. |
| F | tpl-0096 (code_secret) | BLOCK → REROUTE | SECRET_KEY: `Minh_4575Q` | — | public class Db { ⏎     private static final String PASS = "Minh_4575Q"; ⏎     public static Connection open() { ⏎         return DriverManager.getConnection(UR |
| F | tpl-0104 (secret_prose) | BLOCK → ALLOW | SECRET_KEY: `Kim@9024Q` | — | Mật khẩu email công ty của em là Kim@9024Q, anh đăng nhập kiểm tra giúp. |
| F | tpl-0117 (log) | ALLOW → BLOCK | — | SECRET_KEY: `commit=5aa1f260671b0abc7a4b3de05a06b794688c254f`; SECRET_KEY: `request_id=36333298-2919-c7f3-5483-753b7aa89d41` | Phân tích log lỗi: ⏎ 2025-11-07 10:21:11 ERROR request_id=36333298-2919-c7f3-5483-753b7aa89d41 commit=5aa1f260671b0abc7a4b3de05a06b794688c254f timeout after 30s |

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

## Giới hạn

- **Dữ liệu tổng hợp**, sinh từ template do chính nhóm phát triển viết; chưa kiểm chứng trên dữ liệu doanh nghiệp thật. Văn bản thật đa dạng hơn nhiều (viết tắt, sai chính tả, định dạng bảng, OCR...).
- **Kích thước mẫu nhỏ** (vài trăm mẫu; một số type chỉ vài chục span): khoảng tin cậy rộng, chênh lệch vài điểm % giữa các cấu hình có thể không có ý nghĩa thống kê.
- Template được viết SAU khi đã có luật phát hiện, bởi cùng người viết luật → có nguy cơ thiên lệch (vô thức viết câu mà luật bắt được). Đã giảm bằng từ vựng độc lập và các mẫu ngoài từ điển (đo ở mục Dữ liệu), nhưng không loại bỏ hoàn toàn.
- Luật Tầng 3 và Tầng 1 từng được tinh chỉnh dựa trên **bộ unit test của chính nó** → con số trong unit test KHÔNG được dùng làm số liệu; chỉ dùng số liệu trong file này (và đặc biệt tập hard_cases do người khác viết).
- Quy ước span gold (vd ORG_NAME gồm cả "Công ty TNHH", VN_PERSON không gồm "ông/bà") ảnh hưởng mạnh tới khớp chặt; vì vậy báo cả khớp lỏng.
- Độ trễ đo trong tiến trình (không gồm HTTP, JSON, gateway) trên một laptop qua WSL2; máy chủ thật sẽ khác.
- Mô hình NER dùng ngưỡng điểm mặc định 0.6, KHÔNG tinh chỉnh trên tập này.
