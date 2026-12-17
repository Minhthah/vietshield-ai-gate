"""Đánh giá các cấu hình phát hiện trên tập template và hard_cases.

    python benchmarks/run_eval.py [--repeat 5] [--model-repeat 1] [--skip-model]

Cấu hình:
  A  Chỉ Tầng 1                     E  T1 + T3
  B  Chỉ Tầng 3                     F  T1 + T3 + T2 lite
  C  Chỉ Tầng 2 lite                G  T1 + T3 + T2 model, TIER2_MASK_TIER1=true  (mặc định)
  D  Chỉ Tầng 2 model (NER đơn lẻ)  H  T1 + T3 + T2 model, TIER2_MASK_TIER1=false

KHÔNG sửa luật phát hiện ở đây. Kết quả: RESULTS.md, results.json, results.png (cùng thư mục).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent / "detection-engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(HERE))
os.environ.setdefault("HF_HUB_OFFLINE", "1")

import logging  # noqa: E402

logging.disable(logging.WARNING)  # log của engine không cần trong benchmark

from config import Settings  # noqa: E402
from pipeline import DetectionPipeline  # noqa: E402
from schemas import InspectRequest  # noqa: E402
from tier2_vn_ner import Tier2Manager  # noqa: E402

import load_hard_cases  # noqa: E402

MODEL_NAME = "OpenMed/OpenMed-PII-Vietnamese-SuperClinical-Base-184M-v1"
SIGNALS = ("SOURCE_CODE", "PROMPT_INJECTION")
SPAN_TYPES = ("VN_PERSON", "VN_ADDRESS", "ORG_NAME", "MEDICAL_INFO", "FINANCIAL_INFO", "VN_CCCD", "VN_PHONE",
              "VN_TAX_ID", "BANK_CARD", "EMAIL", "DATE_OF_BIRTH", "SECRET_KEY")
PII = set(SPAN_TYPES) - {"SECRET_KEY"}
ACTIONS = ("ALLOW", "MASK_AND_ALLOW", "REROUTE_LOCAL", "BLOCK")


@dataclass
class ConfigSpec:
    key: str
    label: str
    tiers: frozenset[str]
    tier2_mode: str | None  # None = tắt
    mask_tier1: bool = True

    @property
    def needs_model(self) -> bool:
        return self.tier2_mode == "model"


CONFIGS = [
    ConfigSpec("A", "Chỉ T1", frozenset({"t1"}), None),
    ConfigSpec("B", "Chỉ T3", frozenset({"t3"}), None),
    ConfigSpec("C", "Chỉ T2 lite", frozenset({"t2"}), "lite"),
    ConfigSpec("D", "Chỉ T2 model (NER đơn lẻ)", frozenset({"t2"}), "model"),
    ConfigSpec("E", "T1+T3", frozenset({"t1", "t3"}), None),
    ConfigSpec("F", "T1+T3+T2 lite", frozenset({"t1", "t2", "t3"}), "lite"),
    ConfigSpec("G", "T1+T3+T2 model (mask T1)", frozenset({"t1", "t2", "t3"}), "model", True),
    ConfigSpec("H", "T1+T3+T2 model (không mask T1)", frozenset({"t1", "t2", "t3"}), "model", False),
]


# ----------------------------------------------------------------------------- dựng pipeline ---
def model_cached() -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
        import transformers  # noqa: F401
    except ImportError:
        return False
    p = try_to_load_from_cache(MODEL_NAME, "model.safetensors")
    return isinstance(p, str) and os.path.exists(p)


_MODEL_DETECTOR = None


def shared_model():
    global _MODEL_DETECTOR
    if _MODEL_DETECTOR is None:
        from tier2_vn_ner import ModelDetector

        s = Settings()
        _MODEL_DETECTOR = ModelDetector(MODEL_NAME, s.tier2_max_tokens, s.tier2_overlap, s.tier2_min_score, s.tier2_max_chunks)
    return _MODEL_DETECTOR


def make_pipeline(spec: ConfigSpec) -> DetectionPipeline:
    settings = Settings(
        TIER2_ENABLED=spec.tier2_mode is not None,
        TIER2_MODE=spec.tier2_mode or "lite",
        TIER2_PRELOAD=False,
        TIER2_MASK_TIER1=spec.mask_tier1,
    )
    factory = shared_model if spec.needs_model else None
    manager = Tier2Manager(
        settings.tier2_enabled, settings.tier2_mode, MODEL_NAME, detector_factory=factory, warmup=False,
        max_chunks=settings.tier2_max_chunks,
    )
    manager.start(background=False)
    if spec.needs_model and manager.status != "model":
        raise RuntimeError(f"mô hình không nạp được: {manager.fallback_reason}")
    return DetectionPipeline(settings, manager)


# ----------------------------------------------------------------------------- chỉ số ---
def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4)}


def match(gold: list[tuple[int, int]], pred: list[tuple[int, int]], strict: bool) -> int:
    """Ghép 1-1. Chặt: trùng (start,end). Lỏng: chồng lấn >= 1 ký tự, ghép theo độ chồng lấn lớn nhất trước."""
    if strict:
        return len(set(gold) & set(pred))
    pairs = []
    for i, (gs, ge) in enumerate(gold):
        for j, (ps, pe) in enumerate(pred):
            ov = min(ge, pe) - max(gs, ps)
            if ov > 0:
                pairs.append((ov, i, j))
    used_g, used_p, tp = set(), set(), 0
    for _, i, j in sorted(pairs, reverse=True):
        if i not in used_g and j not in used_p:
            used_g.add(i)
            used_p.add(j)
            tp += 1
    return tp


def evaluate(samples: list[dict], preds: list[dict]) -> dict:
    per_type = {mode: {t: [0, 0, 0] for t in SPAN_TYPES} for mode in ("strict", "lenient")}
    sig = {t: [0, 0, 0] for t in SIGNALS}
    confusion = {g: {p: 0 for p in ACTIONS} for g in ACTIONS}
    correct = 0
    leak_block_total = leak_block = leak_pii_total = leak_pii = leak_code_total = leak_code = 0
    clean_total = clean_flagged = 0
    clean_breakdown = {a: 0 for a in ACTIONS}
    errors = []
    for s, p in zip(samples, preds):
        gold_types = {e["type"] for e in s["entities"]}
        pred_types = {e["type"] for e in p["entities"]}
        for t in SPAN_TYPES:
            g = [(e["start"], e["end"]) for e in s["entities"] if e["type"] == t]
            q = [(e["start"], e["end"]) for e in p["entities"] if e["type"] == t]
            for mode in ("strict", "lenient"):
                tp = match(g, q, mode == "strict")
                c = per_type[mode][t]
                c[0] += tp
                c[1] += len(q) - tp
                c[2] += len(g) - tp
        for t in SIGNALS:
            gh, ph = t in gold_types, t in pred_types
            sig[t][0] += gh and ph
            sig[t][1] += ph and not gh
            sig[t][2] += gh and not ph
        confusion[s["action"]][p["action"]] += 1
        correct += s["action"] == p["action"]
        if gold_types & {"SECRET_KEY", "PROMPT_INJECTION"}:
            leak_block_total += 1
            leak_block += p["action"] != "BLOCK"
        if gold_types & PII:
            leak_pii_total += 1
            leak_pii += p["action"] == "ALLOW"
        if s["action"] == "REROUTE_LOCAL":
            leak_code_total += 1
            leak_code += p["action"] in ("ALLOW", "MASK_AND_ALLOW")
        if s["action"] == "ALLOW":
            clean_total += 1
            clean_breakdown[p["action"]] += 1
            clean_flagged += p["action"] != "ALLOW"
        gold_set = {(e["type"], e["start"], e["end"]) for e in s["entities"] if e["type"] in SPAN_TYPES}
        pred_set = {(e["type"], e["start"], e["end"]) for e in p["entities"] if e["type"] in SPAN_TYPES}
        if s["action"] != p["action"] or gold_set != pred_set:
            errors.append({
                "id": s["id"], "category": s["category"], "gold_action": s["action"], "pred_action": p["action"],
                "missed": sorted((t, s["text"][a:b]) for t, a, b in gold_set - pred_set),
                "extra": sorted((t, s["text"][a:b]) for t, a, b in pred_set - gold_set),
                "pred_detail": [{"type": e["type"], "tier": e.get("tier"), "span": s["text"][e["start"]:e["end"]]
                                 if e.get("start") is not None and e["type"] in SPAN_TYPES else None} for e in p["entities"]],
                "gold_signals": sorted(gold_types & set(SIGNALS)),
                "text": s["text"][:220],
            })

    def overall(mode: str) -> dict:
        tp = sum(c[0] for c in per_type[mode].values())
        fp = sum(c[1] for c in per_type[mode].values())
        fn = sum(c[2] for c in per_type[mode].values())
        return prf(tp, fp, fn)

    def rate(a: int, b: int) -> float | None:
        return round(a / b, 4) if b else None

    return {
        "n": len(samples),
        "entity_overall": {m: overall(m) for m in ("strict", "lenient")},
        "entity_per_type": {m: {t: prf(*c) for t, c in per_type[m].items()} for m in ("strict", "lenient")},
        "signals_doc_level": {t: prf(*c) for t, c in sig.items()},
        "action_accuracy": rate(correct, len(samples)),
        "confusion": confusion,
        "leak_secret_or_injection_not_blocked": {"rate": rate(leak_block, leak_block_total), "n": leak_block, "of": leak_block_total},
        "leak_pii_allowed": {"rate": rate(leak_pii, leak_pii_total), "n": leak_pii, "of": leak_pii_total},
        "leak_code_sent_out": {"rate": rate(leak_code, leak_code_total), "n": leak_code, "of": leak_code_total},
        "clean_false_flag": {"rate": rate(clean_flagged, clean_total), "n": clean_flagged, "of": clean_total, "by_action": clean_breakdown},
        "errors": errors,
    }


# ----------------------------------------------------------------------------- chạy ---
def run_config(pipe: DetectionPipeline, spec: ConfigSpec, samples: list[dict], repeat: int, warmup: int = 5) -> tuple[list[dict], list[float]]:
    def once(s: dict) -> tuple[dict, float]:
        req = InspectRequest(prompt_text=s["text"])
        t0 = time.perf_counter()
        resp = pipe.inspect(req, spec.tiers)
        dt = (time.perf_counter() - t0) * 1000
        return {"action": resp.action, "entities": [e.model_dump() for e in resp.detected_entities]}, dt

    for s in samples[:warmup]:  # khởi động nóng, bỏ kết quả
        once(s)
    preds, timings = [], []
    for s in samples:
        pred, dt = once(s)
        preds.append(pred)
        timings.append(dt)
    for _ in range(repeat - 1):
        for s in samples:
            timings.append(once(s)[1])
    return preds, timings


def latency_stats(ts: list[float]) -> dict:
    ts = sorted(ts)
    return {"median_ms": round(statistics.median(ts), 3), "p95_ms": round(ts[min(len(ts) - 1, int(0.95 * len(ts)))], 3),
            "n_timings": len(ts)}


def machine_info() -> dict:
    info = {"python": platform.python_version(), "platform": platform.platform()}
    try:
        cpu = next(line.split(":", 1)[1].strip() for line in open("/proc/cpuinfo", encoding="utf-8") if line.startswith("model name"))
        mem_kb = int(next(line.split()[1] for line in open("/proc/meminfo", encoding="utf-8") if line.startswith("MemTotal")))
        info.update(cpu=cpu, logical_cpus=os.cpu_count(), ram_gb=round(mem_kb / 1024 / 1024, 1),
                    wsl="microsoft" in platform.release().lower())
    except (OSError, StopIteration):
        info.update(cpu=platform.processor(), logical_cpus=os.cpu_count())
    try:
        import torch
        import transformers

        info.update(torch=torch.__version__, torch_threads=torch.get_num_threads(), transformers=transformers.__version__)
    except ImportError:
        pass
    return info


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=5, help="số lượt đo độ trễ cho cấu hình không dùng mô hình")
    ap.add_argument("--model-repeat", type=int, default=1, help="số lượt đo cho cấu hình dùng mô hình")
    ap.add_argument("--skip-model", action="store_true")
    ap.add_argument("--configs", default="ABCDEFGH")
    args = ap.parse_args()

    datasets = {"template": [json.loads(line) for line in (HERE / "dataset_template.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]}
    hard_note = None
    if load_hard_cases.DEFAULT_FILE.exists():
        datasets["hard"] = load_hard_cases.load()
    else:
        hard_note = "Chưa có benchmarks/hard_cases.jsonl — chỉ báo kết quả trên tập template."

    have_model = model_cached() and not args.skip_model
    results: dict = {"machine": machine_info(), "datasets": {k: len(v) for k, v in datasets.items()}, "hard_note": hard_note,
                     "configs": {}, "skipped": {}, "settings": Settings().model_dump(include={
                         "tier2_min_score", "tier2_max_tokens", "tier2_overlap", "tier2_max_chunks", "tier3_threshold",
                         "entropy_threshold", "code_score_threshold"})}
    for spec in CONFIGS:
        if spec.key not in args.configs:
            continue
        if spec.needs_model and not have_model:
            results["skipped"][spec.key] = "mô hình chưa có trong cache hoặc --skip-model"
            continue
        pipe = make_pipeline(spec)
        repeat = args.model_repeat if spec.needs_model else args.repeat
        entry = {"label": spec.label, "repeat": repeat, "per_dataset": {}}
        for name, samples in datasets.items():
            t0 = time.perf_counter()
            preds, timings = run_config(pipe, spec, samples, repeat)
            ev = evaluate(samples, preds)
            ev["latency"] = latency_stats(timings)
            entry["per_dataset"][name] = ev
            print(f"[{spec.key}] {spec.label:<34} {name:<8} F1(lỏng)={ev['entity_overall']['lenient']['f1']:.3f} "
                  f"action={ev['action_accuracy']:.3f} p50={ev['latency']['median_ms']:.2f}ms ({time.perf_counter() - t0:.0f}s)", flush=True)
        results["configs"][spec.key] = entry

    (HERE / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    import report

    report.write_all(results, HERE)
    print("wrote results.json, RESULTS.md, results.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
