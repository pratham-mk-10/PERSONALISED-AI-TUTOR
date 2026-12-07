"""Measure the descriptive-answer grader (smart gate + LLM + severity caps)
against a hand-labelled gold set.

Run from the repo root:
    python backend/evals/eval_descriptive_llm.py

Writes:
    backend/evals/reports/descriptive_llm_report.md
    backend/evals/reports/descriptive_llm_report.json
"""
import json
import re
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env", override=False)

from assesment_agent.descriptive_evaluator import DescriptiveEvaluator  # noqa: E402

GOLD_PATH = HERE / "data" / "descriptive_gold.json"
REPORT_MD = HERE / "reports" / "descriptive_llm_report.md"
REPORT_JSON = HERE / "reports" / "descriptive_llm_report.json"
CATALOGUE_PATH = ROOT / "shared" / "misconception_tags.json"
EVALUATOR_SRC = BACKEND / "assesment_agent" / "descriptive_evaluator.py"

REPEATS = 3  # LLM-graded answers are run this many times to check consistency
TOPICS = {"spherical_mirrors", "plane_mirror", "general"}

QUESTION = "Why does a concave mirror form a real image but a convex mirror forms a virtual one?"
RUBRIC = [
    "Concave mirrors physically converge light rays to a point in front of the mirror.",
    "Real images are formed when rays actually intersect.",
    "Convex mirrors diverge light rays.",
    "Virtual images are formed when rays only appear to intersect behind the mirror.",
]
KEYWORDS = ["concave", "convex", "real", "virtual", "converge", "diverge", "mirror", "ray"]

GATE_FAIL_TRACE = "Stage 1 Smart Gate check failed."
FALLBACK_TRACE = "Reliability layer double failure fallback."

# Tags the cap code can score: every catalogue tag that has a severity, plus legacy names.
_catalogue = json.loads(CATALOGUE_PATH.read_text(encoding="utf8"))
SEVERITY_NAMES = {t.upper() for t, v in _catalogue.items() if v.get("severity")}
SEVERITY_NAMES |= set(re.findall(r'"([A-Z_]+)": "(?:HIGH|MEDIUM|LOW)"', EVALUATOR_SRC.read_text(encoding="utf8")))


def pct(num, den):
    return "n/a" if den == 0 else f"{100.0 * num / den:.1f}% ({num}/{den})"


def classify_run(out):
    trace = out.get("reasoning_trace") or [""]
    if trace[0] == GATE_FAIL_TRACE:
        return "gate_fail"
    if trace[0] == FALLBACK_TRACE:
        return "fallback"
    return "llm"


def main():
    catalogue = json.loads(CATALOGUE_PATH.read_text(encoding="utf8"))
    allowed = [k for k, v in catalogue.items() if v.get("topic_key") in TOPICS]
    gold = json.loads(GOLD_PATH.read_text(encoding="utf8"))

    evaluator = DescriptiveEvaluator()
    results = []
    llm_latencies = []

    for item in gold:
        reps = REPEATS if item["gold_gate"] else 1
        runs = []
        for _ in range(reps):
            t0 = time.time()
            out = evaluator.evaluate_answer(
                "eval_student", 1, QUESTION, item["answer"], RUBRIC, allowed, KEYWORDS
            )
            dt = time.time() - t0
            kind = classify_run(out)
            if kind == "llm":
                llm_latencies.append(dt)
            runs.append({
                "kind": kind,
                "tag": out.get("misconception_tag"),
                "understanding": out["scores"]["understanding"],
                "completeness": out["scores"]["completeness"],
                "feedback": out["feedback"],
            })
            print(f"{item['id']:>4} run{len(runs)} {kind:<10} tag={runs[-1]['tag']} und={runs[-1]['understanding']}", flush=True)
        results.append({**item, "runs": runs})

    # ---------- metrics ----------
    m = {}

    # 1. Smart gate (deterministic, no LLM): predicted fail vs gold fail
    gate_ok = sum(
        (r["runs"][0]["kind"] == "gate_fail") == (not r["gold_gate"]) for r in results
    )
    m["gate_accuracy"] = pct(gate_ok, len(results))

    gate_passing = [r for r in results if r["gold_gate"]]
    all_runs = [(r, run) for r in gate_passing for run in r["runs"]]
    llm_runs = [(r, run) for r, run in all_runs if run["kind"] == "llm"]
    m["llm_fallback_rate"] = pct(sum(run["kind"] == "fallback" for _, run in all_runs), len(all_runs))
    m["gate_passed_but_blocked_by_gate_on_rerun"] = pct(
        sum(run["kind"] == "gate_fail" for _, run in all_runs), len(all_runs)
    )

    # 2. Correct vs incorrect (tag null vs tag present), scored items only
    scored_correct = [(r, run) for r, run in llm_runs if r["category"] == "correct"]
    scored_wrong = [(r, run) for r, run in llm_runs if r["category"] == "wrong"]
    m["specificity_correct_left_untagged"] = pct(
        sum(run["tag"] is None for _, run in scored_correct), len(scored_correct)
    )
    m["sensitivity_wrong_tagged"] = pct(
        sum(run["tag"] is not None for _, run in scored_wrong), len(scored_wrong)
    )

    # 3. Exact tag match on wrong answers
    m["tag_exact_match_on_wrong"] = pct(
        sum(run["tag"] == r["gold_tag"] for r, run in scored_wrong), len(scored_wrong)
    )
    m["tag_in_allowed_list"] = pct(
        sum(run["tag"] in allowed for _, run in llm_runs if run["tag"] is not None),
        sum(run["tag"] is not None for _, run in llm_runs),
    )

    # 4. Understanding score vs gold (items with a gold score, LLM runs only)
    scored_und = [(r, run) for r, run in llm_runs if r["gold_understanding"] is not None]
    errs = [abs(run["understanding"] - r["gold_understanding"]) for r, run in scored_und]
    m["understanding_mae"] = f"{statistics.mean(errs):.2f} points" if errs else "n/a"
    m["understanding_within_2"] = pct(sum(e <= 2 for e in errs), len(errs))

    # 5. Consistency at temperature 0 (same answer, repeated runs)
    consistent_items = 0
    multi_run_items = 0
    for r in gate_passing:
        llm = [run for run in r["runs"] if run["kind"] == "llm"]
        if len(llm) == REPEATS:
            multi_run_items += 1
            if len({(run["tag"], run["understanding"]) for run in llm}) == 1:
                consistent_items += 1
    m["consistency_all_runs_identical"] = pct(consistent_items, multi_run_items)

    # 6. Severity caps: are returned tags even covered by the cap code?
    returned_tags = [run["tag"] for _, run in llm_runs if run["tag"] is not None]
    m["tags_covered_by_severity_caps"] = pct(
        sum(t.upper() in SEVERITY_NAMES for t in returned_tags), len(returned_tags)
    )

    m["mean_llm_latency_s"] = f"{statistics.mean(llm_latencies):.1f}" if llm_latencies else "n/a"

    # ---------- write reports ----------
    REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps({"metrics": m, "results": results}, indent=2, ensure_ascii=False), encoding="utf8")

    lines = ["# Descriptive Grader: Measured Results", "", "## Metrics", "", "| Metric | Result |", "|---|---|"]
    for k, v in m.items():
        lines.append(f"| {k} | {v} |")
    lines += ["", "## Per-item results (run 1 shown; LLM items run 3 times)", "",
              "| ID | Category | Gold tag | Gold und | Pred tag (run 1) | Pred und (run 1) | Kinds across runs |",
              "|---|---|---|---|---|---|---|"]
    for r in results:
        run1 = r["runs"][0]
        kinds = ", ".join(run["kind"] for run in r["runs"])
        lines.append(
            f"| {r['id']} | {r['category']} | {r['gold_tag']} | {r['gold_understanding']} | "
            f"{run1['tag']} | {run1['understanding']} | {kinds} |"
        )
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf8")

    print("\n".join(lines))
    print(f"\nWrote {REPORT_MD}")


if __name__ == "__main__":
    main()
