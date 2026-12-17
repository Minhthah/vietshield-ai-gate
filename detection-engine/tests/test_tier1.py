"""Test Tầng 1. Mọi dữ liệu là giả (CCCD/thẻ/key tự đặt)."""
import statistics
import time

import pytest

import tier1_fast_filter as t1


def types_of(text: str) -> list[str]:
    return [f.type for f in t1.scan(text)]


def spans(text: str, entity_type: str) -> list[str]:
    return [text[f.start : f.end] for f in t1.scan(text) if f.type == entity_type]


# ---------------- CCCD ----------------

def test_province_table_has_63_codes():
    assert len(t1.PROVINCE_CODES) == 63


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Số CCCD của tôi là 079203001234.", ["079203001234"]),
        ("can cuoc cong dan: 001099012345", ["001099012345"]),
        ("CMND 031188004567 cấp tại Hải Phòng", ["031188004567"]),
        ("Số định danh cá nhân 079 203 001 234", ["079 203 001 234"]),  # viết cách + từ khóa
        ("Mã 079203001234 trong hệ thống", ["079203001234"]),  # không từ khóa vẫn nhận (độ tin cậy thấp)
    ],
)
def test_cccd_valid(text, expected):
    assert spans(text, "VN_CCCD") == expected


@pytest.mark.parametrize(
    "text",
    [
        "CCCD 097203001234",  # mã tỉnh 097 nằm ngoài 001-096
        "CCCD 000203001234",  # mã 000
        "CCCD 123203001234",  # mã 123
        "CCCD 0792030012345",  # 13 số
        "CCCD 07920300123",  # 11 số
        "Số hóa đơn 079203001234 đã thanh toán",  # ngữ cảnh hóa đơn, không có từ khóa CCCD
        "Mã đơn hàng: 001234567890",
        "SKU079203001234",  # dính chữ cái
        "Dãy 079 203 001 234 không có từ khóa",  # viết cách mà không có từ khóa
    ],
)
def test_cccd_invalid(text):
    assert spans(text, "VN_CCCD") == []


def cccd_finding(text):
    found = [f for f in t1.scan(text) if f.type == "VN_CCCD"]
    assert len(found) == 1, found
    return found[0]


def test_cccd_unlisted_province_in_range_accepted_with_lower_confidence():
    listed = cccd_finding("CCCD 079203001234")
    unlisted = cccd_finding("CCCD 003203001234")  # 003 không có trong bảng 63 mã nhưng thuộc 001-096
    assert unlisted.rule == "cccd_unlisted_province"
    assert unlisted.score < listed.score
    # không từ khóa: vẫn nhận nhưng thấp nhất
    bare = cccd_finding("Mã 005203001234 trong hệ thống")
    assert bare.score < unlisted.score
    assert cccd_finding("Mã 079203001234 trong hệ thống").score > bare.score


def test_cccd_unlisted_province_still_respects_negative_context():
    assert spans("Số hóa đơn 003203001234", "VN_CCCD") == []


def test_cccd_keyword_raises_confidence():
    with_kw = [f for f in t1.scan("CCCD: 079203001234") if f.type == "VN_CCCD"][0]
    without = [f for f in t1.scan("Mã 079203001234") if f.type == "VN_CCCD"][0]
    assert with_kw.score > without.score


# ---------------- SĐT ----------------

@pytest.mark.parametrize(
    "phone",
    ["0901234567", "090 123 4567", "090.123.4567", "090-123-4567", "+84 90 123 4567", "+84901234567",
     "84901234567", "(+84) 901 234 567", "0387654321", "0 912 345 678", "090 - 123 - 4567"],
)
def test_phone_formats(phone):
    text = f"Liên hệ anh ấy qua {phone} nhé"
    assert spans(text, "VN_PHONE") == [phone]


@pytest.mark.parametrize("text", ["SĐT 0101234567", "số 09012345678 dư", "0601234567", "Mã 1234567890"])
def test_phone_invalid(text):
    assert spans(text, "VN_PHONE") == []


# ---------------- MST ----------------

def test_tax_id_requires_keyword():
    assert spans("MST: 0312345678", "VN_TAX_ID") == ["0312345678"]
    assert spans("Mã số thuế 0312345678-001", "VN_TAX_ID") == ["0312345678-001"]
    assert spans("Số 0312345678 không rõ", "VN_TAX_ID") == []


def test_tax_keyword_not_leaking_to_next_number():
    text = "MST: 0312345678, SĐT: 0901234567"
    assert spans(text, "VN_TAX_ID") == ["0312345678"]


# ---------------- Thẻ / Luhn ----------------

@pytest.mark.parametrize("number", ["4111111111111111", "5555555555554444", "4532015112830366", "378282246310005"])
def test_luhn_valid(number):
    assert t1.luhn_valid(number)


@pytest.mark.parametrize("number", ["4111111111111112", "1234567812345678", "5555555555554440"])
def test_luhn_invalid(number):
    assert not t1.luhn_valid(number)


def test_bank_card_detection():
    assert spans("Số thẻ 4111 1111 1111 1111 hết hạn 12/28", "BANK_CARD") == ["4111 1111 1111 1111"]
    assert spans("Thẻ 4111-1111-1111-1111", "BANK_CARD") == ["4111-1111-1111-1111"]
    assert spans("Thẻ 4111 1111 1111 1112", "BANK_CARD") == []  # sai Luhn
    assert spans("0000000000000000", "BANK_CARD") == []


def test_bank_account_with_keyword():
    assert spans("STK 0071000123456 Vietcombank", "FINANCIAL_INFO") == ["0071000123456"]
    assert spans("Số 0071000123456 thôi", "FINANCIAL_INFO") == []


# ---------------- SECRET_KEY ----------------

@pytest.mark.parametrize(
    "secret",
    [
        "sk-proj-Ab3dEf6hIj9kLmN0pQr2StUv",
        "sk-ant-api03-AbCdEf0123456789XyZ",
        "sk-AbCdEf0123456789GhIjKlMn",
        "ghp_aBcD1234eFgH5678iJkL9012mNoP3456qRsT",
        "github_pat_11ABCDEFG0123456789_abcdefghijKLMNOP",
        "AKIAIOSFODNN7EXAMPLE",
        "AIzaSyA1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvW",
        "xoxb-1234567890-0987654321-AbCdEfGhIjKl",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk",
    ],
)
def test_secret_prefixes(secret):
    text = f"config: {secret} dùng tạm"
    found = spans(text, "SECRET_KEY")
    assert secret in found


def test_private_key_block():
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAfakefakefake\nabc123\n-----END RSA PRIVATE KEY-----"
    text = f"Đây là key:\n{pem}\nxong"
    assert spans(text, "SECRET_KEY") == [pem]


def test_private_key_block_without_end():
    text = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA"
    assert spans(text, "SECRET_KEY") == [text]


@pytest.mark.parametrize(
    "text, value",
    [
        ('password = "Hunter2@2024"', "Hunter2@2024"),
        ("DB_PASSWORD=s3cr3tP4ss", "s3cr3tP4ss"),
        ('{"api_key": "a1b2c3d4e5f6g7"}', "a1b2c3d4e5f6g7"),
        ("mật khẩu: matkhau123", "matkhau123"),
    ],
)
def test_secret_assignment_masks_value_only(text, value):
    assert spans(text, "SECRET_KEY") == [value]


@pytest.mark.parametrize(
    "text",
    [
        'api_key = "your_api_key_here"',
        "api_key = os.environ['OPENAI_API_KEY']",
        "password = settings.DB_PASSWORD",
        "token = generate_token()",
        "token: string;",
        "Chìa khóa (key) thành công là sự kiên trì; token là đơn vị văn bản.",
        "Request id 550e8400-e29b-41d4-a716-446655440000 lỗi",  # UUID
        "commit 9fceb02d0ae598e95dc970b74767f19372d61af8 fix bug",  # git SHA
        "sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "Tên biến rất_dài: process_customer_invoice_records_daily",
        "Link: https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/view",
    ],
)
def test_secret_false_positives(text):
    assert spans(text, "SECRET_KEY") == []


def test_secret_in_url_query_still_caught():
    text = "https://api.example.com/v1/data?api_key=Zx9Qw3Er7Ty1Ui5Op&page=2"
    assert spans(text, "SECRET_KEY") == ["Zx9Qw3Er7Ty1Ui5Op"]


@pytest.mark.parametrize(
    "text, expected",
    [
        # Hồi quy: "PASSWORD=" để trống không được lấy dòng kế tiếp làm giá trị.
        ("DB_HOST=localhost\nDB_PASSWORD=\nJWT_SECRET=<dien-vao>\nPORT=5432", []),
        ("SMTP_PASSWORD=\r\nSMTP_USER_NAME=ketoan", []),  # CRLF
        ("password:\n  ten_bien_khac_dai", []),
        # Giá trị thật nằm trên dòng RIÊNG của nó vẫn bị bắt, và chỉ lấy đúng giá trị đó.
        ("ADMIN_PASSWORD=\nAPI_KEY=Zq7Lm2Xc9Vb4", ["Zq7Lm2Xc9Vb4"]),
        # Cùng dòng, ngăn bằng tab/dấu cách vẫn bắt như cũ.
        ("PASSWORD =\tS3cr3t!x9", ["S3cr3t!x9"]),
    ],
)
def test_secret_assignment_does_not_cross_newline(text, expected):
    assert spans(text, "SECRET_KEY") == expected


def test_entropy_catches_unprefixed_random_key():
    key = "Zx9Qw3Er7Ty1Ui5Op2As8Df4Gh6Jk0L"
    found = [f for f in t1.scan(f"chuỗi kết nối {key}") if f.type == "SECRET_KEY"]
    assert found and found[0].tier == "T1_ENTROPY"


def test_entropy_bounds():
    assert t1.shannon_entropy("aaaa") == 0
    assert abs(t1.shannon_entropy("abcd") - 2.0) < 1e-9
    # 16 ký tự khác nhau: tối đa log2(16) = 4.0 -> ngưỡng 4.5 không bao giờ đạt.
    assert t1.shannon_entropy("0123456789abcdef") == pytest.approx(4.0)


# ---------------- SOURCE_CODE ----------------

PY_CODE = '''import os
from typing import List

def load_users(path: str) -> List[str]:
    with open(path) as f:
        return [line.strip() for line in f]
'''
JS_CODE = """const express = require('express');
const app = express();
app.get('/api', (req, res) => {
  res.json({ ok: true });
});
"""
SQL_CODE = "Tối ưu câu này giúp tôi: SELECT id, name FROM customers WHERE region = 'HCM' ORDER BY id;"


@pytest.mark.parametrize("code", [PY_CODE, JS_CODE, SQL_CODE, "def hello():\n    return 1", "```python\nprint('x')\n```"])
def test_source_code_detected(code):
    assert "SOURCE_CODE" in types_of(code)


@pytest.mark.parametrize(
    "prose",
    [
        "Hôm nay công ty tổ chức họp tổng kết quý. Mọi người chuẩn bị báo cáo doanh thu, chi phí và kế hoạch "
        "cho quý tới; trưởng phòng sẽ trình bày trước ban giám đốc.\n    Lưu ý: nộp trước 17h.",
        "Hãy viết giúp tôi một email cảm ơn khách hàng đã tin tưởng sử dụng dịch vụ (gói Premium) trong năm qua.",
        "Giải thích khái niệm class và function trong lập trình hướng đối tượng cho người mới.",
        "Please select one option from the list below and return the form.",
    ],
)
def test_prose_not_code(prose):
    assert "SOURCE_CODE" not in types_of(prose)


def test_clean_text_has_no_findings():
    assert t1.scan("Xin chào, hãy tóm tắt bài báo về kinh tế Việt Nam năm 2025 giúp tôi.") == []


# ---------------- Hiệu năng ----------------

def test_tier1_latency_median_under_5ms():
    sample = (
        "Hợp đồng lao động giữa Công ty TNHH An Phát và ông Nguyễn Văn An, CCCD 079203001234, "
        "SĐT 090 123 4567, MST 0312345678. Lương chuyển vào STK 0071000123456. "
    )
    text = (sample * (1000 // len(sample) + 1))[:1000]
    t1.scan(text)  # làm nóng regex
    timings = []
    for _ in range(200):
        t = time.perf_counter()
        t1.scan(text)
        timings.append((time.perf_counter() - t) * 1000)
    assert statistics.median(timings) < 5.0, f"median={statistics.median(timings):.2f}ms"


# ---------------- EMAIL / DATE_OF_BIRTH / mật khẩu-PIN-CVV (quyết định nhóm sau Bước 3) ----------------

@pytest.mark.parametrize(
    "text, email",
    [("Liên hệ an.nguyen@congty.vn nhé", "an.nguyen@congty.vn"), ("mail: Tran_B+hr@mail.example.com.", "Tran_B+hr@mail.example.com"),
     ("<ho.ten@gmail.com>", "ho.ten@gmail.com")],
)
def test_email(text, email):
    assert spans(text, "EMAIL") == [email]


@pytest.mark.parametrize("text", ["giá 100@ mỗi kg", "user@localhost", "dùng @mention trong Slack", "a@b"])
def test_email_negative(text):
    assert spans(text, "EMAIL") == []


@pytest.mark.parametrize(
    "text, dob",
    [("Ngày sinh: 12/03/1990", "12/03/1990"), ("sinh ngày 5-7-1988 tại Huế", "5-7-1988"),
     ("DOB 1992-11-30", "1992-11-30"), ("Ông An, sinh ngày 12 tháng 3 năm 1990", "ngày 12 tháng 3 năm 1990"),
     ("NS: 01.01.2001", "01.01.2001")],
)
def test_dob_with_context(text, dob):
    assert spans(text, "DATE_OF_BIRTH") == [dob]


@pytest.mark.parametrize(
    "text",
    ["Hợp đồng ký ngày 12/03/2024.", "Giao hàng 5-7-2025", "Ngày sinh nhật công ty là 12/03 hằng năm",
     "Ngày sinh: 12/03/1990 và ngày ký 01/01/2024 khác nhau"],
)
def test_dob_requires_context(text):
    found = spans(text, "DATE_OF_BIRTH")
    assert "12/03/2024" not in found and "5-7-2025" not in found and "01/01/2024" not in found


@pytest.mark.parametrize(
    "text, value",
    [("Mật khẩu là Hoa@2024", "Hoa@2024"), ("password is hunter22", "hunter22"),
     ("mật khẩu của tài khoản admin: QuanTri#99", "QuanTri#99"), ("mã PIN là 4821", "4821"),
     ("PIN: 102938", "102938"), ("CVV 382", "382"), ("thẻ Visa, cvv: 091", "091")],
)
def test_password_pin_cvv_with_keyword(text, value):
    assert spans(text, "SECRET_KEY") == [value]


@pytest.mark.parametrize(
    "text",
    ["Mật khẩu là gì?", "Quên password thì làm sao?", "Pin 4000 mAh dùng được 2 ngày", "pin sạc 20000 mAh",
     "Thay pin 3 lần rồi", "mật khẩu là gì vậy bạn", "Mã số 4821 không phải mã pin"],
)
def test_password_pin_negative(text):
    assert spans(text, "SECRET_KEY") == []
