#!/usr/bin/env python3
"""Точка входа проверки качества RAG: метрики по каждому этапу конвейера против baseline.

Этапы (--stage, по умолчанию все три):
  retrieval   участник 1  вопросы → POST /search retrieval-сервиса (:8001): HitRate@k, Recall@k, MRR, время индексации
  generation  участник 2  вопрос + ГОТОВЫЙ контекст → POST /generate generation-сервиса (:8002):
                          отказы, факты, цитаты — без влияния поиска
  e2e         участник 4  вопросы → POST /ask gateway (:8000): весь конвейер, как у организаторов

Примеры (из корня репозитория, стек поднят: docker compose up -d --build):

  python eval/run_eval.py                                   # все этапы на demo-датасетах
  python eval/run_eval.py --stage retrieval                 # только поиск (достаточно поднять retrieval-сервис)
  python eval/run_eval.py --stage generation --llm-model openai/gpt-4.1-mini,openai/gpt-4o-mini
  python eval/run_eval.py --retriever bm25,semantic         # baseline-поиск против итогового (retrieval и e2e)
  python eval/run_eval.py --retriever all                   # все методы, которые отдаёт retrieval-сервис
  python eval/run_eval.py --reindex                         # переиндексировать DATA_DIR и замерить время
  python eval/run_eval.py --data-dir /data/host/dataset_a --dataset путь/к/dev_questions.jsonl
  python eval/run_eval.py --update-baseline                 # записать текущие метрики как новый baseline

Датасеты (JSONL):
  retrieval и e2e — eval/datasets/demo.jsonl (формат dev-выборки участника 1):
    {"id", "question", "mode", "expected_status", "expected_doc_ids", "answer_must_contain", "expected_evidence"}
  generation — eval/datasets/demo_generation.jsonl: вопрос + фиксированные фрагменты:
    {"id", "question", "fragments": [{"id": 1, "doc_id", "title", "text"}], "expected_status",
     "relevant_fragment_ids", "answer_must_contain", "answer_must_not_contain"}

Метрики считают наборы eval/suites/<этап>/*.py — свой набор: скопируйте suites/<этап>/_template.py.
Baseline — eval/baselines/<этап>/<датасет>.json, ключ — вариант + профиль. Вариант собирается из /health,
поэтому разные движки и методы никогда не сравниваются с чужим baseline:
  retrieval   engine=team,retriever=semantic|any
  generation  engine=alexr,llm=openai/gpt-4.1-mini|llm
  e2e         retrieval=team,generation=alexr,retriever=semantic,llm=openai/gpt-4.1-mini|llm
Сравнение вариантов между собой (сводная таблица): python eval/compare.py eval-results*.json
Код выхода: 0 — всё хорошо, 1 — метрики ухудшились или нарушен контракт, 2 — не удалось прогнать.
Только стандартная библиотека Python 3.10+.
"""
from __future__ import annotations

import argparse
import importlib
import inspect
import itertools
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from evalkit import Context, Metric, Record, SuiteResult  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # кириллица в консоли Windows

STAGES = ("retrieval", "generation", "e2e")
OWNERS = {"retrieval": "участник 1", "generation": "участник 2", "e2e": "участник 4"}
# demo — «ничего не сломалось»; demo_hard — ложные кандидаты, перефразы, таблицы, ответы из двух документов.
# Оба на корпусе data/demo (CI). Dataset A: --dataset eval/datasets/test_A.jsonl (30 контрольных вопросов)
# и eval/datasets/dev_A.jsonl (200 вопросов dev-выборки участника 1) с --data-dir /data/host/dataset_a/documents.
DEFAULT_DATASETS = {
    "retrieval": [HERE / "datasets" / "demo.jsonl", HERE / "datasets" / "demo_hard.jsonl"],
    "generation": [HERE / "datasets" / "demo_generation.jsonl"],
    "e2e": [HERE / "datasets" / "demo.jsonl", HERE / "datasets" / "demo_hard.jsonl"],
}
# Сколько чанков просить у retrieval-сервиса, чтобы набрать документов для HitRate@10
SEARCH_DEPTH = 50


# ---------------------------------------------------------------- HTTP

def call(base: str, method: str, path: str, body: dict | None = None, timeout: float = 120) -> tuple[int, dict | None, float]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw, code = resp.read(), resp.status
    except urllib.error.HTTPError as e:
        raw, code = e.read(), e.code
    elapsed = time.perf_counter() - started
    try:
        return code, json.loads(raw.decode("utf-8")), elapsed
    except ValueError:
        return code, None, elapsed


def wait_for(name: str, base: str, seconds: float, ready) -> dict:
    """Ждём, пока GET /health ответит 200 и ready(health) == True."""
    deadline, last = time.time() + seconds, "нет ответа"
    while time.time() < deadline:
        try:
            code, health, _ = call(base, "GET", "/health", timeout=5)
            if code == 200 and isinstance(health, dict):
                if ready(health):
                    return health
                last = json.dumps({k: health.get(k) for k in ("index_ready", "indexing_in_progress", "status")}, ensure_ascii=False)
        except (urllib.error.URLError, OSError) as e:
            last = str(e)
        time.sleep(2)
    raise SystemExit(f"{name} ({base}) не готов за {seconds:.0f} с ({last})")


def retrieval_ready(h: dict) -> bool:
    return bool(h.get("index_ready")) and not h.get("indexing_in_progress")


def gateway_ready(h: dict) -> bool:
    comps = h.get("components") or {}
    return (retrieval_ready(h) and (comps.get("retrieval") or {}).get("status") == "ok"
            and (comps.get("generation") or {}).get("status") == "ok")


# ---------------------------------------------------------------- прогон по этапам

def load_dataset(path: Path, limit: int | None) -> list[dict]:
    items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return items[:limit] if limit else items


def stack_info(stage: str, health: dict) -> dict:
    """Что за стек отвечает на этапе — из /health: движки, доступные методы поиска, модель по умолчанию.
    Из этого собирается метка варианта (и ключ baseline)."""
    if stage == "retrieval":
        methods = health.get("methods") or []
        return {"engines": f"engine={health.get('engine')}", "methods": methods,
                "default_method": health.get("default_method") or (methods[0] if methods else None), "default_model": None}
    if stage == "generation":
        return {"engines": f"engine={health.get('engine')}", "methods": [], "default_method": None,
                "default_model": health.get("model") or "extractive"}
    comps = health.get("components") or {}
    r, g = comps.get("retrieval") or {}, comps.get("generation") or {}
    methods = r.get("methods") or []
    return {"engines": f"retrieval={r.get('engine')},generation={g.get('engine')}", "methods": methods,
            "default_method": r.get("default_method") or (methods[0] if methods else None),
            "default_model": g.get("model") or "extractive"}


def combos(stage: str, retrievers: list[str], models: list[str], info: dict) -> list[dict]:
    """retrieval зависит только от метода поиска, generation — только от модели, e2e — от обоих.
    Пустой список — вариант по умолчанию (в запрос ничего не передаём, но в метке пишем, что это было).
    retrievers == ["all"] — все методы, которые сервис отдаёт в /health."""
    if stage in ("retrieval", "e2e"):
        if retrievers == ["all"]:
            retrievers = list(info["methods"])
        rs = [(r, r) for r in retrievers] or [(None, info["default_method"])]
    else:
        rs = [(None, None)]
    if stage in ("generation", "e2e"):
        ms = [(m, m) for m in models] or [(None, info["default_model"])]
    else:
        ms = [(None, None)]
    out = []
    for (r_send, r_name), (m_send, m_name) in itertools.product(rs, ms):
        parts = [info["engines"], f"retriever={r_name}" if r_name else "", f"llm={m_name}" if m_name else ""]
        out.append({"retriever": r_send, "llm_model": m_send, "label": ",".join(x for x in parts if x)})
    return out


def request_for(stage: str, item: dict, combo: dict, top_k: int) -> tuple[str, dict, float]:
    """→ (путь, тело запроса, таймаут)"""
    if stage == "retrieval":
        body = {"question": item["question"], "top_k": SEARCH_DEPTH}
        if combo["retriever"]:
            body["method"] = combo["retriever"]
        return "/search", body, 30
    if stage == "generation":
        body = {"question": item["question"], "fragments": item.get("fragments") or []}
        if combo["llm_model"]:
            body["model"] = combo["llm_model"]
        return "/generate", body, 60
    body = {"question": item["question"], "mode": item.get("mode", "local_only"), "top_k": top_k, "no_cache": True}
    if combo["retriever"]:
        body["retriever"] = combo["retriever"]
    if combo["llm_model"]:
        body["llm_model"] = combo["llm_model"]
    return "/ask", body, 90


def run(stage: str, base: str, items: list[dict], combo: dict, top_k: int) -> list[Record]:
    records = []
    for i, item in enumerate(items, 1):
        path, body, timeout = request_for(stage, item, combo, top_k)
        rec = Record(item=item, combo=combo["label"])
        try:
            rec.http_status, rec.response, rec.latency_sec = call(base, "POST", path, body, timeout=timeout)
            if rec.response is None:
                rec.error = f"ответ не JSON (HTTP {rec.http_status})"
        except (urllib.error.URLError, OSError) as e:
            rec.error = str(e)
        if rec.ok and stage == "retrieval":
            status = "top: " + ", ".join(rec.local_retrieved[:3])
        else:
            status = rec.response.get("status") if rec.response else rec.error
        print(f"  [{stage} · {combo['label']}] {i}/{len(items)} {item.get('id', '')}: {status} ({rec.latency_sec:.1f} с)")
        records.append(rec)
    return records


def contract_row(rec: Record) -> dict:
    """Строка выходного JSONL прогона по контракту (раздел 7, требование О5)."""
    item, resp = rec.item, rec.response if isinstance(rec.response, dict) else {}
    row = {"id": item.get("id"), "question": item.get("question"),
           "status": resp.get("status", "error"), "answer": resp.get("answer", ""),
           "sources": resp.get("sources") or [], "retrieved": resp.get("retrieved") or [],
           "external_source": resp.get("external_source") or {"used": False, "status": "error"},
           "latency_ms": round(rec.latency_sec * 1000)}
    if rec.error or not rec.ok:
        row["error_message"] = resp.get("error_message") or rec.error or f"HTTP {rec.http_status}"
    return row


def jsonl_path(base: Path, dataset: Path, combo: str, many: bool) -> Path:
    """Один прогон → ровно base; несколько (датасеты × комбинации) → base.<датасет>.<комбинация>.jsonl."""
    if not many:
        return base
    short = combo
    for prefix in ("retrieval=", "generation=", "engine=", "retriever=", "llm="):
        short = short.replace(prefix, "")
    slug = "".join(c if c.isalnum() or c in "-_." else "_" for c in short)
    return base.with_name(f"{base.stem}.{dataset.stem}.{slug}{base.suffix or '.jsonl'}")


def discover_suites(stage: str, only: list[str] | None) -> list:
    mods = []
    for path in sorted((HERE / "suites" / stage).glob("*.py")):
        if path.name.startswith("_"):
            continue
        mod = importlib.import_module(f"suites.{stage}.{path.stem}")
        if only and mod.NAME not in only:
            continue
        mods.append(mod)
    return mods


def evaluate(suite, records: list[Record], ctx: Context) -> SuiteResult:
    """evaluate(records) или evaluate(records, ctx) — второй аргумент необязателен."""
    if len(inspect.signature(suite.evaluate).parameters) >= 2:
        return suite.evaluate(records, ctx)
    return suite.evaluate(records)


# ---------------------------------------------------------------- сравнение с baseline

def profile(stage: str, health: dict) -> str:
    """С LLM и без неё метрики ответов несравнимы — baseline хранится отдельно для каждого профиля.
    Поиск от LLM не зависит, поэтому у retrieval профиль один."""
    if stage == "retrieval":
        return "any"
    if stage == "generation":
        return "llm" if health.get("llm_configured") else "nollm"
    gen = (health.get("components") or {}).get("generation") or {}
    if gen.get("status") == "ok":
        return "nollm" if gen.get("model") in (None, "extractive") else "llm"
    return "llm" if health.get("llm_configured") else "nollm"


def verdict(m: Metric, base: float | None) -> tuple[str, bool]:
    """→ (значок, провал?)"""
    v = m.value
    if v is None:
        return "—", False
    if m.max_allowed is not None and v > m.max_allowed:
        return f"❌ > {m.max_allowed}", True
    if m.min_allowed is not None and v < m.min_allowed:
        return f"❌ < {m.min_allowed}", True
    if base is None:
        return "🆕", False
    delta = (v - base) if m.higher_is_better else (base - v)
    if not m.gate:
        return ("⬆️" if delta > 0 else "⬇️" if delta < 0 else "="), False
    if delta < -m.tolerance - 1e-9:
        return "❌ хуже", True
    if delta > m.tolerance + 1e-9:
        return "✅ лучше", False
    return "✅", False


def fmt(m: Metric, v: float | None) -> str:
    if v is None:
        return "—"
    return {"pct": f"{v * 100:.1f}%", "sec": f"{v:.2f} с"}.get(m.fmt, f"{v:g}")


def git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=HERE).stdout.strip() or None
    except OSError:
        return None


def describe(stage: str, health: dict) -> str:
    if stage == "retrieval":
        return (f"движок `{health.get('engine')}`, методы `{', '.join(health.get('methods') or [])}`, "
                f"{health.get('documents_indexed')} док. / {health.get('chunks_indexed')} фрагм.")
    if stage == "generation":
        return f"движок `{health.get('engine')}`, модель `{health.get('model') or 'extractive'}`"
    comps = health.get("components") or {}
    return (f"версия {health.get('version')}, retrieval `{(comps.get('retrieval') or {}).get('engine')}`, "
            f"generation `{(comps.get('generation') or {}).get('model') or 'extractive'}`")


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default=",".join(STAGES), help="этапы через запятую: retrieval,generation,e2e (по умолчанию все)")
    ap.add_argument("--base-url", default=os.environ.get("EVAL_BASE_URL", "http://localhost:8000"), help="gateway (этап e2e)")
    ap.add_argument("--retrieval-url", default=os.environ.get("EVAL_RETRIEVAL_URL", "http://localhost:8001"))
    ap.add_argument("--generation-url", default=os.environ.get("EVAL_GENERATION_URL", "http://localhost:8002"))
    ap.add_argument("--dataset", action="append", type=Path,
                    help="JSONL для retrieval и e2e (можно несколько раз). По умолчанию eval/datasets/demo.jsonl")
    ap.add_argument("--gen-dataset", action="append", type=Path,
                    help="JSONL с готовым контекстом для generation. По умолчанию eval/datasets/demo_generation.jsonl")
    ap.add_argument("--data-dir", help="перед прогоном проиндексировать эту папку (путь, как его видит retrieval-сервис)")
    ap.add_argument("--reindex", action="store_true", help="перед прогоном переиндексировать DATA_DIR и замерить время")
    ap.add_argument("--retriever", default="", help="методы поиска через запятую (матрица для retrieval и e2e)")
    ap.add_argument("--llm-model", default="", help="модели LLM через запятую (матрица для generation и e2e)")
    ap.add_argument("--suites", default="", help="какие наборы считать, через запятую (по умолчанию все)")
    ap.add_argument("--top-k", type=int, default=5, help="top_k для /ask (e2e)")
    ap.add_argument("--limit", type=int, help="взять только первые N вопросов")
    ap.add_argument("--wait", type=float, default=240, help="сколько секунд ждать готовности сервисов")
    ap.add_argument("--baseline-dir", type=Path, default=HERE / "baselines")
    ap.add_argument("--update-baseline", action="store_true", help="сохранить текущие метрики как baseline")
    ap.add_argument("--report-only", action="store_true",
                    help="эксперимент: посчитать и показать ухудшения, но не валить прогон (код 0). "
                         "В CI так гоняются альтернативные реализации generation")
    ap.add_argument("--report", type=Path, help="записать отчёт в Markdown")
    ap.add_argument("--out-json", type=Path, help="записать все ответы и метрики в JSON")
    ap.add_argument("--out-jsonl", type=Path,
                    help="ответы этапа e2e в формате контракта (О5): строка на вопрос "
                         "{id, question, status, answer, sources, retrieved, external_source, latency_ms}. "
                         "При нескольких датасетах/комбинациях — по файлу на каждую: <имя>.<датасет>.<комбинация>.jsonl")
    args = ap.parse_args()

    stages = [s.strip() for s in args.stage.split(",") if s.strip()]
    unknown = [s for s in stages if s not in STAGES]
    if unknown:
        print(f"Неизвестные этапы: {unknown}. Допустимо: {', '.join(STAGES)}")
        return 2
    urls = {"retrieval": args.retrieval_url, "generation": args.generation_url, "e2e": args.base_url}
    datasets = {"retrieval": args.dataset or DEFAULT_DATASETS["retrieval"],
                "generation": args.gen_dataset or DEFAULT_DATASETS["generation"],
                "e2e": args.dataset or DEFAULT_DATASETS["e2e"]}

    # Индексация (если попросили) — прямо в retrieval-сервисе: он и индексирует, gateway только проксирует
    index_info = None
    try:
        if args.data_dir or args.reindex:
            wait_for("retrieval-сервис", args.retrieval_url, args.wait, lambda h: not h.get("indexing_in_progress"))
            body = {"data_dir": args.data_dir} if args.data_dir else {}
            code, res, sec = call(args.retrieval_url, "POST", "/index", body, timeout=330)
            if code != 200 or not res or res.get("status") != "ok":
                print(f"POST /index не удался: HTTP {code} {res}")
                return 2
            index_info = {**res, "client_elapsed_sec": sec}
            print(f"Проиндексировано: {res['documents_indexed']} док., {res['chunks_indexed']} фрагм. за {sec:.1f} с")
        healths = {}
        for stage in stages:
            ready = {"retrieval": retrieval_ready, "generation": lambda h: True, "e2e": gateway_ready}[stage]
            healths[stage] = wait_for(stage, urls[stage], args.wait, ready)
    except SystemExit as e:
        print(e)
        return 2

    suites_only = [s.strip() for s in args.suites.split(",") if s.strip()] or None
    retrievers = [x.strip() for x in args.retriever.split(",") if x.strip()]
    models = [x.strip() for x in args.llm_model.split(",") if x.strip()]
    report = ["# Проверка качества RAG\n", f"Коммит `{git_sha() or '?'}`, этапы: {', '.join(stages)}\n"]
    if args.report_only:
        report.append("_Режим эксперимента (--report-only): ухудшения показаны, но прогон не валят._\n")
    failed = False
    dump = {"stages": {}}

    for stage in stages:
        health, prof = healths[stage], profile(stage, healths[stage])
        ctx = Context(stage=stage, profile=prof, health=health, index=index_info if stage == "retrieval" else None)
        suites = discover_suites(stage, suites_only)
        print(f"\n=== Этап {stage} ({OWNERS[stage]}): {urls[stage]}, профиль {prof}")
        report.append(f"\n# Этап `{stage}` — {OWNERS[stage]}\n\n{describe(stage, health)}, профиль **{prof}**\n")
        info = stack_info(stage, health)
        stage_combos = combos(stage, retrievers, models, info)
        dump["stages"][stage] = {"health": health, "profile": prof, "index": ctx.index, "engines": info["engines"],
                                 "metric_meta": {}, "runs": []}

        for ds in datasets[stage]:
            items = load_dataset(ds, args.limit)
            baseline_path = args.baseline_dir / stage / f"{ds.stem}.json"
            baselines = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else {}
            print(f"Датасет {ds} — {len(items)} вопросов")

            for combo in stage_combos:
                records = run(stage, urls[stage], items, combo, args.top_k)
                key = f"{combo['label']}|{prof}"
                base_metrics = (baselines.get(key) or {}).get("metrics", {})

                rows, fails, current, run_bad, reasons = [], [], {}, False, []
                for suite in suites:
                    result = evaluate(suite, records, ctx)
                    for m in result.metrics:
                        current[m.name] = m.value
                        dump["stages"][stage]["metric_meta"][m.name] = {
                            "suite": suite.NAME, "fmt": m.fmt, "higher_is_better": m.higher_is_better, "description": m.description}
                        mark, bad = verdict(m, base_metrics.get(m.name))
                        failed |= bad
                        run_bad |= bad
                        if bad:
                            reasons.append(f"{m.name} {mark.removeprefix('❌').strip()}")
                        rows.append(f"| {suite.NAME} | {m.name} | {fmt(m, base_metrics.get(m.name))} | {fmt(m, m.value)} | {mark} | {m.description} |")
                    fails += [f"- **{suite.NAME}**: {f}" for f in result.failures[:15]]

                report.append(f"\n## {stage} · {ds.name} · {combo['label']}\n")
                if not base_metrics:
                    report.append(f"_Baseline для `{key}` нет — сравнивать не с чем. Запишите на том же стеке: "
                                  f"`python eval/run_eval.py --stage {stage} --update-baseline` (с теми же --retriever/--llm-model)_\n")
                report += ["| набор | метрика | baseline | сейчас | итог | что значит |", "|---|---|---|---|---|---|", *rows]
                if fails:
                    report += ["\n<details><summary>Что не так (первые случаи)</summary>\n", *fails, "\n</details>"]

                dump["stages"][stage]["runs"].append({"dataset": str(ds), "combo": combo["label"], "baseline_key": key,
                                                      "metrics": current, "baseline": base_metrics,
                                                      "failed": run_bad, "fail_reasons": reasons,
                                                      "records": [r.__dict__ for r in records]})
                if args.out_jsonl and stage == "e2e":
                    many = len(datasets[stage]) * len(stage_combos) > 1
                    path = jsonl_path(args.out_jsonl, ds, combo["label"], many)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("w", encoding="utf-8") as f:
                        for rec in records:
                            f.write(json.dumps(contract_row(rec), ensure_ascii=False) + "\n")
                    print(f"JSONL прогона: {path}")
                if args.update_baseline:
                    baselines[key] = {"metrics": current, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                      "git_sha": git_sha(), "questions": len(items)}

            if args.update_baseline:
                baseline_path.parent.mkdir(parents=True, exist_ok=True)
                baseline_path.write_text(json.dumps(baselines, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(f"Baseline записан: {baseline_path}")

    verdict_text = "❌ есть ухудшения или нарушения контракта" if failed else "✅ не хуже baseline"
    if failed and args.report_only:
        verdict_text += " (эксперимент — прогон не валим)"
    report.append("\n**Итог: " + verdict_text + "**\n")
    text = "\n".join(report)
    print("\n" + text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    # EVAL_STEP_SUMMARY=0 — не писать в Summary запуска GitHub (CI собирает общую сводку через compare.py)
    if os.environ.get("GITHUB_STEP_SUMMARY") and os.environ.get("EVAL_STEP_SUMMARY", "1") != "0":
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    if args.out_json:
        dump["failed"] = failed
        dump["report_only"] = args.report_only
        dump["report"] = text
        args.out_json.write_text(json.dumps(dump, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return 1 if failed and not (args.update_baseline or args.report_only) else 0


if __name__ == "__main__":
    sys.exit(main())
