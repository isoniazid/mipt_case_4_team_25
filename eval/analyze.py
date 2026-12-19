#!/usr/bin/env python3
"""Разбор прогонов run_eval.py для отчёта (участник 4). Только стандартная библиотека.

Вход — файлы `--out-json` из run_eval.py (этап e2e).

  python eval/analyze.py errors  results.json [--limit 10] [--out errors.md]
      Классифицирует каждый неудачный ответ по причине (не нашли документ / нашли, но система отказалась /
      сослалась не на тот документ / ответ неполный / ответ вместо отказа / технический сбой)
      и печатает сводку + N характерных примеров для отчёта.

  python eval/analyze.py compare baseline.json final.json [...] [--labels "BM25,E5"] [--out compare.md]
      Сводная таблица: строки — метрики, столбцы — прогоны (датасет · комбинация · профиль).
      Так получается «baseline против итогового решения» и матрица «поиск × LLM».

  python eval/analyze.py judge results.json [--model M] [--report judge.md]
      LLM-судья по шкале экспертов: оценка ответа 0/1/2 относительно reference_answer
      и подтверждается ли ответ фрагментами из sources. Ключ — LLM_BASE_URL / LLM_API_KEY /
      LLM_MODEL (или LLM_JUDGE_MODEL) из окружения или .env в корне репозитория.
      Пишет <файл>.judged.json с метриками judge_score / judge_supported — его можно отдать в compare.
      Судья — приближение, а не замена экспертной оценки: годится для сравнения вариантов между собой.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from evalkit import normalize  # noqa: E402
from suites.e2e.reference import numbers  # noqa: E402

K = 5

# Причина → (описание для отчёта, чей этап чинить)
CAUSES = {
    "technical": ("технический сбой (status=error / HTTP не 200)", "участник 3 + автор сервиса"),
    "retrieval_miss": ("нужный документ не найден в top-5", "участник 1 (поиск)"),
    "refused_found": ("документ найден, но система отказалась отвечать", "участник 2 (генерация, порог отказа)"),
    "external_unused": ("вопрос на внешний источник, но он не сработал", "участник 3 (внешний адаптер)"),
    "wrong_source": ("ответ дан, но в sources нет нужного документа", "участник 2 (цитаты) / участник 1 (ранжирование)"),
    "incomplete": ("ответ по нужному документу, но без ключевых фактов", "участник 2 (промпт, контекст)"),
    "answered_instead_of_refusal": ("ответ вместо отказа на вопрос без ответа в базе", "участник 2 (механизм отказа)"),
}


# ------------------------------------------------------------------ загрузка

def load_runs(path: Path) -> list[dict]:
    """→ список прогонов этапа e2e: {dataset, combo, profile, metrics, records}."""
    dump = json.loads(path.read_text(encoding="utf-8"))
    stage = (dump.get("stages") or {}).get("e2e")
    if not stage:
        raise SystemExit(f"{path}: нет этапа e2e (запускайте run_eval.py --stage e2e --out-json ...)")
    return [{**run, "profile": stage.get("profile")} for run in stage.get("runs", [])]


def local_top(resp: dict, k: int = K) -> list[str]:
    out: list[str] = []
    for x in sorted(resp.get("retrieved") or [], key=lambda x: x.get("rank", 0)):
        if x.get("source_type") == "local" and x.get("doc_id") not in out:
            out.append(x.get("doc_id"))
    return out[:k]


# ------------------------------------------------------------------ errors

def classify(rec: dict) -> tuple[str | None, list[str]]:
    """→ (причина или None, если ответ без замечаний; детали)."""
    item, resp = rec.get("item") or {}, rec.get("response") or {}
    if rec.get("http_status") != 200 or not resp or resp.get("status") == "error":
        return "technical", [str(resp.get("error_message") or rec.get("error") or f"HTTP {rec.get('http_status')}")]
    status = resp.get("status")
    if item.get("expected_status") == "insufficient_evidence":
        return ("answered_instead_of_refusal", []) if status == "answered" else (None, [])

    expected = set(item.get("expected_doc_ids") or [])
    top = local_top(resp)
    if expected and not expected & set(top):
        return "retrieval_miss", [f"ждали {sorted(expected)}, top-5: {top}"]
    if status == "insufficient_evidence":
        pos = min(top.index(d) for d in expected & set(top)) + 1 if expected else "—"
        return "refused_found", [f"нужный документ на месте {pos} в retrieved"]
    if item.get("category") == "external_source" and (resp.get("external_source") or {}).get("status") != "ok":
        return "external_unused", [f"external_source={resp.get('external_source')}"]
    sources = {s.get("doc_id") for s in resp.get("sources") or []}
    if expected and not expected & sources:
        return "wrong_source", [f"sources: {sorted(map(str, sources))}"]
    answer = normalize(resp.get("answer", ""))
    lost = [kw for kw in item.get("answer_must_contain") or [] if normalize(kw) not in answer]
    if item.get("reference_answer"):
        lost += sorted(numbers(item["reference_answer"]) - numbers(resp.get("answer", "")))
    if lost:
        return "incomplete", [f"нет в ответе: {lost}"]
    return None, []


def cmd_errors(args) -> int:
    lines = ["# Разбор ошибок\n"]
    for path in args.files:
        for run in load_runs(path):
            recs = run["records"]
            bad = []
            for rec in recs:
                cause, det = classify(rec)
                if cause:
                    bad.append((rec, cause, det))
            counts = Counter(cause for _, cause, _ in bad)
            lines.append(f"\n## {Path(run['dataset']).name} · {run['combo']} · {run['profile']}\n")
            lines.append(f"Вопросов: {len(recs)}, без замечаний: {len(recs) - len(bad)}, с замечаниями: {len(bad)}\n")
            if counts:
                lines += ["| причина | вопросов | кто чинит |", "|---|---|---|"]
                lines += [f"| {CAUSES[c][0]} | {n} | {CAUSES[c][1]} |" for c, n in counts.most_common()]
            # характерные примеры: сначала по одному на каждую причину, потом остальные по порядку
            firsts = {}
            for x in bad:
                firsts.setdefault(x[1], x)
            picked = list(firsts.values()) + [x for x in bad if x not in firsts.values()]
            for i, (rec, cause, det) in enumerate(picked[:args.limit], 1):
                item, resp = rec["item"], rec.get("response") or {}
                lines.append(f"\n### {i}. {item.get('id')} — {CAUSES[cause][0]}\n")
                lines.append(f"- **Вопрос** ({item.get('category', '—')}, {item.get('mode', 'local_only')}): {item.get('question')}")
                lines.append(f"- **Ожидали**: статус `{item.get('expected_status')}`, документы `{item.get('expected_doc_ids')}`")
                lines.append(f"- **Получили**: статус `{resp.get('status')}`, top-5 `{local_top(resp)}`, "
                             f"sources `{[s.get('doc_id') for s in resp.get('sources') or []]}`")
                if resp.get("answer"):
                    lines.append(f"- **Ответ**: {' '.join(resp['answer'].split())[:400]}")
                if item.get("reference_answer"):
                    lines.append(f"- **Эталон**: {item['reference_answer'][:400]}")
                lines.append(f"- **Детали**: {'; '.join(det) or '—'}. Чинит: {CAUSES[cause][1]}")
    return emit(lines, args.out)


# ------------------------------------------------------------------ compare

DEFAULT_METRICS = ["hit_rate@5", "recall@5", "mrr@5", "status_accuracy", "refusal_recall", "false_refusal_rate",
                   "source_hit", "keyword_recall", "numbers_recall", "content_recall", "evidence_recall",
                   "judge_score", "judge_supported", "contract_violations", "error_rate",
                   "latency_p50", "latency_p95", "latency_max"]
LOWER_IS_BETTER = {"false_refusal_rate", "contract_violations", "error_rate", "latency_p50", "latency_p95", "latency_max"}


def fmt(name: str, v) -> str:
    if v is None:
        return "—"
    if name.startswith("latency"):
        return f"{v:.2f} с"
    if name == "judge_score":
        return f"{v:.2f} / 2"
    if name == "contract_violations":
        return f"{v:g}"
    return f"{v * 100:.1f}%"


def cmd_compare(args) -> int:
    runs = [run for path in args.files for run in load_runs(path)]
    if not runs:
        raise SystemExit("нет прогонов")
    names = [n.strip() for n in args.metrics.split(",")] if args.metrics else DEFAULT_METRICS
    names = [n for n in names if any(n in r["metrics"] for r in runs)]
    labels = [x.strip() for x in args.labels.split(",")] if args.labels else [
        f"{Path(r['dataset']).stem} · {r['combo']} · {r['profile']}" for r in runs]
    if len(labels) != len(runs):
        raise SystemExit(f"подписей {len(labels)}, а прогонов {len(runs)}")
    lines = ["# Сравнение прогонов\n", "| метрика | " + " | ".join(labels) + " |", "|---|" + "---|" * len(runs)]
    for n in names:
        vals = [r["metrics"].get(n) for r in runs]
        present = [v for v in vals if v is not None]
        best = (min(present) if n in LOWER_IS_BETTER else max(present)) if len(set(present)) > 1 else None
        cells = [f"**{fmt(n, v)}**" if best is not None and v == best else fmt(n, v) for v in vals]
        lines.append(f"| {n} | " + " | ".join(cells) + " |")
    lines.append("\nВопросов: " + ", ".join(f"{lab} — {len(r['records'])}" for lab, r in zip(labels, runs)) + ".")
    lines.append("Жирным — лучшее значение в строке (для latency, error_rate, contract_violations, "
                 "false_refusal_rate лучше меньше).")
    return emit(lines, args.out)


# ------------------------------------------------------------------ judge

JUDGE_PROMPT = """Ты — эксперт, проверяющий ответы RAG-системы по корпоративным документам.
Оцени ответ системы по шкале экспертов:
2 — ответ верный и полный: все ключевые факты эталона есть, противоречий с эталоном нет;
1 — частично верный: часть ключевых фактов есть, но что-то упущено или есть неточность;
0 — неверный, не по существу, выдуманный, или система отказалась, хотя ответ есть в эталоне.
Отдельно оцени supported: true, если факты ответа подтверждаются приведёнными фрагментами-источниками.

Вопрос: {question}
Эталонный ответ: {reference}
Ответ системы (status={status}): {answer}
Фрагменты-источники из ответа системы:
{sources}

Верни только JSON без пояснений: {{"score": 0, "supported": false, "comment": "одно короткое предложение"}}"""


def read_dotenv() -> dict:
    env = {}
    path = HERE.parent / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def llm_config(model_override: str | None) -> tuple[str, str, str]:
    dot = read_dotenv()

    def get(k: str) -> str:
        return os.environ.get(k) or dot.get(k) or ""

    base, key = get("LLM_BASE_URL").rstrip("/"), get("LLM_API_KEY")
    model = model_override or get("LLM_JUDGE_MODEL") or get("LLM_MODEL")
    if not base or not model:
        raise SystemExit("Нужны LLM_BASE_URL и LLM_MODEL (окружение или .env в корне репозитория)")
    return base, key, model


def chat(base: str, key: str, model: str, prompt: str, retries: int = 3) -> str:
    """POST {LLM_BASE_URL}/chat/completions — так же, как generation-сервис."""
    body = json.dumps({"model": model, "temperature": 0, "messages": [{"role": "user", "content": prompt}]},
                      ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(f"{base}/chat/completions", data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"] or ""
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429 or attempt == retries - 1:
                raise SystemExit(f"LLM-судья: HTTP {e.code} {e.read()[:300]!r}")
        except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
            if attempt == retries - 1:
                raise SystemExit(f"LLM-судья недоступен: {e}")
        time.sleep(3 * (attempt + 1))
    return ""


def parse_verdict(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        v = json.loads(m.group(0)) if m else {}
    except ValueError:
        v = {}
    score = v.get("score")
    if isinstance(score, str) and score.strip().isdigit():
        score = int(score)
    return {"score": score if score in (0, 1, 2) else None, "supported": v.get("supported") is True,
            "comment": str(v.get("comment", ""))[:300]}


def cmd_judge(args) -> int:
    base, key, model = llm_config(args.model)
    dump = json.loads(args.file.read_text(encoding="utf-8"))
    runs = ((dump.get("stages") or {}).get("e2e") or {}).get("runs", [])
    lines = ["# LLM-судья (приближение экспертной оценки 0/1/2)\n", f"Модель-судья: `{model}`\n"]
    for run in runs:
        scores, supported, by_cat = [], [], defaultdict(list)
        for rec in run["records"]:
            item, resp = rec.get("item") or {}, rec.get("response") or {}
            if item.get("expected_status") == "insufficient_evidence":
                ok = resp.get("status") == "insufficient_evidence"
                verdict = {"score": 2 if ok else 0, "supported": ok, "comment": "вопрос без ответа в базе: нужен отказ"}
            elif not item.get("reference_answer"):
                continue
            else:
                src = "\n".join(f"- [{s.get('doc_id')}] {' '.join(str(s.get('excerpt', '')).split())[:700]}"
                                for s in resp.get("sources") or []) or "(нет)"
                verdict = parse_verdict(chat(base, key, model, JUDGE_PROMPT.format(
                    question=item.get("question"), reference=item["reference_answer"], status=resp.get("status"),
                    answer=(resp.get("answer") or "")[:3000], sources=src)))
            rec["judge"] = verdict
            if verdict["score"] is not None:
                scores.append(verdict["score"])
                supported.append(verdict["supported"])
                by_cat[item.get("category") or "—"].append(verdict["score"])
            print(f"  [{run['combo']}] {item.get('id')}: {verdict['score']} "
                  f"{'подтверждён' if verdict['supported'] else 'НЕ подтверждён'} — {verdict['comment'][:90]}")
        lines.append(f"\n## {Path(run['dataset']).name} · {run['combo']}\n")
        if not scores:
            lines.append("_Нет вопросов с reference_answer — оценивать нечего._")
            continue
        run["metrics"]["judge_score"] = sum(scores) / len(scores)
        run["metrics"]["judge_supported"] = sum(supported) / len(supported)
        lines.append(f"Средняя оценка: **{run['metrics']['judge_score']:.2f} из 2**, ответы подтверждены "
                     f"источниками: **{run['metrics']['judge_supported'] * 100:.0f}%**, "
                     f"распределение оценок: {dict(sorted(Counter(scores).items()))}\n")
        lines += ["| категория | вопросов | средняя оценка |", "|---|---|---|"]
        lines += [f"| {c} | {len(v)} | {sum(v) / len(v):.2f} |" for c, v in sorted(by_cat.items())]
    out = args.out or args.file.with_name(args.file.stem + ".judged.json")
    out.write_text(json.dumps(dump, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    lines.append(f"\nОценки по вопросам записаны в `{out.name}` (его можно передать в compare и errors).")
    return emit(lines, args.report)


def emit(lines: list[str], out: Path | None) -> int:
    text = "\n".join(lines) + "\n"
    print(text)
    if out:
        out.write_text(text, encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("errors", help="разбор ошибок с причинами")
    e.add_argument("files", nargs="+", type=Path)
    e.add_argument("--limit", type=int, default=10, help="сколько примеров на прогон (по умолчанию 10)")
    e.add_argument("--out", type=Path)
    c = sub.add_parser("compare", help="сводная таблица метрик нескольких прогонов")
    c.add_argument("files", nargs="+", type=Path)
    c.add_argument("--metrics", default="", help="какие метрики, через запятую")
    c.add_argument("--labels", default="", help="подписи столбцов через запятую (по одной на прогон)")
    c.add_argument("--out", type=Path)
    j = sub.add_parser("judge", help="LLM-оценка ответов 0/1/2 по reference_answer")
    j.add_argument("file", type=Path)
    j.add_argument("--model", help="модель-судья (по умолчанию LLM_JUDGE_MODEL или LLM_MODEL)")
    j.add_argument("--out", type=Path, help="JSON с оценками (по умолчанию <файл>.judged.json)")
    j.add_argument("--report", type=Path, help="сводка в Markdown")
    args = ap.parse_args()
    return {"errors": cmd_errors, "compare": cmd_compare, "judge": cmd_judge}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
