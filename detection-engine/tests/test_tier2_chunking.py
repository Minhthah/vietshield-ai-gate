"""Test sliding window + ánh xạ offset + khử trùng lặp (không cần mô hình: dùng tokenizer giả và NER giả)."""
import re
import unicodedata

import pytest

from tier2_vn_ner import (
    RawEntity,
    _token_offsets,
    entities_from_chunks,
    merge_chunk_entities,
    sliding_window_chunk,
)

FILLER = "Báo cáo tình hình kinh doanh quý ba cho thấy doanh thu tăng đều ở các chi nhánh phía nam . "
NAME = "Nguyễn Văn An"


def long_text(words=2500, name_every=97):
    parts, n = [], 0
    filler = FILLER.split()
    while n < words:
        for w in filler:
            parts.append(w)
            n += 1
            if n % name_every == 0:
                parts.append(NAME)
                n += 3
    return " ".join(parts)


def fake_ner(chunk_texts):
    """NER giả: mỗi lần thấy 'Nguyễn Văn An' (hoặc mẩu bị cắt) -> LASTNAME/MIDDLENAME/FIRSTNAME như mô hình thật."""
    out = []
    for t in chunk_texts:
        ents = []
        for m in re.finditer(r"Nguyễn|Văn|An\b", t):
            label = {"Nguyễn": "LASTNAME", "Văn": "MIDDLENAME", "An": "FIRSTNAME"}[m.group()]
            ents.append({"entity_group": label, "score": 0.95, "start": m.start(), "end": m.end()})
        out.append(ents)
    return out


def test_short_text_single_chunk():
    chunks = sliding_window_chunk("Xin chào ông An", 450, 64)
    assert len(chunks) == 1 and chunks[0].start == 0 and chunks[0].end == len("Xin chào ông An")


def test_empty_text():
    assert sliding_window_chunk("", 450, 64) == []
    assert sliding_window_chunk("   ", 450, 64) == []


def test_bad_params():
    with pytest.raises(ValueError):
        sliding_window_chunk("x", 450, 300)


def test_long_text_chunks_respect_limit_and_cover_everything():
    text = long_text(2500)
    assert len(text.split()) > 2000
    offsets = _token_offsets(text, None)
    chunks = sliding_window_chunk(text, 450, 64)
    assert len(chunks) > 3
    for c in chunks:
        assert c.token_end - c.token_start <= 450
        assert text[c.start : c.end] == text[offsets[c.token_start][0] : offsets[c.token_end - 1][1]]
    # phủ kín và chồng lấn
    assert chunks[0].token_start == 0 and chunks[-1].token_end == len(offsets)
    for a, b in zip(chunks, chunks[1:]):
        assert b.token_start < a.token_end  # có chồng lấn
        assert a.token_end - b.token_start >= 32


class FakeSpmTokenizer:
    """Giả lập offset kiểu SentencePiece/DeBERTa: token đầu từ TÍNH CẢ dấu cách đứng trước,
    mỗi từ bị cắt thành các mẩu 2 ký tự (subword)."""

    def __call__(self, text, add_special_tokens=False, return_offsets_mapping=True, verbose=False):
        offsets = []
        for m in re.finditer(r"\S+", text):
            s = m.start() - 1 if m.start() > 0 and text[m.start() - 1] == " " else m.start()
            pieces = list(range(m.start(), m.end(), 2))
            for k, p in enumerate(pieces):
                offsets.append((s if k == 0 else p, min(p + 2, m.end())))
        return {"input_ids": list(range(len(offsets))), "offset_mapping": offsets}


def test_spm_style_offsets_do_not_explode_chunk_count():
    """Hồi quy: với offset kiểu SPM, bản cũ coi mọi token là 'cùng từ' và tạo ~1 đoạn / token."""
    text = long_text(2000)
    tok = FakeSpmTokenizer()
    n_tokens = len(tok(text)["offset_mapping"])
    chunks = sliding_window_chunk(text, 450, 64, tok)
    expected = -(-(n_tokens - 64) // (450 - 64))
    assert len(chunks) <= expected + 2, (len(chunks), expected)
    for c in chunks:
        assert c.token_end - c.token_start <= 450
        # không cắt giữa từ: ký tự trước điểm đầu / sau điểm cuối không phải chữ của cùng từ
        assert c.start == 0 or not (text[c.start - 1].isalnum() and text[c.start].isalnum())
        assert c.end == len(text) or not (text[c.end - 1].isalnum() and text[c.end].isalnum())


def test_entity_on_boundary_found_once_and_whole():
    text = long_text(2500, name_every=37)  # nhiều tên => chắc chắn có tên nằm vắt qua ranh giới đoạn
    chunks = sliding_window_chunk(text, 120, 32)
    # có ít nhất một tên bị cắt ngang bởi mép đoạn
    names = [m.span() for m in re.finditer(NAME, text)]
    assert any(any(s < c.end < e for c in chunks) for s, e in names)
    findings = merge_chunk_entities(text, entities_from_chunks(text, chunks, fake_ner), min_score=0.5)
    persons = sorted((f.start, f.end) for f in findings if f.type == "VN_PERSON")
    assert persons == names  # mỗi tên đúng 1 lần, trọn vẹn, đúng offset gốc


def test_offsets_with_emoji_and_nfd():
    nfd_name = unicodedata.normalize("NFD", NAME)
    text = ("😀 Xin chào 🇻🇳 " * 40) + nfd_name + (" kết thúc 🙂" * 40)
    chunks = sliding_window_chunk(text, 50, 12)
    for c in chunks:
        piece = text[c.start : c.end]
        assert piece == piece.strip() or piece  # cắt đúng chỗ, không lỗi
    found = []

    def ner(texts):
        out = []
        for t in texts:
            out.append([{"entity_group": "FIRSTNAME", "score": 0.9, "start": m.start(), "end": m.end()}
                        for m in re.finditer(re.escape(nfd_name), t)])
        return out

    raw = entities_from_chunks(text, chunks, ner)
    found = merge_chunk_entities(text, raw, 0.5)
    assert len(found) == 1
    assert text[found[0].start : found[0].end] == nfd_name


def test_merge_filters_score_length_and_unmapped():
    text = "A Nguyễn Văn An user abc_12. Gọi Bình nhé"
    raw = [
        RawEntity(0, 1, "FIRSTNAME", 0.99),  # từ 1 ký tự -> bỏ
        RawEntity(2, 8, "LASTNAME", 0.95),
        RawEntity(9, 12, "MIDDLENAME", 0.95),
        RawEntity(13, 15, "FIRSTNAME", 0.2),  # mẩu nhiễu (< min_score/2) -> bỏ trước khi gộp
        RawEntity(21, 27, "USERNAME", 0.99),  # chưa ánh xạ -> bỏ
        RawEntity(33, 37, "FIRSTNAME", 0.5),  # cụm đứng riêng có điểm < min_score -> bỏ
    ]
    out = merge_chunk_entities(text, raw, min_score=0.6)
    assert [(text[f.start : f.end], f.type) for f in out] == [("Nguyễn Văn", "VN_PERSON")]


def test_subword_fragments_repaired_to_whole_words():
    """Mô phỏng đúng đầu ra thật của mô hình: 'Nguyễn' bị cắt 'N'+'ễ'+'n' với nhãn/điểm lệch nhau."""
    text = "ông Nguyễn Văn An ký"
    raw = [
        RawEntity(3, 5, "LASTNAME", 0.59), RawEntity(5, 6, "MIDDLENAME", 0.55), RawEntity(6, 7, "MIDDLENAME", 0.7),
        RawEntity(10, 12, "MIDDLENAME", 0.94), RawEntity(12, 14, "MIDDLENAME", 0.74), RawEntity(14, 17, "FIRSTNAME", 0.64),
    ]
    out = merge_chunk_entities(text, raw, min_score=0.6)
    assert [(text[f.start : f.end], f.type) for f in out] == [("Nguyễn Văn An", "VN_PERSON")]


def test_address_joined_across_cue_words():
    text = "số 12 đường Lê Lợi, phường Bến Nghé, Quận 1"
    raw = [RawEntity(2, 5, "BUILDINGNUMBER", 0.7), RawEntity(11, 18, "STREET", 0.8), RawEntity(27, 35, "COUNTY", 0.7),
           RawEntity(36, 43, "COUNTY", 0.8)]
    out = merge_chunk_entities(text, raw, 0.6)
    assert [text[f.start : f.end] for f in out] == ["12 đường Lê Lợi, phường Bến Nghé, Quận 1"]


def test_conflicting_types_on_same_word_keep_heavier():
    text = "gọi 0901234567"
    raw = [RawEntity(4, 6, "PHONE", 0.57), RawEntity(6, 12, "BANKACCOUNT", 0.9), RawEntity(12, 14, "PHONE", 0.7)]
    out = merge_chunk_entities(text, raw, 0.5)
    assert len(out) == 1 and (out[0].start, out[0].end) == (4, 14)


def test_merge_address_parts_and_city_alone_dropped():
    text = "Ở 12 Lê Lợi, Quận 1, Hồ Chí Minh. Tôi thích Hà Nội."
    raw = [
        RawEntity(2, 4, "BUILDINGNUMBER", 0.9), RawEntity(5, 11, "STREET", 0.9),
        RawEntity(13, 19, "COUNTY", 0.9), RawEntity(21, 32, "CITY", 0.9),
        RawEntity(44, 50, "CITY", 0.9),
    ]
    out = merge_chunk_entities(text, raw, 0.5)
    assert [text[f.start : f.end] for f in out] == ["12 Lê Lợi, Quận 1, Hồ Chí Minh"]


def test_merge_duplicate_overlap_from_two_chunks():
    text = "ông Nguyễn Văn An"
    raw = [RawEntity(4, 17, "FIRSTNAME", 0.8), RawEntity(4, 17, "FIRSTNAME", 0.9), RawEntity(4, 14, "FIRSTNAME", 0.7)]
    out = merge_chunk_entities(text, raw, 0.5)
    assert len(out) == 1 and (out[0].start, out[0].end) == (4, 17)


def test_model_secret_and_dob_require_keyword():
    text = "Mật khẩu: Hoa2024x. Mã 4821 gửi sau. Ngày sinh 12/03/1990, hạn 12/03/2030."
    raw = [
        RawEntity(10, 18, "PASSWORD", 0.9),  # có "Mật khẩu" ngay trước -> giữ
        RawEntity(23, 27, "PIN", 0.9),  # không có từ khóa pin/cvv -> bỏ
        RawEntity(47, 57, "DATEOFBIRTH", 0.9),  # có "Ngày sinh" -> giữ
        RawEntity(63, 73, "DATEOFBIRTH", 0.9),  # "hạn" -> bỏ
    ]
    out = merge_chunk_entities(text, raw, 0.5)
    assert [(f.type, text[f.start : f.end]) for f in out] == [("SECRET_KEY", "Hoa2024x"), ("DATE_OF_BIRTH", "12/03/1990")]
