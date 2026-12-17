"""Chuẩn hóa văn bản dùng chung cho các tầng.

`fold_with_map` trả về văn bản đã "gập" (NFKC, chữ thường, bỏ dấu tiếng Việt, đ->d,
bỏ ký tự zero-width, gộp khoảng trắng) KÈM bảng ánh xạ: vị trí i trong chuỗi đã gập
tương ứng ký tự `index_map[i]` trong chuỗi gốc. Nhờ vậy ta so khớp trên chuỗi đã gập
nhưng vẫn trả được (start, end) đúng theo văn bản gốc.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# Ký tự vô hình hay bị chèn để lách bộ lọc ("ig​nore").
ZERO_WIDTH = frozenset("​‌‍‎‏⁠⁡⁢⁣⁤﻿­᠎")

_SPECIAL = {"đ": "d", "Đ": "d", "ø": "o", "ł": "l"}


@lru_cache(maxsize=8192)  # ký tự lặp lại rất nhiều -> cache giúp nhanh gấp nhiều lần
def _fold_char(ch: str) -> str:
    if ch in _SPECIAL:
        return _SPECIAL[ch]
    # NFKC gom ký tự "tương thích" (chữ full-width, chữ toán học...) về dạng thường,
    # sau đó NFD tách dấu ra thành ký tự tổ hợp (category Mn) để bỏ đi.
    decomposed = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", ch))
    out = "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower()
    return "".join(_SPECIAL.get(c, c) for c in out)


def fold_with_map(text: str) -> tuple[str, list[int]]:
    """Gập văn bản và trả bảng ánh xạ vị trí về văn bản gốc."""
    out: list[str] = []
    index_map: list[int] = []
    last_space = True  # bỏ khoảng trắng đầu chuỗi
    for i, ch in enumerate(text):
        if ch in ZERO_WIDTH:
            continue
        if not ch.isspace() and unicodedata.category(ch) in ("Cc", "Cf"):
            # Ký tự điều khiển / định dạng vô hình (bidi override U+202E, tag chars...).
            continue
        if ch.isspace():
            if not last_space:
                out.append(" ")
                index_map.append(i)
                last_space = True
            continue
        folded = _fold_char(ch)
        for c in folded:
            if c.isspace():
                if last_space:
                    continue
                c = " "
                last_space = True
            else:
                last_space = False
            out.append(c)
            index_map.append(i)
    return "".join(out), index_map


# Leetspeak đơn giản: chỉ đổi khi nằm trong "từ" có ít nhất 2 chữ cái (không đụng số "2025").
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_LEET_WORD = re.compile(r"[a-z0-9@$]+")
# Chuỗi >= 4 chữ cái ĐƠN cách nhau bởi ký tự phân cách: "i g n o r e", "i.g.n.o.r.e", "s-y-s-t-e-m".
_SPACED_LETTERS = re.compile(r"(?<![a-z0-9])[a-z](?:[ .\-_*/|+~]{1,2}[a-z]){3,}(?![a-z0-9])")


def canonicalize_with_map(text: str) -> tuple[str, list[int]]:
    """Chuẩn hóa mạnh cho Tầng 3: fold + leetspeak + gộp chữ bị chèn phân cách.

    Mỗi bước biến đổi đều cập nhật `index_map` để vẫn trỏ về vị trí ký tự gốc.
    """
    folded, index_map = fold_with_map(text)

    # 1) Leetspeak: thay 1 ký tự bằng 1 ký tự -> bảng ánh xạ không đổi.
    chars = list(folded)
    for m in _LEET_WORD.finditer(folded):
        word = m.group()
        if sum(c.isalpha() for c in word) >= 2 and word != word.translate(_LEET):
            chars[m.start() : m.end()] = word.translate(_LEET)
    leet = "".join(chars)

    # 2) Gộp "i g n o r e" -> "ignore": bỏ ký tự phân cách, bỏ luôn vị trí tương ứng trong bảng.
    out: list[str] = []
    new_map: list[int] = []
    cursor = 0
    for m in _SPACED_LETTERS.finditer(leet):
        out.append(leet[cursor : m.start()])
        new_map.extend(index_map[cursor : m.start()])
        for k in range(m.start(), m.end()):
            if leet[k].isalpha():
                out.append(leet[k])
                new_map.append(index_map[k])
        cursor = m.end()
    out.append(leet[cursor:])
    new_map.extend(index_map[cursor:])
    return "".join(out), new_map


def span_to_original(text: str, index_map: list[int], start: int, end: int) -> tuple[int, int]:
    """Đổi span [start, end) trên chuỗi chuẩn hóa thành span trên văn bản gốc.

    end gốc = vị trí ký tự gốc cuối + 1, rồi nuốt thêm dấu tổ hợp/zero-width dính sau
    (văn bản dạng NFD: "e" + U+0301 — dấu bị bỏ khi chuẩn hóa nhưng phải nằm trong span).
    """
    o_start = index_map[start]
    o_end = index_map[end - 1] + 1
    while o_end < len(text) and (unicodedata.category(text[o_end]) in ("Mn", "Cf") or text[o_end] in ZERO_WIDTH):
        o_end += 1
    return o_start, o_end


def fold(text: str) -> str:
    """Như `fold_with_map` nhưng chỉ lấy chuỗi (dùng cho cửa sổ từ khóa ngắn)."""
    return fold_with_map(text)[0]


def sanitize_unicode(text: str) -> str:
    """Thay surrogate lẻ (JSON hợp lệ nhưng không mã hóa được UTF-8) bằng U+FFFD.

    Thay 1 ký tự bằng 1 ký tự nên offset không đổi.
    """
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return "".join("�" if 0xD800 <= ord(c) <= 0xDFFF else c for c in text)
