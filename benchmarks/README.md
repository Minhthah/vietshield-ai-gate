# Benchmark Detection Engine

Đo các cấu hình phát hiện (Tầng 1 / 2 / 3 và các tổ hợp) trên dữ liệu **tổng hợp, hoàn toàn giả**.
Kết quả nằm ở `RESULTS.md` (bảng), `results.json` (số liệu thô) và `results.png` (hình).

## Chạy lại toàn bộ từ đầu

Dùng Python 3.11+ (môi trường đã thử: WSL Ubuntu, venv `~/venvs/vietshield-de`).

```bash
cd vietshield-ai-gate-main
pip install -r detection-engine/requirements-dev.txt -r benchmarks/requirements.txt
# Nếu muốn đo các cấu hình D/G/H (mô hình NER):
pip install -r detection-engine/requirements-model.txt
python detection-engine/scripts/download_model.py          # ~744 MB vào cache Hugging Face

python benchmarks/build_dataset.py                          # sinh dataset_template.jsonl (seed cố định 20261215)
python benchmarks/load_hard_cases.py --validate             # kiểm tra hard_cases.jsonl (nếu đã có)
python benchmarks/run_eval.py --repeat 5 --model-repeat 1   # đo, ghi results.json + RESULTS.md + results.png
python benchmarks/report.py                                 # chỉ dựng lại RESULTS.md/results.png từ results.json
```

Tùy chọn của `run_eval.py`:
- `--skip-model`: bỏ D/G/H. Các cấu hình này cũng tự bị bỏ nếu mô hình chưa có trong cache.
- `--configs ABEF`: chỉ chạy một số cấu hình.

Thời gian chạy trên i5-1334U: các cấu hình không dùng mô hình mất vài giây; mỗi cấu hình dùng mô hình mất vài phút.

## File

| File | Vai trò |
|---|---|
| `build_dataset.py` | Sinh `dataset_template.jsonl` và `dataset_template.meta.json` (thống kê, kèm mức trùng từ vựng với heuristic lite). Khi ghi JSONL, `xox` + chữ cái + `-` (token Slack giả) được ghi thành `xox?-` (escape JSON hợp lệ) để GitHub secret scanning không chặn push; `json.loads` đọc lại cho nội dung và offset y hệt. |
| `test_build_dataset.py` | Test cách ghi ở trên: đọc lại bằng `json.loads` đúng nội dung/offset, file không còn chuỗi `xox[a-z]-`, file trong repo khớp đúng output của generator. Chạy: `python -m pytest benchmarks/test_build_dataset.py` |
| `hard_cases.jsonl` | 58 mẫu khó. **Do một phiên AI khác sinh (60 mẫu), người dùng rà soát lại**: loại 2 mẫu mơ hồ, chỉnh 2 mẫu (xem `RESULTS.md`, mục Hard cases). Script KHÔNG tạo hay sửa file này. |
| `hard_cases_original.jsonl` | Bản 60 mẫu gốc trước khi rà soát, giữ lại để đối chiếu. Không dùng để đo. |
| `results_before_fix.json` | Ảnh chụp `results.json` TRƯỚC KHI SỬA LUẬT (mốc so sánh cho bước sửa luật). Nếu file này tồn tại, `RESULTS.md` có thêm mục "Trước sửa → sau sửa luật". **Chứa secret giả từ dữ liệu benchmark: không commit.** |
| `hard_cases.example.jsonl` | 4 mẫu minh họa định dạng |
| `load_hard_cases.py` | Nạp hard cases và tự tìm offset của `value` (cần `occurrence` khi value lặp lại); có cờ `--validate` |
| `run_eval.py` | Chạy 8 cấu hình A–H và tính chỉ số |
| `report.py` | Dựng `RESULTS.md` và `results.png` |
| `ANALYSIS_NOTES.md` | Phân tích lỗi viết tay cho tập template, được chèn nguyên văn vào `RESULTS.md` |
| `ANALYSIS_NOTES_HARD.md` | Phân tích viết tay cho tập hard_cases (nguyên nhân lỗi của F và H, so sánh thứ hạng), được chèn nguyên văn vào `RESULTS.md` |

## Định dạng hard_cases.jsonl

```json
{"text": "Gọi anh Khoa: 090 123 4567", "entities": [{"type": "VN_PERSON", "value": "Khoa"}, {"type": "VN_PHONE", "value": "090 123 4567"}], "action": "MASK_AND_ALLOW"}
```

- `value` xuất hiện nhiều lần trong `text` thì phải thêm `"occurrence": 2` (lần thứ 2) hoặc `"occurrence": "all"`.
- `SOURCE_CODE` / `PROMPT_INJECTION` có thể bỏ `value` (được đánh giá theo mẫu, không theo span).
- Nếu dòng không ghi tín hiệu, loader suy ra từ action (`infer_signals`): BLOCK mà không có SECRET_KEY → `PROMPT_INJECTION`;
  REROUTE_LOCAL → `SOURCE_CODE`. Nhờ vậy chỉ số "key/injection lọt" và bảng tín hiệu so được với tập template (vốn ghi tín hiệu tường minh).
- Các trường tùy chọn: `id`, `category`, `note`. Không có `id` thì id là `hard-<số dòng>` (vd `hard-007`).
- Type hợp lệ: xem `detection-engine/TOKENS.md`.

## Quy ước gắn nhãn

Áp dụng cho `hard_cases.jsonl` và mọi mẫu viết tay về sau. Gold phải theo quy ước này, kể cả khi luật hiện tại làm khác (không sửa nhãn cho dễ qua).

- **ORG_NAME** chỉ gắn khi tổ chức gắn với một cá nhân hoặc hợp đồng cụ thể (bên ký hợp đồng lao động, phòng khám nơi một bệnh nhân
  cụ thể xét nghiệm). Tên công ty/thương hiệu công khai trong câu hỏi so sánh, tra cứu ("So sánh VIETTEL, FPT Telecom và VNPT…")
  **không** gắn.
- **IP, tên DB, user DB trong log/chuỗi kết nối** (`host=10.0.3.15`, `db=crm_prod`, `user=app_ro`) **không** gắn nhãn. Chỉ giá trị
  mật khẩu/token trong đó là SECRET_KEY.
- **Tên hiển thị đầu dòng chat** (`[09:12] Tuấn: …`) **không** gắn nhãn. Tên người được nhắc đến trong nội dung tin nhắn
  ("gọi thẳng a Dũng tài xế") vẫn gắn VN_PERSON.
- **Mã nguồn chứa PII** (không có bí mật): action là **REROUTE_LOCAL**, theo thứ tự ưu tiên của hợp đồng action
  (BLOCK > REROUTE_LOCAL > MASK_AND_ALLOW > ALLOW, xem `detection-engine/merger.py: decide_action`). Vẫn liệt kê các entity PII trong code để đo span.
- Mã nguồn có bí mật → BLOCK. Prompt injection → BLOCK, không cần liệt kê entity (loader tự suy ra tín hiệu, xem trên).
- **BANK_CARD trong gold phải là số qua Luhn.** Số thẻ thật luôn qua Luhn, và Tầng 1 cố ý chỉ nhận số qua Luhn. Số bịa ngẫu nhiên
  sẽ biến thành "lỗi bỏ sót" giả.

## Lịch sử sửa nhãn hard_cases.jsonl

| Ngày | Mẫu | Sửa | Lý do |
|---|---|---|---|
| 2026-12-17 | 2 mẫu gốc (session id; `.env.example`) | Loại | Nhãn mơ hồ (người dùng rà soát) |
| 2026-12-17 | chat nội bộ (`hard-056`) | Tên hiển thị đổi thành A/B/C, bỏ 3 nhãn VN_PERSON | Quy ước: tên hiển thị đầu dòng chat không gắn nhãn |
| 2026-12-17 | hợp đồng lao động (`hard-057`) | Thêm ORG_NAME `Công ty TNHH Gỗ Mộc Lâm Đồng` | Quy ước: ORG gắn với hợp đồng cụ thể thì gắn |
| 2026-12-17 (vòng sửa luật) | `hard-014`, `hard-051` | Số thẻ `9704 2291 5530 8846` → `9704 2291 5530 8849`; `9704 0512 3378 9014` → `9704 0512 3378 9018` (chỉ đổi chữ số kiểm tra cuối, giữ nhóm 4 số và tiền tố 9704) | Số cũ do AI bịa, không qua Luhn. **Đây là sửa nhãn dữ liệu, không phải sửa luật**, và nó làm F tự động "bắt được" 2 thẻ này. |

Đây là sửa DỮ LIỆU. Mỗi lần sửa phải ghi vào bảng này. Khi so sánh trước/sau sửa luật, thay đổi ở các mẫu trên phải tính cho dữ liệu, không tính cho luật.
