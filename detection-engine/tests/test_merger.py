from time import perf_counter

import pytest

import merger
from findings import Finding
from schemas import InspectRequest


def build(text, findings, mode="reversible_mask", target="chatgpt.com"):
    req = InspectRequest(prompt_text=text, mode=mode, target_ai=target)
    return merger.build_response(req, text, findings, perf_counter())


def F(t, tier, s, e, score=0.9):
    return Finding(t, tier, s, e, score)


def test_overlap_tier1_beats_tier2_even_if_shorter():
    text = "Ông Nguyễn Văn An 0901234567"
    a = F("VN_PERSON", "T2_NER", 0, len(text))  # NER lấy nhầm cả số
    b = F("VN_PHONE", "T1_REGEX", 18, 28)
    kept = merger.resolve_overlaps([a, b])
    assert [k.type for k in kept] == ["VN_PHONE"]


def test_overlap_tier3_beats_tier2():
    kept = merger.resolve_overlaps([F("VN_PERSON", "T2_NER", 0, 10), F("SECRET_KEY", "T3_OWASP", 5, 8)])
    assert [k.tier for k in kept] == ["T3_OWASP"]


def test_overlap_same_tier_longer_wins():
    kept = merger.resolve_overlaps([F("VN_PHONE", "T1_REGEX", 0, 10), F("BANK_CARD", "T1_REGEX", 0, 16)])
    assert [k.type for k in kept] == ["BANK_CARD"]


def test_overlap_same_span_higher_score_wins():
    kept = merger.resolve_overlaps([F("VN_PHONE", "T1_REGEX", 0, 10, 0.85), F("VN_TAX_ID", "T1_REGEX", 0, 10, 0.97)])
    assert [k.type for k in kept] == ["VN_TAX_ID"]


def test_tokens_numbered_per_type_and_reused():
    text = "A 0901234567, B 0912345678, lại A 090 123 4567"
    fs = [F("VN_PHONE", "T1_REGEX", 2, 12), F("VN_PHONE", "T1_REGEX", 16, 26), F("VN_PHONE", "T1_REGEX", 34, 46)]
    resp = build(text, fs)
    assert [e.token for e in resp.detected_entities] == ["[PHONE_1]", "[PHONE_2]", "[PHONE_1]"]
    assert resp.sanitized_text == "A [PHONE_1], B [PHONE_2], lại A [PHONE_1]"


def test_sanitized_positions_and_originals():
    text = "Ông Trần Bình, CCCD 079203001234, SĐT 0901234567."
    fs = [F("VN_PERSON", "T2_NER", 4, 13), F("VN_CCCD", "T1_REGEX", 20, 32), F("VN_PHONE", "T1_REGEX", 38, 48)]
    resp = build(text, fs)
    assert resp.action == "MASK_AND_ALLOW"
    for e in resp.detected_entities:
        assert text[e.start : e.end] == e.original
    assert resp.sanitized_text == "Ông [PERSON_1], CCCD [VN_ID_1], SĐT [PHONE_1]."


def test_secret_token_is_redacted_key():
    text = "key sk-proj-abcdefgh12345678"
    resp = build(text, [F("SECRET_KEY", "T1_REGEX", 4, len(text))])
    assert resp.action == "BLOCK"
    assert resp.detected_entities[0].token == "[REDACTED_KEY]"
    assert resp.risk_score >= 90
    assert "sk-proj" not in resp.sanitized_text


def test_signal_does_not_swallow_pii():
    text = "x = '079203001234'\nprint(x)"
    fs = [F("SOURCE_CODE", "T1_REGEX", 0, len(text)), F("VN_CCCD", "T1_REGEX", 5, 17)]
    resp = build(text, fs)
    assert {e.type for e in resp.detected_entities} == {"SOURCE_CODE", "VN_CCCD"}
    assert resp.action == "REROUTE_LOCAL"
    assert resp.sanitized_text == text  # định tuyến nội bộ: giữ nguyên
    assert "PDPL_91_2025_SENSITIVE" in resp.compliance_tags


@pytest.mark.parametrize(
    "types, mode, action",
    [
        (set(), "reversible_mask", "ALLOW"),
        ({"VN_PHONE"}, "reversible_mask", "MASK_AND_ALLOW"),
        ({"SOURCE_CODE"}, "reversible_mask", "REROUTE_LOCAL"),
        ({"SOURCE_CODE", "SECRET_KEY"}, "reversible_mask", "BLOCK"),
        ({"PROMPT_INJECTION"}, "reversible_mask", "BLOCK"),
        ({"VN_PHONE"}, "strict_block", "BLOCK"),
        ({"SOURCE_CODE"}, "strict_block", "BLOCK"),
        (set(), "strict_block", "ALLOW"),
        ({"VN_CCCD"}, "sovereign_route", "REROUTE_LOCAL"),
        ({"VN_PHONE"}, "sovereign_route", "MASK_AND_ALLOW"),
        ({"SECRET_KEY"}, "sovereign_route", "BLOCK"),
    ],
)
def test_decide_action(types, mode, action):
    assert merger.decide_action(types, mode) == action


def test_compliance_tags():
    text = "CCCD 079203001234"
    fs = [F("VN_CCCD", "T1_REGEX", 5, 17)]
    foreign = build(text, fs, target="chatgpt.com")
    assert foreign.compliance_tags == ["PDPL_91_2025_SENSITIVE", "PDPL_91_2025_CROSS_BORDER", "AI_LAW_134_2025_AUDIT"]
    local = build(text, fs, target="ai.congty.vn")
    assert "PDPL_91_2025_CROSS_BORDER" not in local.compliance_tags
    clean = build("xin chào", [])
    assert clean.compliance_tags == [] and clean.action == "ALLOW" and clean.risk_score == 0


@pytest.mark.parametrize(
    "target, foreign",
    [("chatgpt.com", True), ("https://claude.ai/chat", True), ("localhost:11434", False), ("ollama", False),
     ("gpt.fpt.vn", False), ("", True), ("[::1]:8000", False)],
)
def test_is_foreign_target(target, foreign):
    cfg = merger.MergeConfig()
    assert merger.is_foreign_target(target, cfg.domestic_hosts, cfg.domestic_suffixes) is foreign


def test_risk_ranges():
    one = build("0901234567", [F("VN_PHONE", "T1_REGEX", 0, 10)])
    assert 40 <= one.risk_score <= 80
    many = build("x" * 100, [F("BANK_CARD", "T1_REGEX", i * 10, i * 10 + 5) for i in range(9)])
    assert many.risk_score == 80
    code = build("def f(): pass", [F("SOURCE_CODE", "T1_REGEX", 0, 13)])
    assert code.risk_score == 70


def test_email_and_dob_tokens_and_reuse():
    text = "a@x.vn sinh 01/02/1990; lại a@x.vn"
    fs = [F("EMAIL", "T1_REGEX", 0, 6), F("DATE_OF_BIRTH", "T1_REGEX", 12, 22), F("EMAIL", "T1_REGEX", 28, 34)]
    resp = build(text, fs)
    assert resp.action == "MASK_AND_ALLOW"
    assert resp.sanitized_text == "[EMAIL_1] sinh [DOB_1]; lại [EMAIL_1]"
    assert "PDPL_91_2025_SENSITIVE" not in resp.compliance_tags
