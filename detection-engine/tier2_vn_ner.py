"""Tầng 2 — nhận dạng thực thể tiếng Việt (NER).

Hai chế độ, cùng giao diện `Tier2Detector.detect(text) -> list[Finding]`:
  - `lite`  : heuristic nhẹ (họ người Việt, tiền tố xưng hô, cấu trúc địa chỉ, tiền tố tổ chức,
              từ khóa y tế). Không cần tải mô hình, chạy được trên máy yếu.
  - `model` : transformers token-classification với
              OpenMed/OpenMed-PII-Vietnamese-SuperClinical-Base-184M-v1 (DeBERTa-v3-base).
              Văn bản dài được cắt bằng `sliding_window_chunk` để không vượt 512 token.

`Tier2Manager` chọn chế độ theo TIER2_ENABLED / TIER2_MODE, tải mô hình nền lúc khởi động,
tự rơi về `lite` nếu tải lỗi, và chạy suy luận trong thread pool có giới hạn + timeout.

LƯU Ý: mô hình KHÔNG có nhãn y tế (xem NER_LABELS.md) nên MEDICAL_INFO luôn đến từ
heuristic lite; ở chế độ model, phần y tế của lite vẫn được chạy kèm.
"""
from __future__ import annotations

import asyncio
import logging
import re
import threading
import unicodedata
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Protocol

from findings import Finding
from textnorm import fold_with_map, span_to_original

logger = logging.getLogger("detection_engine.tier2")

# =============================================================================
# Bảng ánh xạ nhãn mô hình -> type dự án (sửa ở đây)
# =============================================================================
# Nhãn sau aggregation_strategy="simple" (đã bỏ tiền tố B-/I-). Danh sách đầy đủ: NER_LABELS.md.
LABEL_TO_TYPE: dict[str, str] = {
    "FIRSTNAME": "VN_PERSON",
    "MIDDLENAME": "VN_PERSON",
    "LASTNAME": "VN_PERSON",
    "STREET": "VN_ADDRESS",
    "BUILDINGNUMBER": "VN_ADDRESS",
    "SECONDARYADDRESS": "VN_ADDRESS",
    "ZIPCODE": "VN_ADDRESS",
    "CITY": "VN_ADDRESS",  # chỉ giữ khi nằm trong cụm địa chỉ (xem ADDRESS_ANCHOR_LABELS)
    "COUNTY": "VN_ADDRESS",
    "STATE": "VN_ADDRESS",
    "ORGANIZATION": "ORG_NAME",
    "PHONE": "VN_PHONE",
    "CREDITCARD": "BANK_CARD",
    "BANKACCOUNT": "FINANCIAL_INFO",
    "IBAN": "FINANCIAL_INFO",
    "EMAIL": "EMAIL",
    # Các nhãn dưới đây CHỈ được giữ khi có từ khóa ngay trước (KEYWORD_REQUIRED) — quyết định nhóm.
    "DATEOFBIRTH": "DATE_OF_BIRTH",
    "PASSWORD": "SECRET_KEY",
    "PIN": "SECRET_KEY",
    "CVV": "SECRET_KEY",
}
# type -> từ khóa (trên văn bản đã bỏ dấu) phải xuất hiện trong 32 ký tự trước thực thể.
KEYWORD_REQUIRED: dict[str, re.Pattern[str]] = {
    "SECRET_KEY": re.compile(r"(?<![a-z])(?:mat ?khau|password|passwd|pwd|pass|mk|pin|cvv2?|cvc2?)(?![a-z])"),
    "DATE_OF_BIRTH": re.compile(r"(?<![a-z])(?:ngay sinh|sinh ngay|sinh|ns|dob|date of birth|birth ?date|born)(?![a-z])"),
}
# Cụm địa chỉ chỉ được giữ nếu có ít nhất 1 nhãn "neo" này, hoặc >= 2 phần khác nhau.
# Lý do: "Hà Nội" đứng một mình (CITY) chỉ là nơi chốn, che đi làm hỏng câu hỏi bình thường.
ADDRESS_ANCHOR_LABELS = frozenset({"STREET", "BUILDINGNUMBER", "SECONDARYADDRESS", "ZIPCODE"})

# Nhãn CHƯA ánh xạ — cần nhóm quyết định (không đoán bừa).
UNMAPPED_LABELS: dict[str, str] = {
    "SSN": "Quyết định nhóm: KHÔNG ánh xạ (không chắc mô hình học trên số VN; Tầng 1 đã bắt CCCD).",
    "AMOUNT": "Quyết định nhóm: KHÔNG ánh xạ (số tiền không định danh cá nhân).",
    "ACCOUNTNAME": "Tên loại tài khoản (vd 'Tài khoản tiết kiệm'), không phải PII.",
    "USERNAME": "Hợp đồng chưa có type.",
    "IPADDRESS": "Hợp đồng chưa có type.",
    "MACADDRESS": "Hợp đồng chưa có type.",
    "IMEI": "Hợp đồng chưa có type.",
    "URL": "Không phải PII theo định nghĩa của dự án.",
    "BIC": "Mã ngân hàng, không phải dữ liệu cá nhân.",
    "BITCOINADDRESS": "Hợp đồng chưa có type.",
    "ETHEREUMADDRESS": "Hợp đồng chưa có type.",
    "LITECOINADDRESS": "Hợp đồng chưa có type.",
    "VIN": "Số khung xe — chưa có type.",
    "VRM": "Biển số xe — chưa có type.",
    "MASKEDNUMBER": "Số đã che sẵn.",
    "GPSCOORDINATES": "Vị trí — VN_ADDRESS? cần quyết định.",
    "JOBTITLE": "Không định danh trực tiếp.",
    "JOBDEPARTMENT": "Không định danh trực tiếp.",
    "OCCUPATION": "Không định danh trực tiếp.",
    "PREFIX": "Ông/Bà/Mr — bản thân không phải PII (tên đi kèm đã có FIRSTNAME/LASTNAME).",
    "AGE": "Không định danh trực tiếp.",
    "GENDER": "Không định danh trực tiếp.",
    "SEX": "Không định danh trực tiếp.",
    "EYECOLOR": "Không định danh trực tiếp.",
    "HEIGHT": "Không định danh trực tiếp.",
    "DATE": "Không định danh trực tiếp.",
    "TIME": "Không định danh trực tiếp.",
    "CURRENCY": "Không phải PII.",
    "CURRENCYCODE": "Không phải PII.",
    "CURRENCYNAME": "Không phải PII.",
    "CURRENCYSYMBOL": "Không phải PII.",
    "CREDITCARDISSUER": "Tên hãng thẻ (Visa...), không phải PII.",
    "ORDINALDIRECTION": "Hướng (Bắc/Nam), không phải PII.",
    "USERAGENT": "Không phải PII.",
}

PERSON_LABELS = frozenset({"FIRSTNAME", "MIDDLENAME", "LASTNAME"})


class Tier2LoadError(RuntimeError):
    """Lỗi tải mô hình — thông điệp đã kèm cách khắc phục."""


class Tier2Detector(Protocol):
    mode: str

    def detect(self, text: str) -> list[Finding]: ...


# =============================================================================
# Chế độ LITE
# =============================================================================
# Từ = chữ cái (+ dấu tổ hợp U+0300–U+036F nếu văn bản ở dạng NFD); số kiểu "12/3A"; ký tự đơn khác.
_TOKEN_RE = re.compile(r"[^\W\d_](?:[^\W_]|[̀-ͯ])*|\d+(?:[/\-]\d+)*[A-Za-z]?|\S")


@dataclass(frozen=True, slots=True)
class _Tok:
    text: str
    start: int
    end: int
    nfc: str
    low: str

    @property
    def is_word(self) -> bool:
        return self.nfc.isalpha()

    @property
    def is_num(self) -> bool:
        return self.nfc[:1].isdigit()

    @property
    def is_title(self) -> bool:
        return self.is_word and self.nfc[0].isupper() and (len(self.nfc) == 1 or self.nfc[1:].islower())

    @property
    def is_upper(self) -> bool:
        return self.is_word and len(self.nfc) >= 2 and self.nfc.isupper()


def _tokenize(text: str) -> list[_Tok]:
    out = []
    for m in _TOKEN_RE.finditer(text):
        nfc = unicodedata.normalize("NFC", m.group())
        out.append(_Tok(m.group(), m.start(), m.end(), nfc, nfc.lower()))
    return out


def _nfc_set(words: str) -> frozenset[str]:
    return frozenset(unicodedata.normalize("NFC", w) for w in words.split())


# Họ phổ biến (bỏ "Văn", "Ông", "La" vì quá dễ trùng từ thường).
SURNAMES = _nfc_set(
    "Nguyễn Trần Lê Phạm Hoàng Huỳnh Phan Vũ Võ Đặng Bùi Đỗ Hồ Ngô Dương Lý Đinh Đoàn Trương Lâm Mai "
    "Trịnh Đào Cao Lưu Tạ Hà Tô Châu Quách Thái Kiều Lương Vương Phùng Tăng Từ Chu Triệu Lại Hứa Tôn "
    "Thân Khúc Mạc Âu Diệp Giang Kim Lục Nghiêm Phó Quan Thạch Tiêu Viên Doãn Bạch Khổng Lã Mạch Nông "
    "Ninh Quang Thi Trang Ung Vi Yên Đàm Đồng Hầu Hồng Lò Lư Mẫn Mông Ngụy Phí Sầm Tống"
)
# Địa danh có dạng "Họ + chữ hoa" -> không phải tên người.
PLACE_NAMES = frozenset(
    unicodedata.normalize("NFC", p)
    for p in (
        "Hà Nội", "Hà Giang", "Hà Tĩnh", "Hà Nam", "Hà Đông", "Hà Tiên", "Hà Long", "Lâm Đồng", "Cao Bằng", "Lý Sơn",
        "Mai Châu", "Hồ Chí Minh", "Phan Thiết", "Phan Rang", "Châu Đốc", "Thái Bình", "Thái Nguyên", "Hoàng Mai",
        "Bạch Mai", "Kim Liên", "Giang Võ", "Tân Bình", "Hồ Tây", "Tô Lịch", "Trường Sa", "Hoàng Sa", "Kim Bôi",
        "Đồng Nai", "Đồng Tháp", "Đồng Hới", "Đồng Xoài", "Kiên Giang", "Tiền Giang", "Hậu Giang", "Bắc Giang",
        "Quan Hoa", "Ninh Bình", "Ninh Thuận", "Quang Trung", "Vĩnh Long", "Lạng Sơn", "Hòa Bình",
    )
)
_HONORIFIC_PHRASES: tuple[tuple[str, ...], ...] = tuple(
    tuple(unicodedata.normalize("NFC", p).split())
    for p in (
        "khách hàng", "bệnh nhân", "nhân viên", "đồng chí", "giám đốc", "phó giám đốc", "trưởng phòng", "kế toán",
        "chủ tịch", "bác sĩ", "luật sư", "học sinh", "sinh viên", "người bệnh", "ông", "bà", "anh", "chị", "em", "cô",
        "chú", "bác", "cậu", "dì", "thím", "mợ", "cháu", "cụ", "thầy", "sếp", "bạn", "gđ", "pgđ", "bs", "ts", "ths",
        "pgs", "gs", "ls", "mr", "mrs", "ms", "miss", "dr",
    )
)
# Sau "Anh"/"Bà" viết hoa có thể là địa danh: "Anh Quốc", "Bà Rịa", "Bà Chiểu", "Ông Lãnh".
_NOT_NAME_AFTER_HONORIFIC = _nfc_set("Quốc Rịa Chiểu Điểm Đen Lãnh Hạt Mụ")
# Từ đứng trước làm cụm "Họ + Tên" trở thành địa chỉ / tổ chức, không phải người.
_PLACE_CONTEXT = _nfc_set("đường phố quận huyện phường xã tỉnh tp thành trường viện chợ cầu ngõ hẻm số công ty ngân hàng đại học")


_PHRASE_INDEX: dict[int, dict[str, list[tuple[str, ...]]]] = {}


def _by_first_word(phrases: Sequence[tuple[str, ...]]) -> dict[str, list[tuple[str, ...]]]:
    """Đánh chỉ mục cụm từ theo từ đầu tiên (tra O(1) thay vì duyệt cả danh sách ở mỗi token)."""
    key = id(phrases)
    if key not in _PHRASE_INDEX:
        index: dict[str, list[tuple[str, ...]]] = {}
        for p in phrases:
            index.setdefault(p[0], []).append(p)
        _PHRASE_INDEX[key] = index
    return _PHRASE_INDEX[key]


def _match_phrase(toks: Sequence[_Tok], i: int, phrases: Sequence[tuple[str, ...]]) -> int:
    best = 0
    for p in _by_first_word(phrases).get(toks[i].low, ()):
        if len(p) > best and i + len(p) <= len(toks) and all(toks[i + k].low == p[k] for k in range(len(p))):
            if all(toks[i + k].end == toks[i + k + 1].start - 1 for k in range(len(p) - 1)):
                best = len(p)
    return best


def _take_names(text: str, toks: Sequence[_Tok], j: int, max_n: int, upper: bool | None = None) -> int:
    """Đếm số token tên liên tiếp từ j: viết hoa đầu (hoặc toàn hoa), <= 7 chữ, cách nhau đúng 1 dấu cách."""
    n = 0
    while j + n < len(toks) and n < max_n:
        t = toks[j + n]
        if n > 0 and text[toks[j + n - 1].end : t.start] != " ":
            break
        ok = (t.is_upper if upper else t.is_title) if upper is not None else (t.is_title or t.is_upper)
        if not ok or len(t.nfc) > 7:
            break
        n += 1
    return n


def _headline_lines(text: str) -> list[tuple[int, int]]:
    """Dòng kiểu tiêu đề (>= 5 từ, >= 70% từ Viết Hoa Đầu) — tắt luật tên người ở đó.

    Dòng TOÀN CHỮ HOA (biểu mẫu "HỌ TÊN: NGUYỄN VĂN A") không tính là tiêu đề.
    """
    spans = []
    pos = 0
    for line in text.split("\n"):
        words = [w for w in line.split() if w[:1].isalpha()]
        titled = sum(w[0].isupper() and not w.isupper() for w in words)
        if len(words) >= 5 and titled / len(words) >= 0.7:
            spans.append((pos, pos + len(line)))
        pos += len(line) + 1
    return spans


def _lite_persons(text: str, toks: Sequence[_Tok]) -> list[Finding]:
    out: list[Finding] = []
    headlines = _headline_lines(text)
    i = 0
    while i < len(toks):
        t = toks[i]
        in_headline = any(s <= t.start < e for s, e in headlines)
        h = _match_phrase(toks, i, _HONORIFIC_PHRASES)
        if h and not (in_headline and t.is_title):
            j = i + h
            n = _take_names(text, toks, j, 4)
            if n and text[toks[j - 1].end : toks[j].start] == " " and toks[j].nfc not in _NOT_NAME_AFTER_HONORIFIC:
                name = " ".join(x.nfc for x in toks[j : j + n])
                if name not in PLACE_NAMES:
                    score = 0.8 if toks[j].nfc.title() in SURNAMES else 0.65
                    out.append(Finding("VN_PERSON", "T2_NER", toks[j].start, toks[j + n - 1].end, score, "lite_honorific"))
                    i = j + n
                    continue
        if (t.is_title or t.is_upper) and t.nfc.title() in SURNAMES:
            n = _take_names(text, toks, i + 1, 3, upper=t.is_upper)
            prev = toks[i - 1].low if i > 0 else ""
            if n and prev not in _PLACE_CONTEXT and not in_headline:
                name = " ".join(x.nfc.title() for x in toks[i : i + 1 + n])
                if name not in PLACE_NAMES:
                    out.append(Finding("VN_PERSON", "T2_NER", t.start, toks[i + n].end, 0.7, "lite_surname"))
                    i += 1 + n
                    continue
        i += 1
    return out


# Thành phần địa chỉ. needs_dot: viết tắt 1-2 chữ chỉ nhận khi có dấu chấm hoặc theo sau là số ("Q.1", "P. Bến Nghé").
_ADDR_CUES: tuple[tuple[tuple[str, ...], bool, bool], ...] = tuple(
    (tuple(unicodedata.normalize("NFC", p).split()), needs_dot, is_street)
    for p, needs_dot, is_street in (
        ("số nhà", False, False), ("đường", False, True), ("phố", False, True), ("ngõ", False, True),
        ("ngách", False, True), ("hẻm", False, True), ("kiệt", False, True), ("phường", False, False),
        ("xã", False, False), ("thị trấn", False, False), ("quận", False, False), ("huyện", False, False),
        ("thị xã", False, False), ("tỉnh", False, False), ("thành phố", False, False), ("ấp", False, False),
        ("thôn", False, False), ("xóm", False, False), ("khu phố", False, False), ("tổ dân phố", False, False),
        ("khu đô thị", False, False), ("chung cư", False, False), ("tòa nhà", False, False), ("toà nhà", False, False),
        ("lô", False, False), ("tp", False, False), ("đ", True, True), ("p", True, False), ("q", True, False),
        ("h", True, False), ("tx", True, False), ("kp", True, False), ("kđt", False, False),
    )
)


_ADDR_CUE_INDEX: dict[str, list[tuple[tuple[str, ...], bool, bool]]] = {}
for _cue in sorted(_ADDR_CUES, key=lambda c: -len(c[0])):  # cụm dài thử trước
    _ADDR_CUE_INDEX.setdefault(_cue[0][0], []).append(_cue)


def _addr_cue(toks: Sequence[_Tok], k: int) -> tuple[int, bool]:
    """Trả (số token của cue kể cả dấu '.', is_street)."""
    if k >= len(toks):
        return 0, False
    for phrase, needs_dot, is_street in _ADDR_CUE_INDEX.get(toks[k].low, ()):
        n = len(phrase)
        if k + n <= len(toks) and all(toks[k + x].low == phrase[x] for x in range(n)):
            has_dot = k + n < len(toks) and toks[k + n].text == "." and toks[k + n].start == toks[k + n - 1].end
            if needs_dot and not has_dot and not (k + n < len(toks) and toks[k + n].is_num):
                continue
            return n + (1 if has_dot else 0), is_street
    return 0, False


def _addr_value(text: str, toks: Sequence[_Tok], k: int) -> int:
    if k >= len(toks):
        return 0
    if toks[k].is_num:
        return 1
    return _take_names(text, toks, k, 5)


def _lite_addresses(text: str, toks: Sequence[_Tok]) -> list[Finding]:
    out: list[Finding] = []
    i = 0
    while i < len(toks):
        k, house, comps, last, bare_street = i, False, 0, -1, False
        if toks[k].low in ("số", "sn") and k + 1 < len(toks) and toks[k + 1].is_num:
            house, k = True, k + 2
        elif toks[k].is_num and k + 1 < len(toks) and (_addr_cue(toks, k + 1)[0] or toks[k + 1].is_title):
            house, k = True, k + 1
        while k < len(toks):
            c, _ = _addr_cue(toks, k)
            if c:
                v = _addr_value(text, toks, k + c)
            elif house and comps == 0:
                # "45B Nguyễn Trãi, Q.5" — tên đường không có chữ "đường"; bắt buộc có thêm thành phần
                # phía sau (tránh "2 Con mèo").
                v = _take_names(text, toks, k, 5)
                bare_street = True
            else:
                break
            if not v:
                break
            comps += 1
            last = k + c + v - 1
            k = last + 1
            # dấu phân cách giữa các thành phần
            if k < len(toks) and toks[k].text in (",", "-", "–"):
                if k + 1 < len(toks) and _addr_cue(toks, k + 1)[0]:
                    k += 1
                    continue
                break
        if comps >= 2 or (house and comps >= 1 and not bare_street):
            out.append(Finding("VN_ADDRESS", "T2_NER", toks[i].start, toks[last].end, 0.75, "lite_address"))
            i = last + 1
        else:
            i += 1
    return out


_ORG_PREFIXES: tuple[tuple[str, ...], ...] = tuple(
    tuple(unicodedata.normalize("NFC", p).split())
    for p in (
        "tổng công ty", "công ty", "cty", "tập đoàn", "ngân hàng", "bệnh viện", "bv", "trường đại học", "trường",
        "đại học", "đh", "học viện", "viện", "phòng khám", "sở", "ủy ban", "uỷ ban", "ubnd", "chi nhánh", "văn phòng",
        "hợp tác xã", "htx", "quỹ", "cục", "tổ chức", "trung tâm",
    )
)
_ORG_LEGAL = _nfc_set("tnhh cổ phần cp mtv một hai thành viên trách nhiệm hữu hạn jsc ltd co. &")


def _lite_orgs(text: str, toks: Sequence[_Tok]) -> list[Finding]:
    out: list[Finding] = []
    i = 0
    while i < len(toks):
        p = _match_phrase(toks, i, _ORG_PREFIXES)
        if not p or not (toks[i].is_title or toks[i].low == toks[i].nfc or toks[i].is_upper):
            i += 1
            continue
        k, names, last = i + p, 0, -1
        while k < len(toks) and k - (i + p) < 8:
            t = toks[k]
            if text[toks[k - 1].end : t.start] not in (" ", ""):
                break
            if t.low in _ORG_LEGAL:
                last = k
            elif t.is_title or t.is_upper or (t.is_num and names):
                names += 1
                last = k
            else:
                break
            k += 1
        if names:
            out.append(Finding("ORG_NAME", "T2_NER", toks[i].start, toks[last].end, 0.75, "lite_org"))
            i = last + 1
        else:
            i += p
    return out


# Y tế — so khớp trên văn bản đã bỏ dấu, map lại offset gốc.
_MED_TRIGGER = re.compile(
    r"(?<![a-z])(?:chan doan(?: xac dinh| so bo)?|benh an|tien su(?: benh)?|ke don|don thuoc|chi dinh|"
    r"ket qua xet nghiem|xet nghiem|dieu tri|benh ly|benh nen|mac benh|mac|phau thuat|nhap vien(?: vi| do)?|"
    r"duong tinh(?: voi)?|nhiem|diagnosis|diagnosed with|prescribed)(?![a-z])( ?:)? ?"
)
_MED_LEXICON = re.compile(
    r"(?<![a-z])(?:hiv|aids|ung thu(?: [a-z]+)?|tieu duong(?: type ?\d| tuyp ?\d)?|dai thao duong(?: type ?\d| tuyp ?\d)?|"
    r"viem gan(?: [a-e])?|tram cam|lao phoi|sot xuat huyet|tang huyet ap|cao huyet ap|suy than|roi loan lo au|dong kinh|"
    r"tam than phan liet|hen suyen|alzheimer|parkinson|benh tim|nhoi mau co tim|dot quy|giang mai|lau|covid(?:-19)?)(?![a-z])"
)
_MED_DOSAGE = re.compile(r"(?<![a-z])[a-z][a-z\-]{3,} \d+(?:[.,]\d+)? ?(?:mg|mcg|ml|iu|ui)(?![a-z])")
_PERSONAL_CTX = re.compile(
    r"(?<![a-z])(?:ong|ba|anh|chi|em|chau|benh nhan|bn|khach hang|nhan vien|toi|minh|vo|chong|me|bo|con|"
    r"bi|mac|nhiem|chan doan|dieu tri|duong tinh|tien su|dang dung|dang uong)(?![a-z])"
)
_CLAUSE_END = re.compile(r"[.;,\n(]")


def _lite_medical(text: str, existing: Sequence[Finding]) -> list[Finding]:
    folded, idx = fold_with_map(text)
    if not folded:
        return []
    out: list[Finding] = []

    def personal_context(pos: int) -> bool:
        return bool(_PERSONAL_CTX.search(folded[max(0, pos - 60) : pos])) or any(
            f.type == "VN_PERSON" and 0 <= idx[pos] - f.end <= 120 for f in existing
        )

    def emit(fs: int, fe: int, score: float, rule: str) -> None:
        if fe <= fs:
            return
        s, e = span_to_original(text, idx, fs, fe)
        cut = _CLAUSE_END.search(text, s)
        if cut and cut.start() < e:
            e = cut.start()
        while e > s and text[e - 1] in " \t:-":
            e -= 1
        if e - s >= 2:
            out.append(Finding("MEDICAL_INFO", "T2_NER", s, e, score, rule))

    for m in _MED_TRIGGER.finditer(folded):
        # Chỉ dạng trường biểu mẫu "Chẩn đoán: ..." mới lấy cả mệnh đề phía sau. Không có dấu ":"
        # ("điều trị tại Bệnh viện X") thì mệnh đề sau thường KHÔNG phải thông tin y tế -> dựa vào
        # từ điển bệnh/thuốc bên dưới.
        if not m.group(1):
            continue
        value_start = m.end()
        emit(value_start, min(len(folded), value_start + 80), 0.75, "lite_medical_trigger")
    for m in _MED_LEXICON.finditer(folded):
        if personal_context(m.start()):
            emit(m.start(), m.end(), 0.7, "lite_medical_term")
    for m in _MED_DOSAGE.finditer(folded):
        emit(m.start(), m.end(), 0.7, "lite_medication")
    # Bỏ span trùng/nằm trọn trong span khác (trigger và từ điển cùng bắt "viêm gan B").
    out.sort(key=lambda f: (f.start, -f.end))
    dedup: list[Finding] = []
    for f in out:
        if not any(d.start <= f.start and f.end <= d.end for d in dedup):
            dedup.append(f)
    return dedup


class LiteDetector:
    mode = "lite"

    def detect(self, text: str) -> list[Finding]:
        toks = _tokenize(text)
        persons = _lite_persons(text, toks)
        return persons + _lite_addresses(text, toks) + _lite_orgs(text, toks) + _lite_medical(text, persons)

    def detect_medical(self, text: str, existing: Sequence[Finding] = ()) -> list[Finding]:
        return _lite_medical(text, existing)


# =============================================================================
# Sliding window
# =============================================================================
@dataclass(frozen=True, slots=True)
class Chunk:
    start: int  # offset ký tự [start, end) trên văn bản GỐC
    end: int
    token_start: int
    token_end: int
    safe_start: int  # thực thể bắt đầu trước safe_start bị bỏ (đoạn trước đã thấy trọn)
    safe_end: int  # thực thể kết thúc sau safe_end bị bỏ (đoạn sau sẽ thấy trọn)


_SIMPLE_TOKEN = re.compile(r"[^\W_](?:[^\W_]|[̀-ͯ])*|[^\w\s]")


def _token_offsets(text: str, tokenizer: Any | None) -> list[tuple[int, int]]:
    if tokenizer is None:
        # Tokenizer giả lập (từ + dấu câu) — chỉ dùng cho test/lite, không dùng khi chạy mô hình.
        return [(m.start(), m.end()) for m in _SIMPLE_TOKEN.finditer(text)]
    enc = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True, verbose=False)
    return [tuple(o) for o in enc["offset_mapping"]]


def sliding_window_chunk(
    text: str, max_tokens: int = 450, overlap: int = 64, tokenizer: Any | None = None
) -> list[Chunk]:
    """Cắt văn bản thành các đoạn <= max_tokens token, chồng lấn `overlap` token.

    Cách làm:
    1. Token hóa CẢ văn bản một lần với return_offsets_mapping => biết token thứ i nằm ở
       ký tự [s_i, e_i) của văn bản gốc. Nhờ vậy offset luôn là offset gốc (kể cả emoji/NFD).
    2. Cửa sổ token [i, j) với j = i + max_tokens; lùi j để KHÔNG cắt giữa một từ (token j
       dính liền token j-1, tức là cùng một từ bị tách subword).
    3. Đoạn kế tiếp bắt đầu ở j - overlap (lùi về đầu từ), nên thực thể nằm ở ranh giới
       xuất hiện TRỌN trong ít nhất một đoạn.
    4. safe_start/safe_end: bỏ qua thực thể chạm mép đoạn (có thể bị cắt cụt) — đoạn bên cạnh
       có phiên bản đầy đủ. Vùng chồng lấn còn lại được khử trùng lặp ở `merge_chunk_entities`.
    Mô hình thêm 2 token đặc biệt ([CLS], [SEP]) => tối đa max_tokens + 2 = 452 < 512.
    """
    if max_tokens < 8 or not 0 <= overlap < max_tokens // 2:
        raise ValueError("cần max_tokens >= 8 và 0 <= overlap < max_tokens/2")
    offsets = _token_offsets(text, tokenizer)
    n = len(offsets)
    if n == 0:
        return []
    if n <= max_tokens:
        return [Chunk(offsets[0][0], offsets[-1][1], 0, n, offsets[0][0], offsets[-1][1])]

    def same_word(k: int) -> bool:
        """Token k là phần tiếp theo của CÙNG một từ với token k-1 (subword).

        Không chỉ so offset liền nhau: tokenizer SentencePiece (DeBERTa) trả offset token đầu từ
        TÍNH CẢ dấu cách phía trước ("▁An" -> " An"), nên token nào cũng "liền" token trước.
        Phải nhìn ký tự thật ở chỗ nối: cả hai phía đều là chữ/số thì mới là cùng một từ.
        """
        if not 0 < k < n:
            return False
        (s, e), (_, prev_e) = offsets[k], offsets[k - 1]
        if s != prev_e or e <= s or prev_e <= 0:
            return False
        return _is_word_char(text[s]) and _is_word_char(text[prev_e - 1])

    margin = max(1, overlap // 4)
    min_step = max(1, (max_tokens - overlap) // 2)  # luôn tiến ít nhất chừng này token mỗi đoạn
    windows: list[tuple[int, int]] = []
    i = 0
    while True:
        j = min(i + max_tokens, n)
        if j < n:
            back = j
            while back > i + max_tokens // 2 and same_word(back):
                back -= 1
            j = back
        windows.append((i, j))
        if j >= n:
            break
        nxt = j - overlap
        while nxt > i + min_step and same_word(nxt):
            nxt -= 1
        i = max(nxt, i + min_step)

    chunks = []
    for w, (a, b) in enumerate(windows):
        first, last = w == 0, w == len(windows) - 1
        safe_start = offsets[0][0] if first else offsets[min(a + margin, b - 1)][0]
        safe_end = offsets[-1][1] if last else offsets[max(b - 1 - margin, a)][1]
        chunks.append(Chunk(offsets[a][0], offsets[b - 1][1], a, b, safe_start, safe_end))
    return chunks


@dataclass(slots=True)
class RawEntity:
    start: int
    end: int
    label: str
    score: float


def entities_from_chunks(
    text: str, chunks: Sequence[Chunk], run: Callable[[list[str]], list[list[dict[str, Any]]]]
) -> list[RawEntity]:
    """Chạy NER trên từng đoạn rồi ÁNH XẠ OFFSET về văn bản gốc.

    Pipeline trả offset (start, end) TƯƠNG ĐỐI trong chuỗi đoạn; cộng `chunk.start` là ra offset
    trên văn bản gốc (vì chuỗi đoạn chính là text[chunk.start:chunk.end], không chỉnh sửa gì).
    Thực thể chạm mép không an toàn của đoạn bị bỏ — đoạn kề bên có bản đầy đủ.
    """
    if not chunks:
        return []
    outputs = run([text[c.start : c.end] for c in chunks])
    raw: list[RawEntity] = []
    for c, ents in zip(chunks, outputs):
        for ent in ents:
            s, e = c.start + int(ent["start"]), c.start + int(ent["end"])
            if s < c.safe_start or e > c.safe_end:
                continue
            raw.append(RawEntity(s, e, str(ent["entity_group"]), float(ent["score"])))
    return raw


def _trim(text: str, s: int, e: int) -> tuple[int, int]:
    s, e = max(0, s), min(len(text), e)  # phòng offset lệch từ mô hình
    while s < e and (text[s].isspace() or text[s] in ".,;:-–()\"'"):
        s += 1
    while e > s and (text[e - 1].isspace() or text[e - 1] in ".,;:-–()\"'"):
        e -= 1
    return s, e


def _is_word_char(c: str) -> bool:
    return c.isalnum() or unicodedata.category(c) == "Mn"


def _expand_to_word(text: str, s: int, e: int) -> tuple[int, int]:
    """Nới span ra trọn từ. Cần vì tokenizer SentencePiece cắt "Nguyễn" thành "N"+"ễ"+"n" và
    aggregation "simple" có thể gán mỗi mẩu một nhãn/điểm khác nhau."""
    while s > 0 and _is_word_char(text[s - 1]) and s < len(text) and _is_word_char(text[s]):
        s -= 1
    while e < len(text) and e > 0 and _is_word_char(text[e]) and _is_word_char(text[e - 1]):
        e += 1
    return s, e


# Từ được phép nằm giữa hai mẩu địa chỉ ("Lê Lợi, phường Bến Nghé, quận 1").
_ADDRESS_GAP_WORDS = _nfc_set(
    "phường xã quận huyện tỉnh thành phố tp thị trấn xã đường phố số ngõ ngách hẻm thôn ấp khu p q h tx kp"
)


@dataclass(slots=True)
class _Group:
    start: int
    end: int
    ptype: str
    labels: set[str]
    weight: float  # tổng (độ dài mẩu × điểm)
    length: int  # tổng độ dài các mẩu

    @property
    def score(self) -> float:
        return self.weight / self.length if self.length else 0.0


def _joinable(text: str, g: _Group, start: int, ptype: str) -> bool:
    if g.ptype != ptype:
        return False
    if start <= g.end:
        return True
    gap = text[g.end : start]
    if ptype == "VN_PERSON":
        return gap.strip() == "" and len(gap) <= 2
    if ptype == "VN_ADDRESS":
        words = re.sub(r"[\s,.\-–/]+", " ", gap).split()
        return len(gap) <= 16 and len(words) <= 3 and all(unicodedata.normalize("NFC", w).lower() in _ADDRESS_GAP_WORDS for w in words)
    return gap.strip() == "" and len(gap) <= 1


def _has_required_keyword(text: str, g: "_Group") -> bool:
    pattern = KEYWORD_REQUIRED.get(g.ptype)
    if pattern is None:
        return True
    window, _ = fold_with_map(text[max(0, g.start - 32) : g.start])
    last = None
    for m in pattern.finditer(window):
        last = m
    # Như Tầng 1: giữa từ khóa và thực thể không được có chữ số khác ("Ngày sinh 12/03/1990, hạn 12/03/2030").
    return last is not None and not re.search(r"\d", window[last.end() :])


def merge_chunk_entities(text: str, raw: list[RawEntity], min_score: float, min_len: int = 2) -> list[Finding]:
    """Hậu xử lý kết quả mô hình -> Finding.

    1. Bỏ nhãn chưa ánh xạ và mẩu nhiễu (điểm < min_score/2); cắt khoảng trắng/dấu câu ở mép.
    2. Nới mỗi mẩu ra trọn từ; bỏ từ < min_len ký tự.
    3. Gộp mẩu liền kề CÙNG TYPE dự án (họ+đệm+tên; số nhà+đường+phường+tỉnh). Bước này đồng thời
       khử trùng lặp vùng overlap giữa 2 đoạn và nối thực thể bị cắt ở ranh giới đoạn.
    4. Điểm của cụm = trung bình có trọng số theo độ dài; giữ cụm có điểm >= min_score.
    5. Hai cụm KHÁC type đè lên nhau (cùng một từ bị gán PHONE và BANKACCOUNT) -> giữ cụm nặng hơn.
    """
    items: list[tuple[int, int, str, float]] = []
    for r in raw:
        if r.label not in LABEL_TO_TYPE or r.score < min_score / 2:
            continue
        s, e = _trim(text, r.start, r.end)
        if e <= s:
            continue
        s, e = _expand_to_word(text, s, e)
        if e - s >= min_len:
            items.append((s, e, r.label, r.score))
    items.sort(key=lambda x: (x[0], x[1]))

    groups: list[_Group] = []
    for s, e, label, score in items:
        ptype = LABEL_TO_TYPE[label]
        frag_len = e - s
        target = next((g for g in reversed(groups[-3:]) if _joinable(text, g, s, ptype)), None)
        if target is not None:
            target.end = max(target.end, e)
            target.labels.add(label)
            target.weight += frag_len * score
            target.length += frag_len
        else:
            groups.append(_Group(s, e, ptype, {label}, frag_len * score, frag_len))

    kept = [
        g for g in groups
        if g.score >= min_score
        and len(text[g.start : g.end].strip()) >= min_len
        and not (g.ptype == "VN_ADDRESS" and not (g.labels & ADDRESS_ANCHOR_LABELS) and len(g.labels) < 2)
        and _has_required_keyword(text, g)
    ]
    # Khác type mà chồng lấn -> giữ cụm có tổng trọng số lớn hơn.
    kept.sort(key=lambda g: -g.weight)
    final: list[_Group] = []
    for g in kept:
        if all(g.end <= f.start or g.start >= f.end for f in final):
            final.append(g)
    final.sort(key=lambda g: g.start)
    return [
        Finding(g.ptype, "T2_NER", g.start, g.end, round(g.score, 3), "model:" + "+".join(sorted(g.labels)))  # type: ignore[arg-type]
        for g in final
    ]


# =============================================================================
# Chế độ MODEL
# =============================================================================
class Tier2TooLong(Exception):
    """Văn bản cần quá nhiều đoạn cho mô hình -> manager dùng lite thay thế."""


class ModelDetector:
    mode = "model"

    def __init__(
        self, model_name: str, max_tokens: int = 450, overlap: int = 64, min_score: float = 0.6, max_chunks: int = 0
    ) -> None:
        try:
            import torch
            from transformers import AutoModelForTokenClassification, AutoTokenizer, pipeline
        except ImportError as exc:  # pragma: no cover - phụ thuộc môi trường
            raise Tier2LoadError(
                f"Chưa cài thư viện mô hình ({exc.name}). Cài: pip install -r requirements-model.txt "
                "(torch bản CPU + transformers)."
            ) from exc
        self._torch = torch
        tokenizer = AutoTokenizer.from_pretrained(model_name, use_fast=True)
        if not getattr(tokenizer, "is_fast", False):
            raise Tier2LoadError(
                "Không dựng được tokenizer FAST (cần cho return_offsets_mapping để ánh xạ offset ký tự). "
                "Nguyên nhân thường gặp: repo thiếu tokenizer.json và máy thiếu `tokenizers`/`sentencepiece`/`protobuf` "
                "để chuyển đổi từ spm. Khắc phục: pip install -U tokenizers sentencepiece protobuf, hoặc dùng repo có tokenizer.json. "
                "KHÔNG chạy với tokenizer chậm vì offset sẽ sai."
            )
        model = AutoModelForTokenClassification.from_pretrained(model_name)
        model.eval()
        self.tokenizer = tokenizer
        self.id2label: dict[int, str] = {int(k): v for k, v in model.config.id2label.items()}
        self.pipe = pipeline("token-classification", model=model, tokenizer=tokenizer, aggregation_strategy="simple", device=-1)
        self.max_tokens, self.overlap, self.min_score = max_tokens, overlap, min_score
        self.max_chunks = max_chunks  # 0 = không giới hạn
        # Tokenizer Rust không an toàn khi gọi song song từ nhiều thread ("Already borrowed") -> khóa.
        self._lock = threading.Lock()
        self._lite = LiteDetector()

    def _run(self, chunk_texts: list[str]) -> list[list[dict[str, Any]]]:
        with self._lock, self._torch.inference_mode():
            outputs = self.pipe(chunk_texts)
        if outputs and isinstance(outputs[0], dict):
            outputs = [outputs]  # 1 đoạn: pipeline trả list[dict]
        return outputs

    def raw_entities(self, text: str) -> list[RawEntity]:
        chunks = sliding_window_chunk(text, self.max_tokens, self.overlap, self.tokenizer)
        if self.max_chunks and len(chunks) > self.max_chunks:
            # Mỗi đoạn ~1 s trên CPU; suy luận bị timeout vẫn chạy ngầm và chặn hàng đợi -> từ chối sớm.
            raise Tier2TooLong(f"{len(chunks)} chunks > {self.max_chunks}")
        return entities_from_chunks(text, chunks, self._run)

    def detect(self, text: str) -> list[Finding]:
        found = merge_chunk_entities(text, self.raw_entities(text), self.min_score)
        # Mô hình không có nhãn y tế -> bổ sung heuristic y tế của lite.
        return found + self._lite.detect_medical(text, found)


# =============================================================================
# Quản lý: chọn chế độ, tải nền, fallback, thread pool + timeout
# =============================================================================
class Tier2Timeout(Exception):
    pass


class Tier2Busy(Exception):
    pass


class Tier2Manager:
    def __init__(
        self,
        enabled: bool,
        mode: str,
        model_name: str,
        *,
        max_tokens: int = 450,
        overlap: int = 64,
        min_score: float = 0.6,
        max_concurrency: int = 1,
        max_pending: int = 8,
        max_chunks: int = 0,
        warmup: bool = True,
        detector_factory: Callable[[], Tier2Detector] | None = None,
    ) -> None:
        self.enabled, self.requested_mode, self.model_name = enabled, mode, model_name
        self.max_tokens, self.overlap, self.min_score = max_tokens, overlap, min_score
        self.warmup = warmup
        self.lite = LiteDetector()
        self.detector: Tier2Detector | None = None
        self.status = "off"  # off | lite | loading | model
        self.fallback_reason: str | None = None
        self.load_seconds: float | None = None
        self._factory = detector_factory or (lambda: ModelDetector(model_name, max_tokens, overlap, min_score, max_chunks))
        self._started = False
        self._start_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=max(1, max_concurrency), thread_name_prefix="tier2")
        # "Semaphore" giới hạn số request đang chờ + đang chạy Tầng 2; vượt quá -> degraded ngay.
        self._pending = threading.BoundedSemaphore(max(1, max_concurrency) + max(0, max_pending))

    # ---- vòng đời ----
    def start(self, background: bool = True) -> None:
        with self._start_lock:
            if self._started:
                return
            self._started = True
            if not self.enabled:
                self.status = "off"
                return
            if self.requested_mode == "lite":
                self.detector, self.status = self.lite, "lite"
                return
            self.status = "loading"
            if background:
                threading.Thread(target=self._load_model, name="tier2-loader", daemon=True).start()
            else:
                self._load_model()

    def _load_model(self) -> None:
        import time

        t0 = time.perf_counter()
        try:
            det = self._factory()
            if self.warmup:
                det.detect("Ông Nguyễn Văn An sống tại số 12 đường Lê Lợi, Quận 1, TP. Hồ Chí Minh.")
            self.detector, self.status = det, "model"
            self.load_seconds = round(time.perf_counter() - t0, 1)
            logger.info("tier2 model ready load_s=%.1f warmup=%s", self.load_seconds, self.warmup)
        except Exception as exc:  # noqa: BLE001 — không được làm sập service
            self.fallback_reason = f"{type(exc).__name__}: {str(exc)[:300]}"
            self.detector, self.status = self.lite, "lite"
            logger.warning("tier2 model load failed -> fallback lite: %s", self.fallback_reason)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def health(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "requested_mode": self.requested_mode if self.enabled else "off",
            "mode": self.status,
            "model": self.model_name if self.status in ("model", "loading") else None,
            "fallback_reason": self.fallback_reason,
            "load_seconds": self.load_seconds,
        }

    # ---- suy luận ----
    def _active(self) -> tuple[Tier2Detector | None, str | None]:
        if not self._started:
            self.start()
        if self.status == "off":
            return None, None
        if self.status == "loading":
            return self.lite, "tier2_model_loading"
        return self.detector, None

    def _run(self, det: Tier2Detector, text: str) -> tuple[list[Finding], str | None]:
        try:
            return det.detect(text), None
        except Tier2TooLong:
            return self.lite.detect(text), "tier2_too_long_lite"

    def detect_sync(self, text: str) -> tuple[list[Finding], str | None]:
        det, note = self._active()
        if det is None:
            return [], None
        findings, run_note = self._run(det, text)
        return findings, note or run_note

    async def detect_async(self, text: str, timeout_s: float) -> tuple[list[Finding], str | None]:
        """Chạy trong thread pool riêng. Trả (findings, degraded_reason|None). Không bao giờ raise."""
        det, note = self._active()
        if det is None:
            return [], None
        if not self._pending.acquire(blocking=False):
            return [], "tier2_busy"
        fut: Future[tuple[list[Finding], str | None]] = self._executor.submit(self._run, det, text)
        fut.add_done_callback(lambda _f: self._pending.release())
        try:
            findings, run_note = await asyncio.wait_for(asyncio.wrap_future(fut), timeout_s)
            return findings, note or run_note
        except asyncio.TimeoutError:
            fut.cancel()  # nếu còn trong hàng đợi thì hủy; đang chạy thì để chạy xong (không ngắt được)
            return [], "tier2_timeout"
        except Exception as exc:  # noqa: BLE001
            return [], f"tier2_error:{type(exc).__name__}"
