#!/usr/bin/env python3
"""Пайплайн отбора лучшей комбинации RAG — его запускает CI после мержа в main, и его же можно запустить локально.

  Этап 1  retrieval   участник 1 (Иннокентий)  eval/pipeline/retrieval.py   select_top() → топ методов поиска
  Этап 2  generation  участник 2 (Александр)   eval/pipeline/generation.py  select_top() → топ «реализация × модель»
  Этап 3  combos      участник 4 (Егор)        eval/pipeline/combos.py      evaluate() каждой комбинации топов
                                                                           → pick_winner() → победитель
  После каждого этапа печатается его summary() — в логе и в Summary запуска CI.
Настройки (пулы кандидатов, наборы вопросов, размер топа, корпус) — eval/ci.toml.

  python eval/run_pipeline.py --dry-run                 # проверить конфиг и показать план
  python eval/run_pipeline.py                           # весь пайплайн (стек поднят: docker compose up -d)
  python eval/run_pipeline.py --stage retrieval         # только свой этап
  python eval/run_pipeline.py --stage combos            # топы — из прошлого прогона (eval/results/pipeline.json)
  python eval/run_pipeline.py --limit 5                 # первые 5 вопросов — быстро, без сравнения с baseline
  python eval/run_pipeline.py --update-baseline         # записать baseline всем прогнанным вариантам
  python eval/run_pipeline.py --examples                # незаполненные этапы — из примеров (только локально)

Пока этап не заполнен (в его файле raise NotImplementedError), пайплайн проваливается — CI красный.
Рабочие примеры этапов — eval/pipeline/examples/.

Код выхода: 0 — всё прошло и есть победитель; 1 — этап провалился (не заполнен, ctx.fail, ошибка в коде этапа,
нет победителя); 2 — стек недоступен или ошибка в конфиге.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import tomllib
import traceback
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from pipeline.kit import (IN_ACTIONS, Combo, ComboResult, GenerationCandidate, RetrievalCandidate,  # noqa: E402
                          Stack, StageContext, StageFailure, _container_path)

STAGES = {
    "retrieval": ("Этап 1 · retrieval", "участник 1 (Иннокентий)"),
    "generation": ("Этап 2 · generation", "участник 2 (Александр)"),
    "combos": ("Этап 3 · комбинации", "участник 4 (Егор)"),
}


class ConfigError(Exception):
    pass


def load_config(path: Path) -> dict:
    try:
        cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"нет файла {path}")
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"ошибка TOML: {e}")
    top_n = cfg.get("top_n", 3)
    if not isinstance(top_n, int) or top_n < 1:
        raise ConfigError("top_n — целое число ≥ 1")
    docs = ROOT / str(cfg.get("documents") or "data/demo")
    try:
        _container_path(docs)
    except StageFailure as e:
        raise ConfigError(str(e))
    if not docs.is_dir() or not any(docs.rglob("*.docx")):
        raise ConfigError(f"documents: в {docs.relative_to(ROOT)} нет .docx")
    for stage in STAGES:
        sec = cfg.setdefault(stage, {})
        if not isinstance(sec, dict):
            raise ConfigError(f"[{stage}] — должна быть секция")
        for key in ("datasets", "methods", "engines", "models"):
            v = sec.get(key)
            if v is not None and (not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v)):
                raise ConfigError(f"[{stage}] {key}: нужен список строк")
        for d in sec.get("datasets") or []:
            if not (ROOT / d).is_file():
                raise ConfigError(f"[{stage}] datasets: нет файла {d}")
        if not sec.get("datasets"):
            raise ConfigError(f"[{stage}] datasets: не задано ни одного набора вопросов")
    cfg["top_n"], cfg["documents"] = top_n, docs
    return cfg


# --------------------------------------------------------------------------------- вывод

def group(title: str):
    print(f"::group::{title}" if IN_ACTIONS else f"\n{'=' * 20} {title}", flush=True)


def endgroup():
    if IN_ACTIONS:
        print("::endgroup::", flush=True)


def candidates_md(items) -> str:
    return "\n".join(f"{i}. `{c.label}`" + (f" — {c.note}" if getattr(c, "note", "") else "") for i, c in enumerate(items, 1))


# --------------------------------------------------------------------------------- этапы

NOT_FILLED = object()        # функция этапа ещё не написана (raise NotImplementedError)
USE_EXAMPLES = False         # --examples: незаполненные этапы берутся из eval/pipeline/examples/ (только локально)


def call_user(ctx: StageContext, fn_name: str, *args):
    """Вызов функции участника: исключение — провал этапа с трассировкой, а не падение пайплайна.
    NotImplementedError — этап не заполнен: провал этапа (CI красный) и NOT_FILLED."""
    mod = importlib.import_module(f"pipeline.{ctx.name}")
    fn = getattr(mod, fn_name, None)
    if fn is None:
        ctx.fail(f"в eval/pipeline/{ctx.name}.py нет функции {fn_name}()")
        return None
    try:
        return fn(*args, ctx) if args else fn(ctx)
    except NotImplementedError:
        title, owner = STAGES[ctx.name]
        if USE_EXAMPLES:
            ctx.warn(f"{fn_name}() не заполнена — взят пример eval/pipeline/examples/{ctx.name}.py (--examples)")
            fn = getattr(importlib.import_module(f"pipeline.examples.{ctx.name}"), fn_name)
            try:
                return fn(*args, ctx) if args else fn(ctx)
            except StageFailure as e:
                ctx.fail(str(e))
            except Exception:
                ctx.fail(f"пример {fn_name}() упал с исключением — трассировка в логе")
                traceback.print_exc()
            return None
        ctx.fail(f"этап не заполнен: {owner} — напишите {fn_name}() в eval/pipeline/{ctx.name}.py "
                 f"(рабочий пример — eval/pipeline/examples/{ctx.name}.py)")
        return NOT_FILLED
    except StageFailure as e:
        ctx.fail(str(e))
    except Exception:
        ctx.fail(f"{fn_name}() упала с исключением — трассировка в логе")
        traceback.print_exc()
    return None


def normalize_top(ctx: StageContext, top, kind) -> list:
    if top is None:
        return []
    if not isinstance(top, (list, tuple)):
        ctx.fail(f"select_top() вернула {type(top).__name__}, а нужен список {kind.__name__}")
        return []
    out = []
    for c in top:
        if isinstance(c, str):
            c = kind(c) if kind is RetrievalCandidate else kind(model=c)
        if not isinstance(c, kind):
            ctx.fail(f"select_top(): {c!r} — не {kind.__name__}")
            continue
        if c not in out:
            out.append(c)
    if not out:
        ctx.fail("select_top() не выбрала ни одного кандидата")
    if len(out) > ctx.top_n:
        ctx.warn(f"select_top() вернула {len(out)} кандидатов при top_n = {ctx.top_n} — взяты первые {ctx.top_n}")
        out = out[:ctx.top_n]
    if kind is RetrievalCandidate and out:
        known = ctx.methods()
        for c in [c for c in out if c.method not in known]:
            ctx.fail(f"метода «{c.method}» нет в retrieval-сервисе (есть: {', '.join(known)})")
            out.remove(c)
    return out


def enforce(ctx: StageContext, label: str, extra: list[str] | None = None) -> None:
    """Проверка каркаса, которую участник не может отключить: выбранный вариант не хуже baseline
    и не нарушает жёсткие пороги — по всему, что для него намерил ctx.measure()."""
    measured = ctx.measured.get(label, [])
    problems = [f"{m.dataset}: {r}" for m in measured for r in m.regressions] + (extra or [])
    if problems:
        ctx.fail(f"«{label}» выбран, но не проходит проверку метрик: " + "; ".join(dict.fromkeys(problems)))
    elif not measured:
        ctx.warn(f"«{label}»: каркас не видел его метрик (ctx.measure не вызывался) — baseline не проверен")


def run_select(name: str, stack: Stack, cfg: dict, kind, report: list[str]) -> tuple[list, StageContext]:
    title, owner = STAGES[name]
    ctx = StageContext(name, stack, cfg[name], cfg["top_n"])
    group(f"{title} — {owner}: select_top()")
    raw = call_user(ctx, "select_top")
    endgroup()
    if raw is NOT_FILLED:
        # Этап не написан: CI уже красный, но этап 3 всё равно гоняем — на всём пуле кандидатов
        pool = ctx.pool()
        report += [f"\n## {title} — {owner}\n", f"**❌ Этап не заполнен** — `select_top()` и `summary()` в "
                   f"`eval/pipeline/{name}.py`. В комбинации пошёл весь пул: "
                   + ", ".join(f"`{c.label}`" for c in pool)]
        print(f"\n{title}: не заполнен — в комбинации идёт весь пул {[c.label for c in pool]}", flush=True)
        return pool, ctx
    top = normalize_top(ctx, raw, kind)
    for c in top:
        enforce(ctx, c.label)
    text = call_user(ctx, "summary")
    if text is NOT_FILLED:
        text = "_❌ summary() не заполнена_"
    report += [f"\n## {title} — {owner}\n", f"**Топ (до {ctx.top_n}):**\n", candidates_md(top) or "_пусто_", "",
               str(text or "_summary() ничего не вернула_")]
    print(f"\n{title}: топ — {[c.label for c in top]}\n{text or ''}", flush=True)
    return top, ctx


def previous_top(out_dir: Path, name: str, ctx_pool: list) -> list:
    """Топ пропущенного этапа: из прошлого прогона (pipeline.json), иначе весь пул."""
    path = out_dir / "pipeline.json"
    if path.is_file():
        saved = json.loads(path.read_text(encoding="utf-8")).get("top", {}).get(name)
        if saved:
            kind = RetrievalCandidate if name == "retrieval" else GenerationCandidate
            print(f"{name}: топ из прошлого прогона ({path.relative_to(ROOT)})")
            return [kind(**c) for c in saved]
    print(f"{name}: прошлого прогона нет — берём весь пул из конфига")
    return ctx_pool


# --------------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=HERE / "ci.toml")
    ap.add_argument("--stage", default="retrieval,generation,combos", help="какие этапы запускать, через запятую")
    ap.add_argument("--dry-run", action="store_true", help="проверить конфиг, показать план и выйти")
    ap.add_argument("--print", choices=["first-engine", "first-model", "allowed-models"],
                    help="значение из конфига (для ci.yml)")
    ap.add_argument("--limit", type=int, help="первые N вопросов каждого набора — быстрая проверка, без сравнения с baseline")
    ap.add_argument("--update-baseline", action="store_true", help="записать baseline всем прогнанным вариантам")
    ap.add_argument("--examples", action="store_true",
                    help="незаполненные этапы — из eval/pipeline/examples/ (только локально; CI так не делает)")
    ap.add_argument("--out-dir", type=Path, default=HERE / "results")
    ap.add_argument("--gateway-url", default=os.environ.get("EVAL_BASE_URL", "http://localhost:8000"))
    ap.add_argument("--retrieval-url", default=os.environ.get("EVAL_RETRIEVAL_URL", "http://localhost:8001"))
    ap.add_argument("--generation-url", default=os.environ.get("EVAL_GENERATION_URL", "http://localhost:8002"))
    args = ap.parse_args()
    global USE_EXAMPLES
    USE_EXAMPLES = args.examples

    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        print(f"Ошибка в {args.config.name}: {e}", file=sys.stderr)
        return 2
    gen = cfg["generation"]
    if args.print == "first-engine":
        print((gen.get("engines") or ["alexr"])[0])
        return 0
    if args.print == "first-model":
        print((gen.get("models") or [""])[0])
        return 0
    if args.print == "allowed-models":
        print(",".join(gen.get("models") or []))
        return 0

    if args.limit and args.update_baseline:
        print("--update-baseline с --limit нельзя: baseline должен считаться на всём наборе", file=sys.stderr)
        return 2
    stages = [s.strip() for s in args.stage.split(",") if s.strip()]
    if unknown := [s for s in stages if s not in STAGES]:
        print(f"Неизвестные этапы {unknown}. Есть: {', '.join(STAGES)}", file=sys.stderr)
        return 2

    print(f"Корпус: {cfg['documents'].relative_to(ROOT).as_posix()}, топ: {cfg['top_n']}")
    print(f"  retrieval  — методы {cfg['retrieval'].get('methods') or ['all']}, наборы {cfg['retrieval']['datasets']}")
    print(f"  generation — реализации {gen.get('engines') or ['alexr']} × модели {gen.get('models') or ['LLM_MODEL']}, "
          f"наборы {gen['datasets']}")
    print(f"  combos     — топ retrieval × топ generation, наборы {cfg['combos']['datasets']}")
    print(f"Этапы: {', '.join(stages)}")
    if args.dry_run:
        return 0

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stack = Stack({"retrieval": args.retrieval_url, "generation": args.generation_url, "e2e": args.gateway_url},
                  cfg["documents"], gen.get("models") or [], args.limit, args.update_baseline)
    report = ["# Отбор лучшей комбинации RAG\n"]
    failed = False
    try:
        stack.wait("generation", 400)
        stack.engine = stack.health("generation").get("engine")
        start_engine = stack.engine
        if "retrieval" in stages or "combos" in stages:
            stack.index()
        stack.wait("e2e", 400)
    except StageFailure as e:
        print(f"Стек не готов: {e}", file=sys.stderr)
        return 2

    contexts: list[StageContext] = []
    top_r: list = []
    top_g: list = []
    winner, results = None, []
    crashed: list[tuple[str, str]] = []
    try:
        if "retrieval" in stages:
            top_r, ctx = run_select("retrieval", stack, cfg, RetrievalCandidate, report)
            contexts.append(ctx)
        if "generation" in stages:
            top_g, ctx = run_select("generation", stack, cfg, GenerationCandidate, report)
            contexts.append(ctx)

        if "combos" in stages:
            title, owner = STAGES["combos"]
            ctx = StageContext("combos", stack, cfg["combos"], cfg["top_n"])
            contexts.append(ctx)
            if "retrieval" not in stages:
                top_r = previous_top(out_dir, "retrieval", StageContext("retrieval", stack, cfg["retrieval"], cfg["top_n"]).pool())
            if "generation" not in stages:
                top_g = previous_top(out_dir, "generation", StageContext("generation", stack, cfg["generation"], cfg["top_n"]).pool())
            combos = [Combo(r, g) for g in top_g for r in top_r]
            if not combos:
                ctx.fail("нечего комбинировать: топ retrieval или generation пуст")
            for i, combo in enumerate(combos, 1):
                group(f"{title}: {i}/{len(combos)} {combo.label}")
                res = call_user(ctx, "evaluate", combo)
                endgroup()
                if res is NOT_FILLED:
                    results = []
                    report += [f"\n## {title} — {owner}\n", "**❌ Этап не заполнен** — `evaluate()`, `pick_winner()` и "
                               f"`summary()` в `eval/pipeline/combos.py`. Ждали проверки {len(combos)} комбинаций: "
                               + ", ".join(f"`{c.label}`" for c in combos)]
                    break
                if not isinstance(res, ComboResult):
                    if res is not None:
                        ctx.fail(f"evaluate() вернула {type(res).__name__}, а нужен ComboResult")
                    res = ComboResult(combo=combo, passed=False, problems=["evaluate() не отработала — см. лог"])
                results.append(res)
            if results:
                winner = call_user(ctx, "pick_winner", results)
                if winner is NOT_FILLED:
                    winner = None
                elif winner is not None and not isinstance(winner, ComboResult):
                    ctx.fail("pick_winner() должна вернуть ComboResult или None")
                    winner = None
                if winner is None and not ctx.failures:
                    ctx.fail("победителя нет: ни одна комбинация не прошла проверки")
                if winner is not None:
                    if not winner.passed:
                        ctx.fail(f"победитель «{winner.combo.label}» не прошёл проверки этапа: "
                                 + ("; ".join(winner.problems) or "passed=False"))
                    enforce(ctx, winner.combo.label,
                            [f"{m.dataset}: {r}" for m in winner.measurements for r in m.regressions])
                text = call_user(ctx, "summary", results, winner)
                if text is NOT_FILLED:
                    text = "_❌ summary() не заполнена_"
                report += [f"\n## {title} — {owner}\n", f"Комбинаций: {len(results)} "
                           f"(топ retrieval {len(top_r)} × топ generation {len(top_g)})\n", str(text or "")]
                print(f"\n{title}\n{text or ''}", flush=True)
                if winner:
                    c = winner.combo
                    report.insert(1, f"**🏆 Победитель: `{c.label}`** — метод поиска `{c.retrieval.method}`, "
                                     f"generation `{c.generation.engine}`, модель `{c.generation.model or 'LLM_MODEL'}`\n")
    except StageFailure as e:
        print(f"Стек перестал отвечать: {e}", file=sys.stderr)
        crashed.append((contexts[-1].name if contexts else "retrieval", f"стек перестал отвечать: {e}"))
    finally:
        # Вернуть стек: исходная реализация generation и корпус из DATA_DIR
        try:
            if stack.switched and start_engine and stack.engine != start_engine:
                stack.use_engine(start_engine)
            default_docs = Path(os.environ.get("DOCS_PATH", "./data/documents"))
            default_docs = default_docs if default_docs.is_absolute() else ROOT / default_docs
            if stack.index_info and default_docs.resolve() != cfg["documents"].resolve():
                from pipeline.kit import rv
                rv.call(stack.urls["retrieval"], "POST", "/index", {}, timeout=330)
                print("Индекс возвращён на DATA_DIR retrieval-сервиса")
        except Exception as e:
            print(f"Не удалось вернуть стек в исходное состояние: {e}")

    problems = [(c.name, m) for c in contexts for m in c.failures] + crashed
    failed = bool(problems)
    report.insert(1, ("**❌ Пайплайн провален:**\n" + "\n".join(f"- {STAGES[n][0]}: {m}" for n, m in problems) + "\n")
                  if failed else "**✅ Все этапы прошли**\n")
    warnings = [(c.name, m) for c in contexts for m in c.warnings]
    if warnings:
        report.append("\n### Предупреждения\n\n" + "\n".join(f"- {STAGES[n][0]}: {m}" for n, m in warnings))
    text = "\n".join(report)

    (out_dir / "pipeline-report.md").write_text(text, encoding="utf-8")
    dump = {"top": {"retrieval": [asdict(c) for c in top_r], "generation": [asdict(c) for c in top_g]},
            "combos": [{"combo": asdict(r.combo), "label": r.combo.label, "passed": r.passed, "metrics": r.metrics,
                        "problems": r.problems} for r in results],
            "winner": asdict(winner.combo) if winner else None, "failed": failed,
            "problems": [{"stage": n, "message": m} for n, m in problems]}
    (out_dir / "pipeline.json").write_text(json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print("\n" + text)
    print(f"\nОтчёт: {(out_dir / 'pipeline-report.md').relative_to(ROOT).as_posix() if out_dir.is_relative_to(ROOT) else out_dir}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
