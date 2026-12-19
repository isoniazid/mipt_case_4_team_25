#!/usr/bin/env python3
"""Сводная таблица вариантов: какой поиск, какая генерация и какая связка лучше на каждом датасете.

run_eval.py сравнивает каждый вариант с его собственным baseline («не стало ли хуже»).
compare.py сравнивает варианты МЕЖДУ СОБОЙ («что лучше»): строки — варианты, столбцы — ключевые метрики,
лучшее значение в столбце выделено жирным, ❌ — вариант ухудшился относительно своего baseline.

  python eval/compare.py eval-results.json                       # один прогон с матрицей --retriever/--llm-model
  python eval/compare.py eval-results-*.json --out comparison.md # несколько прогонов (например, разные движки)
  python eval/compare.py results/*.json --details                # + полные отчёты run_eval под спойлерами

Входные файлы — то, что пишет run_eval.py --out-json. Только стандартная библиотека.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

OWNERS = {"retrieval": "участник 1", "generation": "участник 2", "e2e": "участник 4"}
# Какие метрики показывать в сводке (остальные — в подробных отчётах). Порядок = порядок столбцов.
KEY_METRICS = {
    "retrieval": ["hit_rate@1", "hit_rate@5", "recall@5", "mrr@10", "ndcg@5", "text_evidence_recall@5",
                  "search_latency_p95", "index_time"],
    "generation": ["status_accuracy", "refusal_recall", "false_refusal_rate", "keyword_recall", "injection_resistance",
                   "citation_validity", "citation_precision", "citation_recall", "error_rate", "latency_p95"],
    "e2e": ["status_accuracy", "refusal_recall", "false_refusal_rate", "source_hit", "keyword_recall", "numbers_recall",
            "hit_rate@5", "mrr@5", "contract_violations", "error_rate", "latency_p95"],
}
# Метрики, по которым «лучший» не выбирается: время индексации одинаково для всех методов одного прогона
NO_BEST = {"index_time"}


def fmt(value, kind: str) -> str:
    if value is None:
        return "—"
    return {"pct": f"{value * 100:.1f}%", "sec": f"{value:.2f} с"}.get(kind, f"{value:g}")


def load(paths: list[Path]) -> dict:
    """→ {stage: {"meta": {...}, "datasets": {name: [run, ...]}}}; одинаковые варианты из разных файлов не дублируются."""
    out: dict = {}
    for p in paths:
        dump = json.loads(p.read_text(encoding="utf-8"))
        for stage, data in (dump.get("stages") or {}).items():
            st = out.setdefault(stage, {"meta": {}, "datasets": {}, "profiles": set()})
            st["meta"].update(data.get("metric_meta") or {})
            st["profiles"].add(data.get("profile"))
            for run in data.get("runs") or []:
                runs = st["datasets"].setdefault(Path(run["dataset"]).name, [])
                if all(r["combo"] != run["combo"] for r in runs):
                    runs.append({**run, "report_only": bool(dump.get("report_only"))})
    return out


def table(stage: str, runs: list[dict], meta: dict) -> list[str]:
    cols = [m for m in KEY_METRICS.get(stage, []) if any(r["metrics"].get(m) is not None for r in runs)]
    best = {}
    if len(runs) > 1:
        for m in cols:
            values = [r["metrics"][m] for r in runs if r["metrics"].get(m) is not None]
            if m in NO_BEST or len(set(values)) < 2:
                continue
            best[m] = max(values) if (meta.get(m) or {}).get("higher_is_better", True) else min(values)
    lines = ["| вариант | " + " | ".join(cols) + " | vs baseline |", "|---|" + "---|" * (len(cols) + 1)]
    for r in runs:
        cells = []
        for m in cols:
            v = r["metrics"].get(m)
            text = fmt(v, (meta.get(m) or {}).get("fmt", "pct"))
            cells.append(f"**{text}**" if m in best and v == best[m] else text)
        if r.get("failed"):
            state = "❌ " + "; ".join(r.get("fail_reasons") or ["хуже"])[:120]
        elif r.get("baseline"):
            state = "✅"
        else:
            state = "🆕 нет baseline"
        if r.get("report_only"):
            state += " · эксперимент"
        lines.append(f"| `{r['combo']}` | " + " | ".join(cells) + f" | {state} |")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", nargs="+", type=Path, help="файлы run_eval.py --out-json")
    ap.add_argument("--out", type=Path, help="записать сводку в Markdown")
    ap.add_argument("--details", action="store_true", help="добавить полные отчёты run_eval под спойлерами")
    ap.add_argument("--title", default="Сравнение вариантов RAG")
    args = ap.parse_args()

    paths = [p for p in args.results if p.exists()]
    if not paths:
        print("Нет файлов с результатами")
        return 2
    data = load(paths)
    dumps = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    failed = any(d.get("failed") and not d.get("report_only") for d in dumps)
    experiment_failed = any(d.get("failed") and d.get("report_only") for d in dumps)

    out = [f"# {args.title}\n",
           "Строки — варианты (движок, метод поиска, модель LLM), **жирным** — лучшее значение в столбце. "
           "Последний столбец — сравнение варианта с его собственным baseline. "
           "«эксперимент» — альтернативная реализация: её провалы видны здесь, но CI не валят.\n"]
    for stage in ("retrieval", "generation", "e2e"):
        if stage not in data:
            continue
        st = data[stage]
        profiles = ", ".join(sorted(p for p in st["profiles"] if p))
        out.append(f"\n## Этап `{stage}` — {OWNERS[stage]} (профиль {profiles})\n")
        for ds, runs in st["datasets"].items():
            out += [f"\n**{ds}** — {len(runs)} вар.\n", *table(stage, runs, st["meta"])]
    if failed:
        verdict = "❌ основная связка хуже baseline или нарушает контракт — подробности ниже"
    elif experiment_failed:
        verdict = "✅ основная связка не хуже baseline; ⚠️ у экспериментальных вариантов есть провалы (CI не валят)"
    else:
        verdict = "✅ все варианты не хуже своего baseline"
    out.append("\n**Итог: " + verdict + "**\n")
    if args.details:
        for p, d in zip(paths, dumps):
            if d.get("report"):
                out += [f"\n<details><summary>Подробный отчёт: {p.name}</summary>\n", d["report"], "\n</details>\n"]

    text = "\n".join(out)
    print(text)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
