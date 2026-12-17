"""Test với mô hình THẬT. Tự bỏ qua nếu mô hình chưa có trong cache (xem conftest.model_available)."""
import re
import unicodedata

import pytest

from tests.conftest import MODEL_NAME

pytestmark = pytest.mark.model


@pytest.fixture(scope="module")
def det():
    from tier2_vn_ner import ModelDetector

    return ModelDetector(MODEL_NAME)


def test_tokenizer_is_fast(det):
    assert det.tokenizer.is_fast
    enc = det.tokenizer("Nguyễn Văn An", return_offsets_mapping=True, add_special_tokens=False)
    assert enc["offset_mapping"]


def test_all_model_labels_accounted(det):
    from tier2_vn_ner import LABEL_TO_TYPE, UNMAPPED_LABELS

    entities = {lab.split("-", 1)[-1] for lab in det.id2label.values()} - {"O"}
    assert entities - set(LABEL_TO_TYPE) - set(UNMAPPED_LABELS) == set()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Hợp đồng ký giữa Công ty TNHH An Phát và ông Nguyễn Văn An.",
         {("ORG_NAME", "Công ty TNHH An Phát"), ("VN_PERSON", "Nguyễn Văn An")}),
        ("Nhờ chị Trần Thị Bích Ngọc ở Vinamilk gọi lại.", {("VN_PERSON", "Trần Thị Bích Ngọc"), ("ORG_NAME", "Vinamilk")}),
        ("Hôm nay trời đẹp, chúng tôi đi họp ở Hà Nội.", set()),
    ],
)
def test_model_core_entities(det, text, expected):
    got = {(f.type, text[f.start : f.end]) for f in det.detect(text)}
    assert got == expected


def test_model_address_span_matches_original(det):
    text = "Giao hàng tới số 12 đường Lê Lợi, phường Bến Nghé, Quận 1, TP. Hồ Chí Minh giúp tôi."
    addrs = [f for f in det.detect(text) if f.type == "VN_ADDRESS"]
    assert addrs and "Lê Lợi" in text[addrs[0].start : addrs[0].end]


def long_doc(words: int, name_every: int = 60) -> tuple[str, list[tuple[int, int]]]:
    filler = ("Báo cáo tình hình kinh doanh quý ba cho thấy doanh thu tăng đều ở các chi nhánh phía nam "
              "và chi phí vận hành được kiểm soát tốt hơn so với cùng kỳ năm trước .").split()
    parts, n, k = [], 0, 0
    while n < words:
        parts.append(filler[k % len(filler)])
        k += 1
        n += 1
        if n % name_every == 0:
            parts += ["Người", "phụ", "trách", "là", "ông", "Nguyễn", "Văn", "An", "."]
            n += 9
    text = " ".join(parts)
    return text, [m.span() for m in re.finditer("Nguyễn Văn An", text)]


@pytest.mark.parametrize("words", [2500, 5000])
def test_chunks_never_exceed_512_tokens(det, words):
    from tier2_vn_ner import sliding_window_chunk

    text, _ = long_doc(words)
    n_tokens = len(det.tokenizer(text, add_special_tokens=False)["input_ids"])
    chunks = sliding_window_chunk(text, 450, 64, det.tokenizer)
    assert 2 < len(chunks) <= -(-(n_tokens - 64) // (450 - 64)) + 2  # số đoạn hợp lý (hồi quy lỗi offset SPM)
    for c in chunks:
        n_tokens = len(det.tokenizer(text[c.start : c.end])["input_ids"])  # có cả [CLS]/[SEP]
        assert n_tokens <= 512, n_tokens


def test_long_document_entities_found_once_without_partials(det):
    """Kiểm tra TÍNH CHẤT của chunking (không phải chất lượng mô hình):
    - không thực thể trùng lặp ở vùng overlap, không mẩu tên bị cắt cụt;
    - tên nằm vắt qua ranh giới đoạn vẫn được tìm thấy nếu mô hình tìm được nó khi đứng riêng.
    """
    from tier2_vn_ner import entities_from_chunks, merge_chunk_entities, sliding_window_chunk

    text, names = long_doc(2500, name_every=45)
    chunks = sliding_window_chunk(text, 120, 32, det.tokenizer)  # cửa sổ nhỏ => nhiều ranh giới
    boundary_names = [(s, e) for s, e in names if any(s < c.end < e or s < c.start < e for c in chunks)]
    assert boundary_names, "cần ít nhất 1 tên vắt qua ranh giới"
    persons = [f for f in merge_chunk_entities(text, entities_from_chunks(text, chunks, det._run), det.min_score)
               if f.type == "VN_PERSON"]
    spans = [(f.start, f.end) for f in persons]
    assert len(spans) == len(set(spans))  # không trùng lặp vùng overlap
    for s, e in spans:  # không có mẩu tên bị cắt cụt
        for ns, ne in names:
            if s < ne and ns < e:
                assert (s, e) == (ns, ne), (text[s:e], text[ns:ne])
    # Tên ở ranh giới: so với kết quả của mô hình trên ngữ cảnh cục bộ ±60 ký tự (không cắt).
    for s, e in boundary_names:
        a, b = max(0, s - 60), min(len(text), e + 60)
        local = {(f.start + a, f.end + a) for f in det.detect(text[a:b]) if f.type == "VN_PERSON"}
        if (s, e) in local:
            assert (s, e) in spans, f"tên ở ranh giới bị mất do chunking: {text[s:e]!r}"


def test_model_offsets_with_emoji_and_nfd(det):
    name = unicodedata.normalize("NFD", "Trần Thị Bích Ngọc")
    text = "😀🇻🇳 Xin chào! Nhờ chị " + name + " gửi hồ sơ 🙂"
    persons = [f for f in det.detect(text) if f.type == "VN_PERSON"]
    assert len(persons) == 1
    assert text[persons[0].start : persons[0].end] == name


def test_manager_model_mode_and_pipeline_e2e(det):
    from config import Settings
    from pipeline import DetectionPipeline
    from schemas import InspectRequest
    from tier2_vn_ner import Tier2Manager

    m = Tier2Manager(True, "model", MODEL_NAME, detector_factory=lambda: det, warmup=False)
    m.start(background=False)
    assert m.health()["mode"] == "model"
    p = DetectionPipeline(Settings(), m)
    # Câu không có thực thể Tầng 1: mô hình phải bắt được người + tổ chức qua toàn bộ pipeline.
    text = "Hợp đồng ký giữa Công ty TNHH An Phát và ông Nguyễn Văn An."
    resp = p.inspect(InspectRequest(prompt_text=text))
    assert {(e.type, e.tier) for e in resp.detected_entities} == {("VN_PERSON", "T2_NER"), ("ORG_NAME", "T2_NER")}
    assert resp.sanitized_text == "Hợp đồng ký giữa [ORG_1] và ông [PERSON_1]."
    # Có thực thể Tầng 1: tính chất tích hợp (không khẳng định mô hình bắt được gì — xem ghi chú độ ổn định).
    text2 = "Ông Nguyễn Văn An, CCCD 079203001234, làm việc tại Công ty TNHH An Phát."
    resp2 = p.inspect(InspectRequest(prompt_text=text2))
    assert ("VN_CCCD", "T1_REGEX") in {(e.type, e.tier) for e in resp2.detected_entities}
    for e in resp2.detected_entities:
        assert text2[e.start : e.end] == e.original
    assert "079203001234" not in resp2.sanitized_text


def test_model_context_sensitivity_documented(det):
    """Ghi lại (không che giấu) độ nhạy ngữ cảnh: cùng một tên, ngữ cảnh khác -> kết quả khác."""
    with_cccd = "Ông Nguyễn Văn An, CCCD 079203001234, làm việc tại Công ty TNHH An Phát."
    blanked = "Ông Nguyễn Văn An, CCCD             , làm việc tại Công ty TNHH An Phát."
    a = {f.type for f in det.detect(with_cccd)}
    b = {f.type for f in det.detect(blanked)}
    print(f"\n[độ nhạy ngữ cảnh] nguyên văn={sorted(a)} | che bằng dấu cách={sorted(b)}")
