"""Turn eval/results into eval/RESULTS.md, eval/results/summary.json and charts in docs/images."""

from __future__ import annotations

from common import RESULTS, ROOT, SROIE_FIELDS, load_json, save_json

LABEL = {"rules__tesseract": "Rules (Tesseract OCR)", "llm__tesseract": "LLM (Tesseract OCR)",
         "llm_validate__tesseract": "LLM + validation (Tesseract OCR)",
         "rules__reference": "Rules (reference OCR)", "llm_validate__reference": "LLM + validation (reference OCR)"}


def summarize_extraction() -> dict:
    runs = {k: load_json(RESULTS / "extraction" / f"{k}.json") for k in LABEL
            if (RESULTS / "extraction" / f"{k}.json").exists()}
    # Compare every method on the same receipts: those that all LLM runs finished (free-tier daily token
    # limits can stop a run early; partial runs are compared on the shared subset, never padded).
    llm_ids = [set(d) for k, d in runs.items() if not k.startswith("rules")]
    common = set.intersection(*llm_ids) if llm_ids else None
    out = {}
    for key, d in runs.items():
        if common is not None:
            d = {i: r for i, r in d.items() if i in common}
        n = len(d)
        acc = {f: sum(r["score"][f]["exact"] for r in d.values()) / n for f in SROIE_FIELDS}
        soft = {f: sum(r["score"][f]["soft"] for r in d.values()) / n for f in SROIE_FIELDS}
        all4 = sum(all(r["score"][f]["exact"] for f in SROIE_FIELDS) for r in d.values()) / n
        usage = [r["usage"] for r in d.values()]
        models = sorted({m for u in usage for m in u.get("models", [])})
        out[key] = {"label": LABEL[key], "docs": n, "models": models, "exact": acc, "soft": soft, "all_fields": all4,
                    "mean_exact": sum(acc.values()) / len(acc),
                    "repaired": sum(r.get("repaired", False) for r in d.values()),
                    "failed": sum("error" in r for r in d.values()),
                    "flagged": sum(bool(r["validation"]["issues"]) for r in d.values()),
                    "tokens_per_doc": sum(u["input_tokens"] + u["output_tokens"] for u in usage) / n,
                    "llm_calls_per_doc": sum(u["llm_calls"] for u in usage) / n,
                    "seconds_per_doc": sum(r["seconds"] for r in d.values()) / n}
        # how well the validator's "unverified" flags catch real errors (Tesseract runs)
        caught = missed = false_alarm = 0
        for r in d.values():
            for gold_name, field in SROIE_FIELDS.items():
                status = r["validation"]["status"].get(field)
                wrong = not r["score"][gold_name]["exact"]
                if status == "unverified" and wrong:
                    caught += 1
                elif status == "unverified" and not wrong:
                    false_alarm += 1
                elif wrong:
                    missed += 1
        out[key]["flags"] = {"caught": caught, "false_alarm": false_alarm, "missed": missed}
    return out


def summarize_qa() -> dict:
    out = {}
    if not all((RESULTS / "qa" / f"{m}.json").exists() for m in ("rag", "agent")):
        return out  # publish the comparison only when both modes ran on the same questions
    for mode in ("rag", "agent"):
        path = RESULTS / "qa" / f"{mode}.json"
        if not path.exists():
            continue
        d = list(load_json(path).values())
        row = {"questions": len(d),
               "models": sorted({m for r in d for m in r["usage"].get("models", [])})}
        for t in ("lookup", "aggregate"):
            rs = [r for r in d if r["type"] == t]
            row[t] = {"n": len(rs), "correct": sum(r["correct"] for r in rs)}
        row["all"] = sum(r["correct"] for r in d) / len(d)
        row["tokens_per_q"] = sum(r["usage"]["input_tokens"] + r["usage"]["output_tokens"] for r in d) / len(d)
        row["llm_calls_per_q"] = sum(r["usage"]["llm_calls"] for r in d) / len(d)
        row["seconds_per_q"] = sum(r["seconds"] for r in d) / len(d)
        out[mode] = row
    return out


def charts(ex: dict, qa: dict) -> list[str]:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
    except ImportError:
        return []
    img = ROOT / "docs" / "images"
    img.mkdir(parents=True, exist_ok=True)
    made = []
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "font.size": 9.5,
                         "axes.grid": True, "grid.color": "#e6e6e6", "axes.axisbelow": True})
    keys = [k for k in ("rules__tesseract", "llm__tesseract", "llm_validate__tesseract", "llm_validate__reference")
            if k in ex]
    if keys:
        colors = {"rules__tesseract": "#9a8f80", "llm__tesseract": "#c98a2c", "llm_validate__tesseract": "#2f5d8a",
                  "llm_validate__reference": "#7aa6cf"}
        fields = list(SROIE_FIELDS) + ["all four"]
        x = np.arange(len(fields))
        w = 0.8 / len(keys)
        fig, ax = plt.subplots(figsize=(8.6, 3.9))
        for i, k in enumerate(keys):
            vals = [ex[k]["exact"][f] * 100 for f in SROIE_FIELDS] + [ex[k]["all_fields"] * 100]
            bars = ax.bar(x + (i - (len(keys) - 1) / 2) * w, vals, w, color=colors[k], label=ex[k]["label"],
                          edgecolor="white", linewidth=1.2)
            for b in bars:
                ax.annotate(f"{b.get_height():.0f}", (b.get_x() + b.get_width() / 2, b.get_height()),
                            xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7.5)
        ax.set_xticks(x, fields)
        ax.set_ylim(0, 112)
        ax.set_ylabel("Exact match (%)")
        n_docs = next(iter(ex.values()))["docs"]
        ax.set_title(f"Field extraction on {n_docs} SROIE receipts (same receipts for every method)",
                     loc="left", fontweight="bold")
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncols=2, frameon=False, fontsize=8.5)
        ax.grid(axis="x", visible=False)
        fig.tight_layout()
        fig.savefig(img / "extraction_accuracy.png", dpi=160)
        plt.close(fig)
        made.append("extraction_accuracy.png")
    if qa.get("rag") and qa.get("agent"):
        fig, (a1, a2) = plt.subplots(1, 2, figsize=(8.6, 3.5), gridspec_kw={"width_ratios": [2, 1]})
        types = ["lookup", "aggregate"]
        x = np.arange(2)
        for i, (mode, color, lab) in enumerate([("rag", "#c98a2c", "One-shot RAG (top-4 documents)"),
                                                ("agent", "#2f5d8a", "SQL agent over extracted fields")]):
            vals = [100 * qa[mode][t]["correct"] / max(qa[mode][t]["n"], 1) for t in types]
            bars = a1.bar(x + (i - 0.5) * 0.38, vals, 0.38, color=color, label=lab, edgecolor="white")
            for b, t in zip(bars, types, strict=True):
                a1.annotate(f"{qa[mode][t]['correct']}/{qa[mode][t]['n']}",
                            (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 2),
                            textcoords="offset points", ha="center", fontsize=8)
        a1.set_xticks(x, ["Single-document lookups", "Questions across many documents"])
        a1.set_ylim(0, 115)
        a1.set_ylabel("Correct (%)")
        a1.set_title("Question answering accuracy", loc="left", fontweight="bold")
        a1.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncols=1, frameon=False, fontsize=8.5)
        a1.grid(axis="x", visible=False)
        toks = [qa["rag"]["tokens_per_q"], qa["agent"]["tokens_per_q"]]
        bars = a2.bar(["RAG", "Agent"], toks, color=["#c98a2c", "#2f5d8a"], width=0.55, edgecolor="white")
        for b in bars:
            a2.annotate(f"{b.get_height():,.0f}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 2),
                        textcoords="offset points", ha="center", fontsize=8)
        a2.set_title("Tokens per question", loc="left", fontweight="bold")
        a2.set_ylim(0, max(toks) * 1.25)
        a2.grid(axis="x", visible=False)
        fig.tight_layout()
        fig.savefig(img / "qa_rag_vs_agent.png", dpi=160)
        plt.close(fig)
        made.append("qa_rag_vs_agent.png")
    return made


def markdown(ex: dict, qa: dict) -> str:
    n = next(iter(ex.values()))["docs"] if ex else 0
    models = sorted({m for r in ex.values() for m in r.get("models", [])})
    out = ["# Evaluation results", "",
           f"Field extraction: {n} SROIE (ICDAR 2019) receipts, the same receipts for every method, from a fixed "
           "random subset of 100 (seed 7)" + (f"; LLM: {', '.join(models)}" if models else "") + ". Exact match after "
           "normalising case and spaces; dates compared as ISO dates, totals as numbers. "
           "Regenerate with `python eval/report.py`.", "",
           "## Field extraction", "",
           "| Method | Company | Address | Date | Total | All four | Tokens/doc | LLM calls/doc | s/doc |",
           "|---|---|---|---|---|---|---|---|---|"]
    for r in ex.values():
        e = r["exact"]
        out.append(f"| {r['label']} | {e['company']:.0%} | {e['address']:.0%} | {e['date']:.0%} | {e['total']:.0%} | "
                   f"{r['all_fields']:.0%} | {r['tokens_per_doc']:.0f} | {r['llm_calls_per_doc']:.2f} | "
                   f"{r['seconds_per_doc']:.2f} |")
    if "llm_validate__tesseract" in ex:
        f = ex["llm_validate__tesseract"]["flags"]
        out += ["", f"Validator flags (LLM + validation, Tesseract): {f['caught']} wrong fields flagged as unverified, "
                    f"{f['false_alarm']} correct fields flagged, {f['missed']} wrong fields not flagged. "
                    f"{ex['llm_validate__tesseract']['repaired']} documents went through the repair round."]
    if qa:
        qm = sorted({m for r in qa.values() for m in r.get("models", [])})
        out += ["", "## Question answering over the 100 receipts", "",
                f"27 questions with answers computed from the labels; LLM: {', '.join(qm)}.", "",
                "| Mode | Lookups | Across many documents | All | Tokens/question | LLM calls/question | s/question |",
                "|---|---|---|---|---|---|---|"]
        for mode, r in qa.items():
            out.append(f"| {'One-shot RAG' if mode == 'rag' else 'SQL agent'} | "
                       f"{r['lookup']['correct']}/{r['lookup']['n']} | "
                       f"{r['aggregate']['correct']}/{r['aggregate']['n']} "
                       f"| {r['all']:.0%} | {r['tokens_per_q']:.0f} | {r['llm_calls_per_q']:.2f} | "
                       f"{r['seconds_per_q']:.2f} |")
    return "\n".join(out) + "\n"


def main() -> None:
    import shutil

    ex, qa = summarize_extraction(), summarize_qa()
    save_json(RESULTS / "summary.json", {"extraction": ex, "qa": qa})
    static = ROOT / "src" / "docintel" / "web" / "static"
    save_json(static / "evaluation.json", {"extraction": ex, "qa": qa})
    (ROOT / "eval" / "RESULTS.md").write_text(markdown(ex, qa), encoding="utf-8")
    print(markdown(ex, qa))
    made = charts(ex, qa)
    (static / "eval").mkdir(exist_ok=True)
    for name in made:
        shutil.copy(ROOT / "docs" / "images" / name, static / "eval" / name)
    print("charts:", made)


if __name__ == "__main__":
    main()
