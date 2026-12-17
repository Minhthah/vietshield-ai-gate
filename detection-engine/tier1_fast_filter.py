"""Tầng 1 — bộ lọc nhanh: chỉ regex + toán (Luhn, Shannon entropy), không gọi mô hình.

Mục tiêu < 5 ms cho văn bản ~1000 ký tự. Mọi span trả về là offset trên văn bản GỐC.
Các luật dựa vào ngữ cảnh (từ khóa gần đó) so khớp trên cửa sổ đã bỏ dấu (`textnorm.fold`)
nên "căn cước", "can cuoc", "CĂN CƯỚC" đều khớp như nhau.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from findings import Finding
from textnorm import fold

# ---------------------------------------------------------------------------
# Tiện ích ngữ cảnh
# ---------------------------------------------------------------------------


def _kw_before(text: str, start: int, kw: re.Pattern[str], width: int = 40, adjacent: bool = True) -> bool:
    """Có từ khóa trong `width` ký tự trước `start` không.

    adjacent=True: giữa từ khóa (lần xuất hiện cuối) và con số KHÔNG được có chữ số khác,
    tránh trường hợp "MST: 0312345678, SĐT: 0901234567" gán nhầm SĐT thành MST.
    """
    window = fold(text[max(0, start - width) : start])
    last = None
    for m in kw.finditer(window):
        last = m
    if last is None:
        return False
    return not (adjacent and re.search(r"\d", window[last.end() :]))


def _kw_after(text: str, end: int, kw: re.Pattern[str], width: int = 24) -> bool:
    window = fold(text[end : end + width])
    m = kw.search(window)
    return bool(m) and not re.search(r"\d", window[: m.start()])


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


# Ranh giới: không dính chữ số hay chữ cái ASCII (tránh cắt giữa mã kiểu "INV079123456789").
_LB = r"(?<![0-9A-Za-z])"
_RB = r"(?![0-9A-Za-z])"

# ---------------------------------------------------------------------------
# VN_CCCD — 12 số, 3 số đầu là mã tỉnh nơi đăng ký khai sinh
# ---------------------------------------------------------------------------
# Danh sách mã tỉnh theo Thông tư 07/2016/TT-BCA (63 tỉnh/thành trước sáp nhập 2025).
# - Mã trong bảng           -> độ tin cậy cao.
# - Mã ngoài bảng nhưng trong 001-096 -> vẫn nhận, độ tin cậy thấp hơn. Lý do: số CCCD
#   ghi mã nơi đăng ký khai sinh; sau sáp nhập tỉnh (2025) CCCD cấp mới có thể vẫn mang
#   mã cũ hoặc mã chưa có trong bảng này, nên không loại hẳn.
# - Ngoài 001-096 (vd 000, 097, 1xx) -> không phải CCCD.
PROVINCE_CODES: frozenset[str] = frozenset(
    "001 002 004 006 008 010 011 012 014 015 017 019 020 022 024 025 026 027 030 031 "
    "033 034 035 036 037 038 040 042 044 045 046 048 049 051 052 054 056 058 060 062 "
    "064 066 067 068 070 072 074 075 077 079 080 082 083 084 086 087 089 091 092 093 "
    "094 095 096".split()
)
_CCCD_COMPACT = re.compile(_LB + r"\d{12}" + _RB)
# Dạng viết cách "079 203 001 234" — chỉ nhận khi có từ khóa (dễ trùng số khác).
_CCCD_SPACED = re.compile(_LB + r"\d{3}(?:[ .\-]\d{3}){3}" + _RB)
_CCCD_KW = re.compile(
    r"\b(?:cccd|cmnd|cmt|can cuoc(?: cong dan)?|the can cuoc|chung minh(?: nhan dan| thu)?|"
    r"(?:so )?dinh danh(?: ca nhan)?|citizen id|national id|id card|id number)\b"
)
# Ngữ cảnh "phủ định": số hóa đơn, mã đơn hàng... thì bỏ qua nếu không có từ khóa CCCD.
_CCCD_NEG = re.compile(
    r"\b(?:hoa don|don hang|ma don|van don|invoice|order|tracking|ma giao dich|transaction|"
    r"so phieu|ma phieu|ma hang|sku|serial|so seri|ma san pham|ref)\b"
)


def _scan_cccd(text: str) -> list[Finding]:
    out: list[Finding] = []
    for pattern, spaced in ((_CCCD_COMPACT, False), (_CCCD_SPACED, True)):
        for m in pattern.finditer(text):
            digits = _digits(m.group())
            province = int(digits[:3])
            if not 1 <= province <= 96:
                continue
            known = digits[:3] in PROVINCE_CODES
            has_kw = _kw_before(text, m.start(), _CCCD_KW) or _kw_after(text, m.end(), _CCCD_KW)
            if spaced and not has_kw:
                continue
            if not has_kw and _kw_before(text, m.start(), _CCCD_NEG, width=32):
                continue
            if known:
                score, rule = (0.97 if has_kw else 0.75), "cccd"
            else:
                score, rule = (0.85 if has_kw else 0.55), "cccd_unlisted_province"
            out.append(Finding("VN_CCCD", "T1_REGEX", m.start(), m.end(), score, rule))
    return out


# ---------------------------------------------------------------------------
# VN_PHONE — di động VN: (+84|84|0) + đầu 3/5/7/8/9 + 8 số, cho phép ngăn cách
# ---------------------------------------------------------------------------
_SEP = r"(?:[ \t]?[.\-][ \t]?|[ \t])?"
_PHONE = re.compile(
    r"(?<![0-9A-Za-z+])(?:\(\+?84\)|\+84|84|0)" + _SEP + r"[35789]\d(?:" + _SEP + r"\d){7}" + _RB
)
_PHONE_KW = re.compile(
    r"\b(?:sdt|so dien thoai|dien thoai|dt|dtdd|phone|tel|mobile|hotline|zalo|lien he|goi|di dong)\b"
)


def _scan_phone(text: str) -> list[Finding]:
    out: list[Finding] = []
    for m in _PHONE.finditer(text):
        has_kw = _kw_before(text, m.start(), _PHONE_KW)
        out.append(Finding("VN_PHONE", "T1_REGEX", m.start(), m.end(), 0.95 if has_kw else 0.85, "phone"))
    return out


# ---------------------------------------------------------------------------
# VN_TAX_ID — 10 số hoặc 10+3 số (chi nhánh: 0123456789-001). BẮT BUỘC có từ khóa.
# ---------------------------------------------------------------------------
_TAX = re.compile(_LB + r"\d{10}(?:[ \-]?\d{3})?" + _RB)
_TAX_KW = re.compile(r"\b(?:mst|ma so thue|ma thue|tax id|tax code|taxpayer id)\b")


def _scan_tax(text: str) -> list[Finding]:
    return [
        Finding("VN_TAX_ID", "T1_REGEX", m.start(), m.end(), 0.97, "tax_id")
        for m in _TAX.finditer(text)
        if _kw_before(text, m.start(), _TAX_KW)
    ]


# ---------------------------------------------------------------------------
# BANK_CARD — 13..19 số (cho phép cách/gạch) và PHẢI qua kiểm tra Luhn
# ---------------------------------------------------------------------------
_CARD = re.compile(_LB + r"\d(?:[ \-]?\d){12,18}" + _RB)
_CARD_KW = re.compile(r"\b(?:so the|the tin dung|the ghi no|the atm|card|visa|master ?card|napas|jcb|amex)\b")


def luhn_valid(digits: str) -> bool:
    """Thuật toán Luhn (mod 10) — chữ số kiểm tra của số thẻ.

    Đi từ PHẢI sang TRÁI: giữ nguyên chữ số ở vị trí lẻ (1, 3, 5...), nhân đôi chữ số ở
    vị trí chẵn (2, 4, 6...); nếu kết quả > 9 thì trừ 9 (tương đương cộng 2 chữ số).
    Tổng chia hết cho 10 => hợp lệ. Số ngẫu nhiên chỉ có ~10% cơ hội qua Luhn nên đây
    là bộ lọc báo nhầm rất rẻ.
    """
    if not digits.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _scan_card(text: str) -> list[Finding]:
    out: list[Finding] = []
    for m in _CARD.finditer(text):
        digits = _digits(m.group())
        if len(set(digits)) == 1 or not luhn_valid(digits):
            continue
        has_kw = _kw_before(text, m.start(), _CARD_KW)
        out.append(Finding("BANK_CARD", "T1_REGEX", m.start(), m.end(), 0.92 if has_kw else 0.8, "luhn"))
    return out


# ---------------------------------------------------------------------------
# FINANCIAL_INFO — số tài khoản ngân hàng, chỉ khi có từ khóa ngay trước
# ---------------------------------------------------------------------------
_ACCOUNT = re.compile(_LB + r"\d(?:[ .\-]?\d){5,18}" + _RB)
_ACCOUNT_KW = re.compile(r"\b(?:so tai khoan|stk|tai khoan so|tk so|so tk|account (?:no|number)|acct)\b")


def _scan_account(text: str) -> list[Finding]:
    return [
        Finding("FINANCIAL_INFO", "T1_REGEX", m.start(), m.end(), 0.96, "bank_account")
        for m in _ACCOUNT.finditer(text)
        if _kw_before(text, m.start(), _ACCOUNT_KW, width=32)
    ]


# ---------------------------------------------------------------------------
# SECRET_KEY — ưu tiên TIỀN TỐ đặc trưng; entropy chỉ là tín hiệu phụ
# ---------------------------------------------------------------------------
_KEY_LB = r"(?<![A-Za-z0-9_\-])"
_SECRET_PREFIX_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("openai_project_key", re.compile(_KEY_LB + r"sk-proj-[A-Za-z0-9_\-]{8,}")),
    ("anthropic_key", re.compile(_KEY_LB + r"sk-ant-[A-Za-z0-9_\-]{16,}")),
    ("openai_key", re.compile(_KEY_LB + r"sk-(?:live-|test-)?[A-Za-z0-9]{20,}")),
    ("stripe_key", re.compile(_KEY_LB + r"[sr]k_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("github_pat", re.compile(_KEY_LB + r"github_pat_[A-Za-z0-9_]{22,}")),
    ("github_token", re.compile(_KEY_LB + r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("aws_access_key", re.compile(_KEY_LB + r"(?:AKIA|ASIA)[0-9A-Z]{16}(?![0-9A-Za-z])")),
    ("google_api_key", re.compile(_KEY_LB + r"AIza[0-9A-Za-z_\-]{30,}")),
    ("slack_token", re.compile(_KEY_LB + r"xox[bpaors]-[A-Za-z0-9\-]{10,}")),
    ("jwt", re.compile(_KEY_LB + r"eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{4,}\.[A-Za-z0-9_\-]{8,}")),
    (
        "private_key_block",
        # Có END thì lấy tới END; dán thiếu END thì che tới hết văn bản.
        re.compile(
            r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
            r"(?:[\s\S]*?-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----|[\s\S]*)"
        ),
    ),
    ("bearer_token", re.compile(r"(?i)(?<=bearer )[A-Za-z0-9_\-.=]{16,}")),
]

# Cặp "tên_biến_bí_mật = giá_trị". Chỉ che phần GIÁ TRỊ (nhóm `val`).
# Khoảng trắng quanh toán tử chỉ là dấu cách/tab, KHÔNG gồm xuống dòng: "PASSWORD=" để trống trong .env
# không được lấy dòng kế tiếp ("JWT_SECRET=...") làm giá trị.
_ASSIGN = re.compile(
    r"""(?ix)
    (?<![A-Za-z0-9])
    [A-Za-z0-9_.\-]{0,40}?
    (?:api[_\-]?key|apikey|secret(?:[_\-]?key)?|client[_\-]?secret|access[_\-]?token|auth[_\-]?token|
       refresh[_\-]?token|token|password|passwd|pwd|m[aậ]t[ _]?kh[aẩ]u)
    ["']?[ \t]*(?:=|:|=>|:=)[ \t]*
    (?P<q>["'`]?)(?P<val>[^\s"'`,;(){}\[\]<>&]{6,200})(?P=q)
    """
)
_PLACEHOLDER = re.compile(
    r"^(?:x{3,}|\*{3,}|\.{3,}|-{3,}|\$.*|%.*%|\{\{.*\}\}|your[_\-]?.*|.*_?here|change_?me|example.*|sample.*|"
    r"placeholder|dummy|test(?:ing)?|none|null|nil|undefined|true|false|redacted|hidden|"
    r"password|secret|token|api_?key|string|str|required|optional)$",
    re.IGNORECASE,
)
_CODE_REFERENCE = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")  # os.environ, settings.API_KEY


def _real_secret_value(value: str, quoted: bool) -> bool:
    if _PLACEHOLDER.match(value):
        return False
    if not quoted:
        # Giá trị không có nháy mà là tên biến / chuỗi thuộc tính => tham chiếu, không phải bí mật.
        if _CODE_REFERENCE.match(value):
            return False
        if re.fullmatch(r"[A-Za-z_]+", value):
            return False
    return True


def shannon_entropy(s: str) -> float:
    """Entropy Shannon (bit/ký tự): H = -Σ p(c)·log2 p(c).

    Lưu ý quan trọng: H của chuỗi n ký tự tối đa là log2(n) (khi mọi ký tự khác nhau),
    và tối đa log2(16)=4.0 với chuỗi hex, ~6.0 với base64. Vì vậy:
      - Chuỗi 16 ký tự có H ≤ 4.0 ⇒ ngưỡng cứng 4.5 KHÔNG BAO GIỜ khớp chuỗi ngắn.
      - Chuỗi 24 ký tự có H ≤ log2(24)≈4.58 ⇒ ngưỡng 4.5 đòi hỏi gần như không lặp ký tự,
        bỏ sót phần lớn khóa thật (base64 ngẫu nhiên 24 ký tự thường H≈4.2-4.4).
    Nên chỉ xét chuỗi ≥ 24 ký tự với ngưỡng mặc định 4.0 (cấu hình được), và coi entropy
    là tín hiệu PHỤ — tín hiệu chính là tiền tố/từ khóa ở trên.
    """
    if not s:
        return 0.0
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in Counter(s).values())


@lru_cache(maxsize=8)
def _entropy_candidate_re(min_length: int) -> re.Pattern[str]:
    # Chuỗi liền nhau gồm ký tự base64/url-safe (không gồm "/" để tránh bắt nhầm đường dẫn).
    return re.compile(r"(?<![A-Za-z0-9+=_\-])[A-Za-z0-9+=_\-]{%d,}(?![A-Za-z0-9+=_\-])" % min_length)



_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX = re.compile(r"^[0-9a-fA-F]+$")
_SECRET_CONTEXT_KW = re.compile(r"\b(?:key|secret|token|password|passwd|pwd|mat khau|api|credential|auth)\b")


def _inside_url(text: str, pos: int) -> bool:
    """Vị trí `pos` có nằm trong một "từ" (không khoảng trắng) bắt đầu bằng URL không."""
    word_start = max(text.rfind(c, 0, pos) for c in " \t\n\"'<(") + 1
    word = text[word_start:pos]
    return "://" in word or word.lower().startswith("www.")


# Mật khẩu viết trong văn xuôi: "mật khẩu là Abc@2024", "password is hunter22". Chỉ nhận khi có từ khóa.
# Dạng "=" / ":" kiểu code ("password = settings.X") để luật gán giá trị (_ASSIGN) xử lý; ở đây chỉ nhận
# "là"/"is", và ":" khi từ khóa là tiếng Việt ("mật khẩu của tài khoản admin: ...").
_PASSWORD_PHRASE = re.compile(
    r"(?i)(?<![A-Za-z])(?:(?P<vi>m[aậ]t\s?kh[aẩ]u|mk)|password|passwd|pwd|pass)"
    r"(?:\s+[^\s:=]{1,20}){0,4}?\s*(?P<sep>l[aà]|is|:)\s*[\"'“‘]?(?P<val>[^\s\"'”’,;]{4,64})"
)
# Từ thường gặp sau "mật khẩu là ..." trong câu hỏi — không phải mật khẩu.
_PROSE_WORDS = frozenset("gì gi sao nào nao đâu what which how bao nhiêu nhiêu được duoc the gì?".split())
# PIN/CVV: chỉ khi viết hoa "PIN"/"CVV"/"CVC" hoặc "mã pin" (chữ "pin" thường = pin điện thoại),
# giá trị 3-8 chữ số, không dính đơn vị ("PIN 4000 mAh").
_PIN_CVV = re.compile(
    r"(?<![A-Za-z])(?:[Mm][aã]\s+(?:PIN|[Pp]in)|[Ss][oố]\s+PIN|PIN(?:\s+code)?|CVV2?|CVC2?|[Cc]vv|[Cc]vc)"
    r"\s*(?:l[aà]|is|:|=)?\s*(?P<val>\d{3,8})(?![\d\w])(?!\s*(?:mAh|mah|W|V|Wh|%))"
)


def _scan_secrets(text: str, entropy_threshold: float, entropy_min_length: int) -> list[Finding]:
    out: list[Finding] = []
    for name, pattern in _SECRET_PREFIX_RULES:
        for m in pattern.finditer(text):
            out.append(Finding("SECRET_KEY", "T1_REGEX", m.start(), m.end(), 0.99, name))
    for m in _ASSIGN.finditer(text):
        if _real_secret_value(m.group("val"), quoted=bool(m.group("q"))):
            out.append(Finding("SECRET_KEY", "T1_REGEX", m.start("val"), m.end("val"), 0.9, "secret_assignment"))
    taken_assign = [(f.start, f.end) for f in out]
    for rule, pattern in (("password_phrase", _PASSWORD_PHRASE), ("pin_cvv", _PIN_CVV)):
        for m in pattern.finditer(text):
            s, e = m.start("val"), m.end("val")
            if any(s < te and ts < e for ts, te in taken_assign):
                continue
            val = m.group("val")
            if rule == "password_phrase":
                if m.group("sep") == ":" and not m.group("vi"):
                    continue
                if _PLACEHOLDER.match(val) or val.lower().rstrip("?.!") in _PROSE_WORDS or _CODE_REFERENCE.match(val):
                    continue
            out.append(Finding("SECRET_KEY", "T1_REGEX", s, e, 0.9, rule))

    taken = [(f.start, f.end) for f in out]
    for m in _entropy_candidate_re(entropy_min_length).finditer(text):
        s, e = m.start(), m.end()
        if any(s < te and ts < e for ts, te in taken):
            continue
        token = m.group()
        if _inside_url(text, s):
            # ID trong URL (Google Drive, YouTube...) có entropy cao nhưng không phải bí mật.
            # Tham số nhạy cảm kiểu "?api_key=..." đã được luật gán giá trị ở trên bắt.
            continue
        has_kw = _kw_before(text, s, _SECRET_CONTEXT_KW, width=32, adjacent=False)
        # UUID và hash (commit SHA, md5, sha256) là hex => H ≤ 4.0; vẫn loại hẳn nếu không có từ khóa.
        if (_UUID.match(token) or _HEX.match(token)) and not has_kw:
            continue
        has_digit = any(c.isdigit() for c in token)
        has_upper = any(c.isupper() for c in token)
        has_lower = any(c.islower() for c in token)
        # Đòi hỏi trộn chữ+số (khóa ngẫu nhiên gần như luôn có), loại tên biến dài kiểu snake_case.
        if not (has_digit and (has_upper or has_lower)):
            continue
        if not (has_upper and has_lower) and len(token) < 32 and not has_kw:
            continue
        threshold = entropy_threshold - (0.5 if has_kw else 0.0)
        h = shannon_entropy(token)
        if h > threshold:
            out.append(Finding("SECRET_KEY", "T1_ENTROPY", s, e, min(0.85, 0.6 + (h - threshold) / 4), "high_entropy"))
    return out


# ---------------------------------------------------------------------------
# EMAIL và DATE_OF_BIRTH
# ---------------------------------------------------------------------------
_EMAIL = re.compile(r"(?<![\w.+\-@])[A-Za-z0-9](?:[A-Za-z0-9._%+\-]{0,62}[A-Za-z0-9])?@[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,24}(?![\w\-])")


def _scan_email(text: str) -> list[Finding]:
    return [Finding("EMAIL", "T1_REGEX", m.start(), m.end(), 0.97, "email") for m in _EMAIL.finditer(text)]


# Ngày: 12/03/1990, 12-3-1990, 12.03.1990, 1990-03-12, "12 tháng 3 năm 1990", "ngày 12 tháng 03, 1990".
_DATE = re.compile(
    r"(?<!\d)(?:"
    r"(?:0?[1-9]|[12]\d|3[01])[/\-.](?:0?[1-9]|1[0-2])[/\-.](?:19|20)\d{2}"
    r"|(?:19|20)\d{2}-(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01])"
    r"|(?:ng[aà]y\s+)?(?:0?[1-9]|[12]\d|3[01])\s+th[aá]ng\s+(?:0?[1-9]|1[0-2])(?:\s+n[aă]m|,)\s+(?:19|20)\d{2}"
    r")(?!\d)",
    re.IGNORECASE,
)
# Chỉ nhận ngày khi có ngữ cảnh "ngày sinh" (ngày ký hợp đồng, ngày giao hàng... KHÔNG phải PII).
_DOB_KW = re.compile(
    r"\b(?:ngay sinh|sinh ngay|sinh nam|sinh|ngay thang nam sinh|ns|dob|d\.o\.b|date of birth|birth ?date|born on|born)\b"
)


def _scan_dob(text: str) -> list[Finding]:
    return [
        Finding("DATE_OF_BIRTH", "T1_REGEX", m.start(), m.end(), 0.95, "dob")
        for m in _DATE.finditer(text)
        if _kw_before(text, m.start(), _DOB_KW, width=32)
    ]


# ---------------------------------------------------------------------------
# SOURCE_CODE — chấm điểm theo số tín hiệu, chỉ kết luận khi vượt ngưỡng
# ---------------------------------------------------------------------------
_CODE_LINE_RULES: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"^\s*(?:async\s+)?def\s+\w+\s*\(.*\)\s*(?:->\s*[^:]+)?:\s*$"), 2),
    (re.compile(r"^\s*class\s+\w+\s*(?:\(.*\))?\s*(?:extends\s+\w+\s*)?[:{]\s*$"), 2),
    (re.compile(r"^\s*(?:from\s+[\w.]+\s+import\s+[\w*]|import\s+[\w.]+(?:\s+as\s+\w+)?\s*;?\s*$|import\s+.+\s+from\s+['\"])"), 2),
    (re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s*\*?\s*\w*\s*\("), 2),
    (re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+[\w{}\[\], ]+\s*="), 2),
    (re.compile(r"^\s*#include\s*[<\"]"), 2),
    (re.compile(r"^\s*(?:public|private|protected)\s+(?:static\s+)?(?:final\s+)?[\w<>\[\]]+\s+\w+\s*\("), 2),
    (re.compile(r"^\s*(?:return\b|if\s*\(|for\s*\(|while\s*\(|elif\s.*:$|else\s*[:{]|try\s*[:{]|except\b.*:$|catch\s*\(|switch\s*\()"), 1),
    (re.compile(r"^\s*(?:for|if|while|with)\s+.+:\s*$"), 1),
    (re.compile(r"^\s*(?:func|fn|package|using|namespace)\s+[\w.]+"), 1),
    (re.compile(r"^\s*(?:@\w+|//|/\*|\*/|#!/)"), 1),
    (re.compile(r"^\s*(?:print|console\.log|System\.out\.println|printf)\s*\("), 1),
]
_CODE_FENCE = re.compile(r"```[\w+\-]*\n[\s\S]*?(?:```|$)")
_SQL = re.compile(
    r"\bSELECT\s+[\w*,.\s()]+?\s+FROM\s+\w+[^\n]*"
    r"|\b(?:INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|CREATE\s+TABLE|ALTER\s+TABLE|DROP\s+TABLE)\b[^\n]*"
    r"|\bselect\s+[\w*,. ]+\s+from\s+\w+[^\n]*?(?:\bwhere\b|;|\bjoin\b)[^\n]*"
)
_CODE_OPERATOR = re.compile(r"===|!==|==|!=|=>|->|::|&&|\|\||\+=|-=|\+\+")
_CALL = re.compile(r"\b[A-Za-z_][\w.]*\([^()\n]*\)")


@dataclass(frozen=True, slots=True)
class CodeScore:
    score: int
    start: int
    end: int


def score_source_code(text: str) -> CodeScore:
    """Chấm điểm "độ giống mã nguồn". Văn xuôi tiếng Việt thường được 0-1 điểm."""
    score = 0
    spans: list[tuple[int, int]] = []

    for m in _CODE_FENCE.finditer(text):
        score += 3
        spans.append((m.start(), m.end()))
    for m in _SQL.finditer(text):
        score += 3
        spans.append((m.start(), m.end()))

    line_score = indented = semicolons = braces = 0
    offset = 0
    lines = text.split("\n")
    for line in lines:
        line_start, line_end = offset, offset + len(line)
        offset = line_end + 1
        stripped = line.strip()
        if not stripped:
            continue
        hit = False
        for rule, weight in _CODE_LINE_RULES:
            if rule.search(line):
                line_score += weight
                hit = True
                break
        if stripped.endswith(";"):
            semicolons += 1
            hit = True
        if stripped in ("}", "};", "})", "});") or stripped.endswith("{"):
            braces += 1
            hit = True
        if len(lines) > 1 and re.match(r"^(?: {4}|\t)", line):
            indented += 1
        if hit:
            spans.append((line_start + len(line) - len(line.lstrip()), line_end))

    score += min(line_score, 6)
    score += 2 if semicolons >= 4 else 1 if semicolons >= 2 else 0
    score += 2 if braces >= 4 else 1 if braces >= 2 else 0
    score += 1 if indented >= 2 else 0
    score += 1 if len(_CODE_OPERATOR.findall(text)) >= 2 else 0
    score += 1 if len(_CALL.findall(text)) >= 3 else 0

    if not spans:
        return CodeScore(score, 0, 0)
    return CodeScore(score, min(s for s, _ in spans), max(e for _, e in spans))


def _scan_code(text: str, threshold: int) -> list[Finding]:
    result = score_source_code(text)
    if result.score < threshold or result.end <= result.start:
        return []
    return [Finding("SOURCE_CODE", "T1_REGEX", result.start, result.end, min(1.0, result.score / 8), "code_score")]


# ---------------------------------------------------------------------------
# API của tầng
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Tier1Config:
    entropy_threshold: float = 4.0
    entropy_min_length: int = 24
    code_score_threshold: int = 3


def scan(text: str, config: Tier1Config | None = None) -> list[Finding]:
    """Chạy toàn bộ luật Tầng 1. Kết quả CÓ THỂ chồng lấn; merger sẽ khử."""
    cfg = config or Tier1Config()
    findings: list[Finding] = []
    findings += _scan_secrets(text, cfg.entropy_threshold, cfg.entropy_min_length)
    findings += _scan_cccd(text)
    findings += _scan_phone(text)
    findings += _scan_tax(text)
    findings += _scan_card(text)
    findings += _scan_account(text)
    findings += _scan_email(text)
    findings += _scan_dob(text)
    findings += _scan_code(text, cfg.code_score_threshold)
    return findings
