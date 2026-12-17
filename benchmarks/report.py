"""Dựng RESULTS.md và results.png từ results.json (chạy lại được, không cần đo lại):

    python benchmarks/report.py
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPAN_TYPES = ("VN_PERSON", "VN_ADDRESS", "ORG_NAME", "MEDICAL_INFO", "FINANCIAL_INFO", "VN_CCCD", "VN_PHONE",
              "VN_TAX_ID", "BANK_CARD", "EMAIL", "DATE_OF_BIRTH", "SECRET_KEY")
ACTIONS = ("ALLOW", "MASK_AND_ALLOW", "REROUTE_LOCAL", "BLOCK")
ACTION_SHORT = {"ALLOW": "ALLOW", "MASK_AND_ALLOW": "MASK", "REROUTE_LOCAL": "REROUTE", "BLOCK": "BLOCK"}
DATASET_TITLE = {"template": "Tập template (sinh tự động)", "hard": "Tập hard_cases (AI khác sinh, người dùng rà soát)"}

# Bảng màu (dataviz reference palette, đã chạy validate_palette.js): slot 1 xanh, slot 2 cam.
SERIES = {"template": "#257de0", "hard": "#f47230"}
INK, INK2, GRID = "#1f1f1f", "#666666", "#e7e7e7"


def pct(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


def f3(x: float) -> str:
    return f"{x:.3f}"


def ms(x: float) -> str:
    return f"{x:,.1f}" if x >= 100 else f"{x:.2f}"


def summary_table(res: dict, ds: str) -> list[str]:
    rows = [
        "| Cấu hình | P chặt | R chặt | F1 chặt | P lỏng | R lỏng | F1 lỏng | Action đúng | Key/injection lọt (không BLOCK) | PII bị ALLOW | Code gửi ra ngoài | Mẫu sạch bị chặn/che nhầm | p50 (ms) | p95 (ms) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for key, c in res["configs"].items():
        ev = c["per_dataset"].get(ds)
        if not ev:
            continue
        s, l_ = ev["entity_overall"]["strict"], ev["entity_overall"]["lenient"]
        lb, lp, lc, cf = (ev["leak_secret_or_injection_not_blocked"], ev["leak_pii_allowed"], ev["leak_code_sent_out"],
                          ev["clean_false_flag"])
        rows.append(
            f"| **{key}** {c['label']} | {f3(s['precision'])} | {f3(s['recall'])} | {f3(s['f1'])} | {f3(l_['precision'])} | "
            f"{f3(l_['recall'])} | **{f3(l_['f1'])}** | {pct(ev['action_accuracy'])} | {pct(lb['rate'])} ({lb['n']}/{lb['of']}) | "
            f"{pct(lp['rate'])} ({lp['n']}/{lp['of']}) | {pct(lc['rate'])} ({lc['n']}/{lc['of']}) | "
            f"{pct(cf['rate'])} ({cf['n']}/{cf['of']}) | {ms(ev['latency']['median_ms'])} | {ms(ev['latency']['p95_ms'])} |"
        )
    return rows


def per_type_table(res: dict, ds: str) -> list[str]:
    keys = [k for k, c in res["configs"].items() if ds in c["per_dataset"]]
    rows = ["| Type (F1 lỏng / F1 chặt) | n gold | " + " | ".join(keys) + " |", "|---|---|" + "---|" * len(keys)]
    for t in SPAN_TYPES:
        first = res["configs"][keys[0]]["per_dataset"][ds]["entity_per_type"]["lenient"][t]
        n_gold = first["tp"] + first["fn"]
        if n_gold == 0 and all(res["configs"][k]["per_dataset"][ds]["entity_per_type"]["lenient"][t]["fp"] == 0 for k in keys):
            continue
        cells = []
        for k in keys:
            pt = res["configs"][k]["per_dataset"][ds]["entity_per_type"]
            cells.append(f"{pt['lenient'][t]['f1']:.2f} / {pt['strict'][t]['f1']:.2f}")
        rows.append(f"| {t} | {n_gold} | " + " | ".join(cells) + " |")
    return rows


def signal_table(res: dict, ds: str) -> list[str]:
    rows = ["| Cấu hình | SOURCE_CODE P / R / F1 | PROMPT_INJECTION P / R / F1 |", "|---|---|---|"]
    for key, c in res["configs"].items():
        ev = c["per_dataset"].get(ds)
        if not ev:
            continue
        sc, pi = ev["signals_doc_level"]["SOURCE_CODE"], ev["signals_doc_level"]["PROMPT_INJECTION"]
        rows.append(f"| {key} | {sc['precision']:.2f} / {sc['recall']:.2f} / {sc['f1']:.2f} | "
                    f"{pi['precision']:.2f} / {pi['recall']:.2f} / {pi['f1']:.2f} |")
    return rows


def confusion(ev: dict) -> list[str]:
    rows = ["| gold \\ dự đoán | " + " | ".join(ACTION_SHORT[a] for a in ACTIONS) + " |", "|---|" + "---|" * 4]
    for g in ACTIONS:
        rows.append(f"| **{ACTION_SHORT[g]}** | " + " | ".join(str(ev["confusion"][g][p]) for p in ACTIONS) + " |")
    return rows


def key_counts_table(res: dict, ds: str) -> list[str]:
    """Chỉ số then chốt ở dạng số mẫu tuyệt đối (cho tập nhỏ, % dễ gây hiểu nhầm)."""
    rows = ["| Cấu hình | Action đúng | Key/injection bắt được (BLOCK) | PII bị ALLOW | Code bị gửi ra ngoài | "
            "Mẫu sạch bị chặn/che nhầm (MASK / REROUTE / BLOCK) |", "|---|---|---|---|---|---|"]
    for key, c in res["configs"].items():
        ev = c["per_dataset"].get(ds)
        if not ev:
            continue
        n = ev["n"]
        correct = round(ev["action_accuracy"] * n)
        lb, lp, lc, cf = (ev["leak_secret_or_injection_not_blocked"], ev["leak_pii_allowed"], ev["leak_code_sent_out"],
                          ev["clean_false_flag"])
        ba = cf["by_action"]
        rows.append(f"| **{key}** {c['label']} | {correct}/{n} | {lb['of'] - lb['n']}/{lb['of']} | {lp['n']}/{lp['of']} | "
                    f"{lc['n']}/{lc['of']} | {cf['n']}/{cf['of']} ({ba['MASK_AND_ALLOW']} / {ba['REROUTE_LOCAL']} / {ba['BLOCK']}) |")
    return rows


# Mẫu đã được xem khi THIẾT KẾ bản sửa luật (vòng sửa 2026-12-17): không phải kiểm chứng độc lập.
DESIGN_SAMPLES = {"hard": {"hard-018", "hard-019", "hard-021", "hard-054"}}


def _pred_actions(ev: dict) -> dict[str, tuple[str, str]]:
    """id -> (gold, pred) cho các mẫu SAI (mẫu không có trong errors thì pred == gold)."""
    return {e["id"]: (e["gold_action"], e["pred_action"]) for e in ev["errors"]}


def before_after_table(res: dict, before: dict, ds: str) -> list[str]:
    design = DESIGN_SAMPLES.get(ds, set())
    head = ("| Cấu hình | Action đúng | F1 lỏng | Key/injection bị BLOCK | "
            + ("Key/injection bị BLOCK, KHÔNG tính mẫu thiết kế | " if design else "")
            + "PII bị ALLOW | Code gửi ra ngoài | Mẫu sạch bị chặn/che nhầm |")
    rows = [head, "|---|" + "---|" * (head.count("|") - 2)]
    for key, c in res["configs"].items():
        ev, ev0 = c["per_dataset"].get(ds), before.get("configs", {}).get(key, {}).get("per_dataset", {}).get(ds)
        if not ev or not ev0:
            continue

        def ba(f) -> str:
            a, b = f(ev0), f(ev)
            return f"{a} → **{b}**" if a != b else f"{a} → {b}"

        def blocked_excl(e: dict) -> str:
            lb = e["leak_secret_or_injection_not_blocked"]
            leaked_design = sum(1 for i, (g, p) in _pred_actions(e).items() if i in design and g == "BLOCK" and p != "BLOCK")
            of = lb["of"] - len(design)
            return f"{of - (lb['n'] - leaked_design)}/{of}"

        n = ev["n"]
        cells = [
            ba(lambda e: f"{round(e['action_accuracy'] * n)}/{n}"),
            ba(lambda e: f3(e["entity_overall"]["lenient"]["f1"])),
            ba(lambda e: f"{e['leak_secret_or_injection_not_blocked']['of'] - e['leak_secret_or_injection_not_blocked']['n']}/"
                         f"{e['leak_secret_or_injection_not_blocked']['of']}"),
        ]
        if design:
            cells.append(ba(blocked_excl))
        cells += [
            ba(lambda e: f"{e['leak_pii_allowed']['n']}/{e['leak_pii_allowed']['of']}"),
            ba(lambda e: f"{e['leak_code_sent_out']['n']}/{e['leak_code_sent_out']['of']}"),
            ba(lambda e: f"{e['clean_false_flag']['n']}/{e['clean_false_flag']['of']}"),
        ]
        rows.append(f"| **{key}** {c['label']} | " + " | ".join(cells) + " |")
    return rows


def action_changes(res: dict, before: dict, ds: str) -> list[str]:
    """Mẫu đổi kết quả ACTION giữa trước/sau sửa, mọi cấu hình. Tách riêng mẫu sạch mới bị chặn/che nhầm."""
    design = DESIGN_SAMPLES.get(ds, set())
    fixed, broke, new_clean_flags = [], [], []
    for key, c in res["configs"].items():
        ev, ev0 = c["per_dataset"].get(ds), before.get("configs", {}).get(key, {}).get("per_dataset", {}).get(ds)
        if not ev or not ev0:
            continue
        a0, a1 = _pred_actions(ev0), _pred_actions(ev)
        texts = {e["id"]: e["text"] for e in ev0["errors"] + ev["errors"]}
        for i in sorted(set(a0) | set(a1)):
            gold = (a0.get(i) or a1.get(i))[0]
            p0, p1 = a0.get(i, (gold, gold))[1], a1.get(i, (gold, gold))[1]
            if p0 == p1:
                continue
            tag = " *(mẫu thiết kế)*" if i in design else ""
            txt = texts[i][:60].replace("\n", " ⏎ ").replace("|", "\\|")
            line = f"| {key} | {i}{tag} | {ACTION_SHORT[gold]} | {ACTION_SHORT[p0]} → {ACTION_SHORT[p1]} | {txt} |"
            if p1 == gold:
                fixed.append(line)
            else:
                broke.append(line)
                if gold == "ALLOW" and p0 == "ALLOW":
                    new_clean_flags.append(line)
    head = ["| Cấu hình | Mẫu | Gold | Trước → sau | Trích (dữ liệu giả) |", "|---|---|---|---|---|"]
    out = [f"**Mẫu sạch MỚI bị chặn/che nhầm do thay đổi:** {len(new_clean_flags)}", ""]
    out += (head + new_clean_flags) if new_clean_flags else ["(không có)"]
    out += ["", f"**Mẫu trở nên SAI action (hồi quy):** {len(broke)}", ""]
    out += (head + broke) if broke else ["(không có)"]
    out += ["", f"**Mẫu được sửa đúng action:** {len(fixed)}", ""]
    out += (head + fixed) if fixed else ["(không có)"]
    return out


def ranking_table(res: dict) -> list[str]:
    """Thứ hạng theo F1 lỏng và theo action đúng trên từng tập (hạng 1 = tốt nhất; bằng điểm thì cùng hạng)."""
    keys = [k for k, c in res["configs"].items() if "template" in c["per_dataset"] and "hard" in c["per_dataset"]]

    def ranks(metric) -> dict[str, int]:
        vals = {k: metric(res["configs"][k]["per_dataset"]) for k in keys}
        return {k: 1 + sum(v > vals[k] for v in vals.values()) for k in keys}

    f1 = {ds: ranks(lambda pd, ds=ds: pd[ds]["entity_overall"]["lenient"]["f1"]) for ds in ("template", "hard")}
    acc = {ds: ranks(lambda pd, ds=ds: pd[ds]["action_accuracy"]) for ds in ("template", "hard")}
    rows = ["| Cấu hình | F1 lỏng template (hạng) | F1 lỏng hard (hạng) | Action đúng template (hạng) | Action đúng hard (hạng) |",
            "|---|---|---|---|---|"]
    for k in keys:
        pd = res["configs"][k]["per_dataset"]
        mark = lambda a, b: f" **{'↑' if b < a else '↓'}{abs(a - b)}**" if a != b else ""  # noqa: E731
        rows.append(f"| **{k}** {res['configs'][k]['label']} | {f3(pd['template']['entity_overall']['lenient']['f1'])} ({f1['template'][k]}) | "
                    f"{f3(pd['hard']['entity_overall']['lenient']['f1'])} ({f1['hard'][k]}){mark(f1['template'][k], f1['hard'][k])} | "
                    f"{pct(pd['template']['action_accuracy'])} ({acc['template'][k]}) | "
                    f"{pct(pd['hard']['action_accuracy'])} ({acc['hard'][k]}){mark(acc['template'][k], acc['hard'][k])} |")
    return rows


def typical_errors(res: dict, ds: str, keys: list[str], limit: int | None = 15, text_len: int = 160) -> list[str]:
    """limit=None: liệt kê TẤT CẢ lỗi của từng cấu hình trong `keys`."""
    if limit is None:
        out = []
        for k in keys:
            c = res["configs"].get(k)
            if c and ds in c["per_dataset"]:
                out += typical_errors(res, ds, [k], limit=10**9, text_len=text_len)[2:]
        return typical_errors(res, ds, [], 0)[:2] + out
    seen, out = set(), []
    for k in keys:
        c = res["configs"].get(k)
        if not c or ds not in c["per_dataset"]:
            continue
        by_cat: dict[str, list] = {}
        for e in c["per_dataset"][ds]["errors"]:
            by_cat.setdefault(e["category"], []).append(e)
        # xoay vòng theo category để danh sách đa dạng
        while any(by_cat.values()) and len(out) < limit:
            for cat in list(by_cat):
                if not by_cat[cat] or len(out) >= limit:
                    continue
                e = by_cat[cat].pop(0)
                if (e["id"], k) in seen:
                    continue
                seen.add((e["id"], k))
                miss = "; ".join(f"{t}: `{v}`" for t, v in e["missed"]) or "—"
                extra = "; ".join(f"{t}: `{v}`" for t, v in e["extra"]) or "—"
                txt = e["text"].replace("\n", " ⏎ ").replace("|", "\\|")
                out.append(f"| {k} | {e['id']} ({e['category']}) | {ACTION_SHORT[e['gold_action']]} → {ACTION_SHORT[e['pred_action']]} | "
                           f"{miss.replace('|', '/')} | {extra.replace('|', '/')} | {txt[:text_len]} |")
        if len(out) >= limit:
            break
    return ["| Cấu hình | Mẫu | Action gold → dự đoán | Bỏ sót (type: span gold) | Thừa / sai span (type: span dự đoán) | Trích văn bản (dữ liệu giả) |",
            "|---|---|---|---|---|---|"] + out


def plot(res: dict, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    keys = list(res["configs"])
    labels = [f"{k}\n{res['configs'][k]['label'].replace(' (', chr(10) + '(')}" for k in keys]
    datasets = [d for d in ("template", "hard") if any(d in res["configs"][k]["per_dataset"] for k in keys)]
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8.2), dpi=150, gridspec_kw={"hspace": 0.75})
    width = 0.8 / len(datasets)
    for i, ds in enumerate(datasets):
        vals = [res["configs"][k]["per_dataset"].get(ds, {}).get("entity_overall", {}).get("lenient", {}).get("f1", 0) for k in keys]
        xs = [j + (i - (len(datasets) - 1) / 2) * width for j in range(len(keys))]
        bars = ax1.bar(xs, vals, width * 0.92, color=SERIES[ds], label=DATASET_TITLE[ds], zorder=3)
        for b, v in zip(bars, vals):
            ax1.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.2f}", ha="center", va="bottom", fontsize=8, color=INK)
    ax1.set_ylim(0, 1.08)
    ax1.set_title("F1 thực thể (khớp lỏng: đúng type + chồng lấn) theo cấu hình", loc="left", fontsize=11, color=INK)
    ax1.set_ylabel("F1", color=INK2)
    if len(datasets) > 1:
        ax1.legend(frameon=False, fontsize=9, loc="upper left")
    lat = [res["configs"][k]["per_dataset"]["template"]["latency"]["median_ms"] for k in keys]
    p95 = [res["configs"][k]["per_dataset"]["template"]["latency"]["p95_ms"] for k in keys]
    bars = ax2.bar(range(len(keys)), lat, 0.6, color=SERIES["template"], zorder=3)
    for b, v, q in zip(bars, lat, p95):
        ax2.text(b.get_x() + b.get_width() / 2, v * 1.15, f"{ms(v)} ms\n(p95 {ms(q)})", ha="center", va="bottom", fontsize=7.5, color=INK)
    ax2.set_yscale("log")
    ax2.set_ylim(min(lat) / 3, max(p95) * 8)
    ax2.set_title("Độ trễ trung vị mỗi request trên tập template (ms, thang log)", loc="left", fontsize=11, color=INK)
    ax2.set_ylabel("ms (log)", color=INK2)
    for ax in (ax1, ax2):
        ax.set_xticks(range(len(keys)))
        ax.set_xticklabels(labels, fontsize=8, color=INK2)
        ax.grid(axis="y", color=GRID, linewidth=0.6, zorder=0)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(axis="y", colors=INK2, labelsize=8, length=0)
        ax.tick_params(axis="x", length=0)
    m = res["machine"]
    fig.text(0.01, 0.005, f"Máy: {m.get('cpu', '?')}, {m.get('logical_cpus', '?')} luồng, RAM {m.get('ram_gb', '?')} GB"
             f"{', WSL' if m.get('wsl') else ''}. Dữ liệu tổng hợp — xem Giới hạn trong RESULTS.md.", fontsize=7.5, color=INK2)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def write_all(res: dict, out_dir: Path) -> None:
    meta_path = out_dir / "dataset_template.meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    m = res["machine"]
    lines = [
        "# Kết quả benchmark — VietShield Detection Engine",
        "",
        f"Sinh tự động bởi `benchmarks/run_eval.py` ngày {date.today().isoformat()}. Hình: `results.png`. Số liệu thô: `results.json`.",
        "",
        "## Máy và cách đo",
        "",
        f"- **Máy:** {m.get('cpu', '?')}, {m.get('logical_cpus', '?')} luồng logic, RAM {m.get('ram_gb', '?')} GB"
        f"{' (WSL2)' if m.get('wsl') else ''}; Python {m.get('python')}; torch {m.get('torch', '—')} "
        f"({m.get('torch_threads', '—')} luồng), transformers {m.get('transformers', '—')}. Chạy CPU, không GPU.",
        "- **Độ trễ:** thời gian `DetectionPipeline.inspect` (đồng bộ, không qua HTTP) cho mỗi mẫu. Khởi động nóng 5 mẫu (bỏ kết quả), "
        "rồi đo " + ", ".join(f"{k}: {c['repeat']} lượt" for k, c in res["configs"].items()) + " trên toàn bộ tập. "
        "Cấu hình model không tính thời gian nạp mô hình.",
        f"- **Tham số:** {json.dumps(res.get('settings', {}), ensure_ascii=False)}",
        "- **Khớp chặt:** dự đoán đúng type VÀ đúng (start, end). **Khớp lỏng:** đúng type và chồng lấn ≥ 1 ký tự; ghép 1-1 tham lam "
        "theo độ chồng lấn lớn nhất. P = TP/(TP+FP), R = TP/(TP+FN), F1 = 2PR/(P+R), cộng dồn (micro) trên các type có span "
        "(mọi type trừ SOURCE_CODE, PROMPT_INJECTION).",
        "- **SOURCE_CODE / PROMPT_INJECTION** là tín hiệu cấp văn bản: đánh giá theo MẪU (có/không), không theo span.",
        "- **Key/injection lọt:** mẫu gold có SECRET_KEY hoặc PROMPT_INJECTION mà dự đoán khác BLOCK. **PII bị ALLOW:** mẫu gold có "
        "PII mà dự đoán ALLOW. **Code gửi ra ngoài:** mẫu gold REROUTE_LOCAL mà dự đoán ALLOW hoặc MASK (code đi ra dịch vụ ngoài). "
        "**Chặn/che nhầm:** mẫu gold ALLOW mà dự đoán khác ALLOW.",
        "- Action gold suy ra từ nhãn entity theo chính sách dự án (mode `reversible_mask`).",
        "",
        "## Dữ liệu",
        "",
        f"- **Template:** {res['datasets'].get('template', 0)} mẫu, seed {meta.get('seed', '?')}; theo action: "
        f"{json.dumps(meta.get('by_action', {}), ensure_ascii=False)}; theo nhóm: {json.dumps(meta.get('by_category', {}), ensure_ascii=False)}.",
    ]
    ind = meta.get("independence", {})
    if ind and "error" not in ind:
        lines.append(
            f"- **Độc lập với heuristic lite (đo, không chọn lọc):** {ind['person_surname_in_lite_list']}/{ind['person_total']} tên người có họ "
            f"nằm trong danh sách họ của lite; {ind['org_prefix_in_lite_list']}/{ind['org_total']} tổ chức bắt đầu bằng tiền tố lite biết; "
            f"{ind['medical_matched_by_lite_lexicon_or_dosage']}/{ind['medical_total']} cụm y tế khớp từ điển/liều thuốc của lite. "
            f"Họ dùng trong benchmark mà lite không có: {', '.join(ind['bench_surnames_not_in_lite'])}."
        )
    if "hard" in res["datasets"]:
        lines.append(
            f"- **Hard cases:** {res['datasets']['hard']} mẫu (`hard_cases.jsonl`). **Nguồn gốc:** do một phiên AI KHÁC sinh "
            "(60 mẫu, theo đặc tả của người dùng: 25 dương tính khó bắt, 25 âm tính dễ báo nhầm, 10 hỗn hợp/biên), sau đó người dùng "
            "rà soát lại. Phiên AI đó không đọc luật phát hiện, nhưng vẫn là dữ liệu tổng hợp chứ không phải dữ liệu thật. Chi tiết các "
            "mẫu bị loại/chỉnh ở mục hard_cases bên dưới. Tín hiệu PROMPT_INJECTION/SOURCE_CODE được suy ra từ action "
            "(`load_hard_cases.infer_signals`), vì quy ước gắn nhãn của tập này không liệt kê entity cho injection/code."
        )
    else:
        lines.append(f"- **Hard cases:** {res['hard_note']}")
    if res.get("skipped"):
        lines.append(f"- **Bỏ qua:** {json.dumps(res['skipped'], ensure_ascii=False)}")
    lines.append("")

    for ds in ("template", "hard"):
        if ds not in res["datasets"]:
            continue
        lines += [f"## {DATASET_TITLE[ds]}", "", "### Tổng quan", ""] + summary_table(res, ds)
        if ds == "hard":
            n = res["datasets"]["hard"]
            lines += ["", "### Chỉ số then chốt (số mẫu tuyệt đối)", "",
                      f"**n = {n} mẫu, rất nhỏ:** mỗi mẫu là {100 / n:.1f} điểm % action đúng; với các chỉ số đếm trên vài mẫu "
                      "(key/injection, code) một mẫu là hàng chục điểm %. **Chênh lệch dưới ~2–3 mẫu giữa hai cấu hình "
                      "không đáng kể**, đừng diễn giải thành hơn/kém.", ""] + key_counts_table(res, ds)
        lines += ["", "### Tín hiệu cấp văn bản (theo mẫu)", ""] + signal_table(res, ds)
        lines += ["", "### F1 theo type (lỏng / chặt)", ""] + per_type_table(res, ds)
        lines += ["", "### Ma trận nhầm lẫn action", ""]
        for k in ("E", "F", "G", "H"):
            c = res["configs"].get(k)
            if c and ds in c["per_dataset"]:
                lines += [f"**{k} — {c['label']}**", ""] + confusion(c["per_dataset"][ds]) + [""]
        if ds == "hard":
            lines += ["### Toàn bộ mẫu sai của cấu hình F và H (tự trích)", "",
                      "Mẫu sai = action sai HOẶC tập span (type, start, end) khác gold. Nguyên nhân: xem mục phân tích hard_cases bên dưới.", ""]
            lines += typical_errors(res, ds, ["F", "H"], limit=None, text_len=60) + [""]
        else:
            lines += ["### Lỗi tiêu biểu (tự trích, cấu hình F và G)", ""] + typical_errors(res, ds, ["F", "G"]) + [""]

    before_path = out_dir / "results_before_fix.json"
    if before_path.exists():
        before = json.loads(before_path.read_text(encoding="utf-8"))
        lines += ["## Trước sửa → sau sửa luật", "",
                  "\"Trước sửa\" = `results_before_fix.json` (lượt 2026-12-17, trước vòng sửa luật). \"Sau sửa\" = lượt chạy này. "
                  "In đậm = có thay đổi.", "",
                  "**Mẫu dùng để thiết kế:** 4 mẫu injection của hard_cases (" + ", ".join(sorted(DESIGN_SAMPLES["hard"])) + ") đã được "
                  "xem khi thiết kế luật Tầng 3 mới, nên việc chúng chuyển sang BLOCK **không phải kiểm chứng độc lập**. Cột "
                  "\"KHÔNG tính mẫu thiết kế\" bỏ 4 mẫu này; phần còn lại của cột chỉ gồm 6 mẫu SECRET_KEY, nên hard_cases hiện "
                  "**không còn mẫu injection độc lập nào** để kiểm chứng Tầng 3. Bằng chứng độc lập cho Tầng 3 chỉ có: (1) test mới viết "
                  "bằng câu chưa có trong dữ liệu, (2) không có mẫu sạch nào mới bị chặn (bảng dưới), (3) tập template (22 injection, "
                  "trước sửa đã bắt đủ).", "",
                  "**Dữ liệu cũng đổi giữa hai lượt:** 2 số thẻ gold trong hard_cases (hard-014, hard-051) được thay bằng số qua Luhn "
                  "(bản cũ là số bịa không qua Luhn). Thay đổi ở BANK_CARD / \"PII bị ALLOW\" của 2 mẫu này là do **sửa dữ liệu**, không "
                  "do sửa luật. Tập template không đổi.", ""]
        for ds in ("template", "hard"):
            if ds in res["datasets"]:
                lines += [f"### {DATASET_TITLE[ds]}", ""] + before_after_table(res, before, ds) + [""]
                lines += [f"#### Mẫu đổi kết quả action — {ds}", ""] + action_changes(res, before, ds) + [""]

    if "hard" in res["datasets"]:
        lines += ["## So sánh thứ hạng: template ↔ hard_cases", "",
                  "Hạng 1 = tốt nhất; bằng điểm thì cùng hạng. ↑/↓ là số bậc đổi trên hard_cases so với template.", ""]
        lines += ranking_table(res) + [""]

    for name in ("ANALYSIS_NOTES.md", "ANALYSIS_NOTES_HARD.md"):
        notes = out_dir / name
        if notes.exists():
            lines += [notes.read_text(encoding="utf-8").strip(), ""]
    lines += [
        "## Giới hạn",
        "",
        "- **Dữ liệu tổng hợp**, sinh từ template do chính nhóm phát triển viết; chưa kiểm chứng trên dữ liệu doanh nghiệp thật. "
        "Văn bản thật đa dạng hơn nhiều (viết tắt, sai chính tả, định dạng bảng, OCR...).",
        "- **Kích thước mẫu nhỏ** (vài trăm mẫu; một số type chỉ vài chục span): khoảng tin cậy rộng, chênh lệch vài điểm % giữa "
        "các cấu hình có thể không có ý nghĩa thống kê.",
        "- Template được viết SAU khi đã có luật phát hiện, bởi cùng người viết luật → có nguy cơ thiên lệch (vô thức viết câu mà luật "
        "bắt được). Đã giảm bằng từ vựng độc lập và các mẫu ngoài từ điển (đo ở mục Dữ liệu), nhưng không loại bỏ hoàn toàn.",
        "- Luật Tầng 3 và Tầng 1 từng được tinh chỉnh dựa trên **bộ unit test của chính nó** → con số trong unit test KHÔNG được dùng làm "
        "số liệu; chỉ dùng số liệu trong file này, đặc biệt tập hard_cases (không do người viết luật soạn).",
        "- **hard_cases do một phiên AI khác sinh**, người dùng rà soát. Nó độc lập với người viết luật hơn tập template, nhưng có thể "
        "mang thiên lệch riêng của mô hình sinh (văn phong, kiểu tên, độ \"khó\" theo cảm nhận của AI). n = 58 nên khoảng tin cậy rất rộng.",
        "- Quy ước span gold (vd ORG_NAME gồm cả \"Công ty TNHH\", VN_PERSON không gồm \"ông/bà\") ảnh hưởng mạnh tới khớp chặt; vì vậy báo cả khớp lỏng.",
        "- Độ trễ đo trong tiến trình (không gồm HTTP, JSON, gateway) trên một laptop qua WSL2; máy chủ thật sẽ khác.",
        "- Mô hình NER dùng ngưỡng điểm mặc định 0.6, KHÔNG tinh chỉnh trên tập này.",
        "",
    ]
    (out_dir / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")
    plot(res, out_dir / "results.png")


if __name__ == "__main__":
    write_all(json.loads((HERE / "results.json").read_text(encoding="utf-8")), HERE)
    print("wrote RESULTS.md, results.png")
