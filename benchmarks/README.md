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
| `build_dataset.py` | Sinh `dataset_template.jsonl` và `dataset_template.meta.json` (thống kê, kèm mức trùng từ vựng với heuristic lite) |
| `hard_cases.jsonl` | **Do TV2 tự viết tay.** Script KHÔNG tạo hay sửa file này. |
| `hard_cases.example.jsonl` | 4 mẫu minh họa định dạng |
| `load_hard_cases.py` | Nạp hard cases và tự tìm offset của `value` (cần `occurrence` khi value lặp lại); có cờ `--validate` |
| `run_eval.py` | Chạy 8 cấu hình A–H và tính chỉ số |
| `report.py` | Dựng `RESULTS.md` và `results.png` |
| `ANALYSIS_NOTES.md` | Phân tích lỗi viết tay, được chèn nguyên văn vào `RESULTS.md` |

## Định dạng hard_cases.jsonl

```json
{"text": "Gọi anh Khoa: 090 123 4567", "entities": [{"type": "VN_PERSON", "value": "Khoa"}, {"type": "VN_PHONE", "value": "090 123 4567"}], "action": "MASK_AND_ALLOW"}
```

- `value` xuất hiện nhiều lần trong `text` thì phải thêm `"occurrence": 2` (lần thứ 2) hoặc `"occurrence": "all"`.
- `SOURCE_CODE` / `PROMPT_INJECTION` có thể bỏ `value` (được đánh giá theo mẫu, không theo span).
- Các trường tùy chọn: `id`, `category`, `note`.
- Type hợp lệ: xem `detection-engine/TOKENS.md`.
