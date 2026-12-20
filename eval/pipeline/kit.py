"""Каркас пайплайна отбора: типы кандидатов и контекст этапа. Этот файл участники НЕ правят —
свою логику пишут в retrieval.py (участник 1), generation.py (участник 2) и combos.py (участник 4).

Что даёт контекст этапа (ctx) — коротко:
  ctx.config, ctx.datasets, ctx.top_n   — своя секция eval/ci.toml, наборы вопросов, сколько кандидатов вернуть
  ctx.pool()                            — кандидаты из конфига (retrieval: методы; generation: реализация × модель)
  ctx.measure(вариант)                  — прогнать готовые метрики eval/suites/<этап>/ по своим наборам и сравнить
                                          с baseline → список Measurement (по одному на набор вопросов)
  ctx.search(...) / ctx.generate(...) / ctx.ask(...) — прямые запросы к сервисам, если хотите считать по-своему
  ctx.use_engine(name)                  — перезапустить generation-сервис с нужной реализацией (default, alexr)
  ctx.index(папка)                      — переиндексировать (по умолчанию — documents из конфига)
  ctx.pytest(combo, ...)                — pytest с подставленной комбинацией (для своих тестов, участник 4)
  ctx.state                             — словарь: сохраните тут, что нужно summary()
  ctx.log(...), ctx.warn(...), ctx.fail(...) — сообщение; предупреждение в CI; провал пайплайна (CI красный)

Что каркас проверяет сам, что бы ни написал участник (провал = CI красный):
  - выбранный в топ кандидат (этапы 1, 2) и победитель (этап 3) не хуже своего baseline и не нарушают
    жёсткие пороги метрик (error_rate, нарушения контракта и т. п.) — по всему, что намерил ctx.measure();
  - победитель прошёл проверки участника 4 (passed=True);
  - любой ctx.pytest() прошёл.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EVAL = Path(__file__).resolve().parent.parent
ROOT = EVAL.parent
if str(EVAL) not in sys.path:
    sys.path.insert(0, str(EVAL))

import run_eval as rv  # noqa: E402  (прогон вопросов, наборы метрик, сравнение с baseline)
from evalkit import Context, Metric, Record  # noqa: E402

IN_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"
# Как retrieval-сервис видит папку data/ репозитория (docker-compose: ./data:/data/host)
CONTAINER_DATA = os.environ.get("RAG_CONTAINER_DATA_DIR", "/data/host").rstrip("/")


# ----------------------------------------------------------------------------------- кандидаты

@dataclass(frozen=True)
class RetrievalCandidate:
    """Кандидат этапа retrieval: метод retrieval-сервиса (то, что уходит в /search method и /ask retriever)."""
    method: str
    note: str = ""                      # почему выбран — для саммари

    @property
    def label(self) -> str:
        return self.method


@dataclass(frozen=True)
class GenerationCandidate:
    """Кандидат этапа generation: реализация generation-сервиса + модель LLM.
    model=None — модель по умолчанию (LLM_MODEL; без LLM — extractive)."""
    model: str | None = None
    engine: str = "alexr"
    note: str = ""

    @property
    def label(self) -> str:
        return f"{self.engine} · {self.model or 'LLM_MODEL'}"


@dataclass(frozen=True)
class Combo:
    """Комбинация для участника 4: метод поиска + реализация generation + модель."""
    retrieval: RetrievalCandidate
    generation: GenerationCandidate

    @property
    def label(self) -> str:
        return f"{self.retrieval.label} + {self.generation.label}"

    def as_dict(self) -> dict:
        return {"retriever": self.retrieval.method, "engine": self.generation.engine, "llm_model": self.generation.model}


@dataclass
class Measurement:
    """Результат ctx.measure(): один вариант на одном наборе вопросов."""
    dataset: str                         # имя файла набора
    variant: str                         # метка варианта (она же ключ baseline без профиля)
    metrics: dict[str, float | None]     # имя → значение
    meta: dict[str, Metric]              # имя → описание метрики (higher_is_better, fmt, gate, ...)
    baseline: dict[str, float]           # baseline этого варианта (пусто — не записан)
    regressions: list[str]               # «метрика хуже baseline / за порогом» — пусто, если всё хорошо
    failures: list[str]                  # конкретные вопросы-провалы из наборов метрик
    records: list[Record] = field(repr=False, default_factory=list)

    def get(self, name: str, default: float | None = None) -> float | None:
        v = self.metrics.get(name)
        return default if v is None else v

    def fmt(self, name: str) -> str:
        m = self.meta.get(name)
        return rv.fmt(m, self.metrics.get(name)) if m else "—"


@dataclass
class ComboResult:
    """Что возвращает combos.evaluate() участника 4 для одной комбинации."""
    combo: Combo
    metrics: dict[str, float | None] = field(default_factory=dict)  # свои итоговые метрики (для выбора и саммари)
    passed: bool = True                  # прошла ли комбинация обязательные проверки (провалившие не побеждают)
    problems: list[str] = field(default_factory=list)
    measurements: list[Measurement] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)  # что угодно ещё


class StageFailure(Exception):
    pass


# ----------------------------------------------------------------------------------- контекст

class Stack:
    """Общее состояние прогона: адреса сервисов, какая реализация generation сейчас запущена."""

    def __init__(self, urls: dict[str, str], documents: Path, allowed_models: list[str],
                 limit: int | None, update_baseline: bool):
        self.urls = urls
        self.documents = documents
        self.allowed_models = allowed_models
        self.limit = limit
        self.update_baseline = update_baseline
        self.engine: str | None = None
        self.index_info: dict | None = None
        self.switched = False

    def health(self, service: str) -> dict:
        try:
            code, res, _ = rv.call(self.urls[service], "GET", "/health", timeout=10)
        except (urllib.error.URLError, OSError) as e:
            raise StageFailure(f"{service}: /health недоступен ({e})")
        if code != 200 or not isinstance(res, dict):
            raise StageFailure(f"{service}: /health ответил HTTP {code}")
        return res

    def wait(self, service: str, seconds: float = 300) -> dict:
        ready = {"retrieval": rv.retrieval_ready, "generation": lambda h: True, "e2e": rv.gateway_ready}[service]
        try:
            return rv.wait_for(service, self.urls[service], seconds, ready)
        except SystemExit as e:
            raise StageFailure(str(e))

    def use_engine(self, engine: str) -> None:
        if engine == self.engine:
            return
        env = {**os.environ, "GENERATION_ENGINE": engine}
        own = _dotenv_keys() | set(os.environ)
        for key, value in (("LLM_ALLOWED_MODELS", ",".join(self.allowed_models)), ("LLM_REQUESTS_PER_MINUTE", "120")):
            if key not in own:   # как в CI, если в .env не задано явно
                env[key] = value
        print(f"→ generation-сервис: реализация {engine}", flush=True)
        code = subprocess.run(["docker", "compose", "up", "-d", "--no-deps", "generation"], cwd=ROOT, env=env).returncode
        if code != 0:
            raise StageFailure(f"не удалось перезапустить generation с GENERATION_ENGINE={engine}")
        self.switched = True
        deadline = time.time() + 180
        while time.time() < deadline:
            try:
                h = self.health("generation")
                if h.get("engine") == engine:
                    self.engine = engine
                    self.wait("e2e", 120)
                    return
                if h.get("engine"):
                    raise StageFailure(f"generation запустился с реализацией {h.get('engine')}, а не {engine} — "
                                       "такой реализации нет в services/generation/app/asgi.py?")
            except StageFailure as e:
                if "реализацией" in str(e):
                    raise
            time.sleep(2)
        raise StageFailure(f"generation с реализацией {engine} не поднялся за 180 с")

    def index(self, documents: Path | str | None = None) -> dict:
        path = _container_path(Path(documents) if documents else self.documents)
        rv.wait_for(
            "retrieval", self.urls["retrieval"], 400,
            lambda h: h.get("status") == "ok"
            and not h.get("indexing_in_progress")
        )
        code, res, sec = rv.call(self.urls["retrieval"], "POST", "/index", {"data_dir": path}, timeout=330)
        if code != 200 or not isinstance(res, dict) or res.get("status") != "ok":
            raise StageFailure(f"POST /index {path}: HTTP {code} {res}")
        self.index_info = {**res, "client_elapsed_sec": sec}
        print(f"Проиндексировано {path}: {res['documents_indexed']} док., {res['chunks_indexed']} фрагм. за {sec:.1f} с")
        return self.index_info


class StageContext:
    """Контекст этапа — передаётся в select_top/summary (участники 1, 2) и evaluate/pick_winner/summary (участник 4)."""

    STAGE_OF = {"retrieval": "retrieval", "generation": "generation", "combos": "e2e"}  # → этап run_eval

    def __init__(self, name: str, stack: Stack, config: dict, top_n: int):
        self.name = name
        self.stack = stack
        self.config = config
        self.top_n = top_n
        self.datasets = [ROOT / p for p in config.get("datasets", [])]
        self.state: dict[str, Any] = {}
        self.failures: list[str] = []
        self.warnings: list[str] = []
        # Всё, что намерил ctx.measure(), по вариантам — каркас сам проверит выбранных (см. run_pipeline.enforce)
        self.measured: dict[str, list[Measurement]] = {}   # метка варианта → замеры

    # --- сообщения
    def log(self, *parts) -> None:
        print(*parts, flush=True)

    def warn(self, message: str) -> None:
        self.warnings.append(message)
        print(f"::warning title={self.name}::{message}" if IN_ACTIONS else f"ВНИМАНИЕ: {message}", flush=True)

    def fail(self, message: str) -> None:
        """Отметить провал этапа: пайплайн доработает до конца, но CI будет красным."""
        self.failures.append(message)
        print(f"::error title={self.name}::{message}" if IN_ACTIONS else f"ПРОВАЛ: {message}", flush=True)

    # --- что есть в стеке
    def methods(self) -> list[str]:
        """Методы поиска, которые отдаёт retrieval-сервис (/health)."""
        return list(self.stack.health("retrieval").get("methods") or [])

    def pool(self) -> list:
        """Кандидаты из своей секции конфига: retrieval — методы (\"all\" — все из /health);
        generation — каждая реализация × каждая модель."""
        if self.name == "retrieval":
            methods = self.config.get("methods") or ["all"]
            if methods == ["all"]:
                methods = self.methods()
            return [RetrievalCandidate(m) for m in methods]
        if self.name == "generation":
            models = self.config.get("models") or [None]
            if models == [None]:   # модель по умолчанию — показываем её настоящее имя (LLM_MODEL сервиса)
                default = self.stack.health("generation").get("model")
                if default and default != "extractive":
                    models = [default]
            return [GenerationCandidate(model=m, engine=e) for e in self.config.get("engines") or ["default"] for m in models]
        raise StageFailure("pool() есть только у этапов retrieval и generation")

    @property
    def index_info(self) -> dict | None:
        return self.stack.index_info

    # --- действия
    def use_engine(self, engine: str) -> None:
        self.stack.use_engine(engine)

    def index(self, documents: Path | str | None = None) -> dict:
        return self.stack.index(documents)

    def search(self, question: str, method: str | None = None, top_k: int = 10) -> dict:
        body = {"question": question, "top_k": top_k, **({"method": method} if method else {})}
        return _post(self.stack.urls["retrieval"], "/search", body, 30)

    def generate(self, question: str, fragments: list[dict], model: str | None = None, engine: str | None = None) -> dict:
        if engine:
            self.use_engine(engine)
        body = {"question": question, "fragments": fragments, **({"model": model} if model else {})}
        return _post(self.stack.urls["generation"], "/generate", body, 60)

    def ask(self, question: str, combo: Combo | None = None, mode: str = "local_only", top_k: int = 5, **extra) -> dict:
        body = {"question": question, "mode": mode, "top_k": top_k, "no_cache": True, **extra}
        if combo:
            self.use_engine(combo.generation.engine)
            body["retriever"] = combo.retrieval.method
            if combo.generation.model:
                body["llm_model"] = combo.generation.model
        return _post(self.stack.urls["e2e"], "/ask", body, 90)

    def measure(self, variant, datasets: list[Path | str] | None = None, suites: list[str] | None = None) -> list[Measurement]:
        """Прогнать готовые метрики (eval/suites/<этап>/) для варианта по наборам вопросов этапа и сравнить с baseline.
        variant: RetrievalCandidate (этап retrieval), GenerationCandidate (generation) или Combo (combos)."""
        stage = self.STAGE_OF[self.name]
        method = model = None
        if isinstance(variant, RetrievalCandidate):
            method = variant.method
        elif isinstance(variant, GenerationCandidate):
            self.use_engine(variant.engine)
            model = variant.model
        elif isinstance(variant, Combo):
            self.use_engine(variant.generation.engine)
            method, model = variant.retrieval.method, variant.generation.model
        else:
            raise TypeError(f"measure(): неизвестный вариант {variant!r}")

        service = {"retrieval": "retrieval", "generation": "generation", "e2e": "e2e"}[stage]
        health = self.stack.wait(service, 300)
        prof = rv.profile(stage, health)
        info = rv.stack_info(stage, health)
        combo = rv.combos(stage, [method] if method else [], [model] if model else [], info)[0]
        key = f"{combo['label']}|{prof}"
        ctx = Context(stage=stage, profile=prof, health=health, index=self.stack.index_info if stage == "retrieval" else None)
        mods = rv.discover_suites(stage, suites)

        out = []
        for ds in [ROOT / d for d in datasets] if datasets else self.datasets:
            items = rv.load_dataset(ds, self.stack.limit)
            records = rv.run(stage, self.stack.urls[service], items, combo, 5)
            base_path = EVAL / "baselines" / stage / f"{ds.stem}.json"
            baselines = json.loads(base_path.read_text(encoding="utf-8")) if base_path.exists() else {}
            base = (baselines.get(key) or {}).get("metrics", {})
            metrics, meta, regressions, failures = {}, {}, [], []
            for suite in mods:
                res = rv.evaluate(suite, records, ctx)
                for m in res.metrics:
                    metrics[m.name], meta[m.name] = m.value, m
                    # С --limit часть вопросов несравнима с baseline набора — остаются только жёсткие пороги
                    mark, bad = rv.verdict(m, None if self.stack.limit else base.get(m.name))
                    if bad:
                        regressions.append(f"{m.name} {mark.removeprefix('❌').strip()} "
                                           f"({rv.fmt(m, m.value)}, baseline {rv.fmt(m, base.get(m.name))})")
                failures += [f"{suite.NAME}: {f}" for f in res.failures]
            if self.stack.update_baseline:
                baselines[key] = {"metrics": metrics, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                  "git_sha": rv.git_sha(), "questions": len(items)}
                base_path.parent.mkdir(parents=True, exist_ok=True)
                base_path.write_text(json.dumps(baselines, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(f"Baseline записан: {base_path.relative_to(ROOT)} [{key}]")
            out.append(Measurement(ds.name, combo["label"], metrics, meta, base, regressions, failures, records))
        self.measured.setdefault(variant.label, []).extend(out)
        return out

    def pytest(self, combo: Combo, *args: str) -> int:
        """pytest с подставленной комбинацией: api.ask() в tests/integration сам добавит retriever и llm_model.
        Пример: ctx.pytest(combo, "tests/integration", "-m", "combo")  → код возврата pytest (0 — всё прошло).
        Упавший pytest — провал этапа (CI красный) независимо от того, что сделает с кодом evaluate()."""
        self.use_engine(combo.generation.engine)
        env = {**os.environ, "RAG_RETRIEVER": combo.retrieval.method, "RAG_LLM_MODEL": combo.generation.model or ""}
        code = subprocess.run([sys.executable, "-m", "pytest", *args], cwd=ROOT, env=env).returncode
        if code != 0:
            self.fail(f"pytest {' '.join(args)} на комбинации {combo.label} упал (код {code})")
        return code


# ----------------------------------------------------------------------------------- таблицы для саммари

def table(headers: list[str], rows: list[list[Any]]) -> str:
    """Markdown-таблица для summary()."""
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join("—" if c is None else str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


# ----------------------------------------------------------------------------------- служебное

def _post(base: str, path: str, body: dict, timeout: float) -> dict:
    try:
        code, res, sec = rv.call(base, "POST", path, body, timeout=timeout)
    except (urllib.error.URLError, OSError) as e:
        return {"status": "error", "error_message": str(e), "_http_status": None, "_latency_sec": 0.0}
    if not isinstance(res, dict):
        res = {"status": "error", "error_message": f"HTTP {code}, ответ не JSON"}
    return {**res, "_http_status": code, "_latency_sec": sec}


def _dotenv_keys() -> set[str]:
    path = ROOT / ".env"
    if not path.is_file():
        return set()
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return {l.split("=", 1)[0].strip() for l in lines if "=" in l and not l.lstrip().startswith("#")}


def _container_path(documents: Path) -> str:
    path = documents if documents.is_absolute() else ROOT / documents
    try:
        rel = path.resolve().relative_to((ROOT / "data").resolve())
    except ValueError:
        if str(documents).startswith(CONTAINER_DATA):
            return str(documents).replace("\\", "/")
        raise StageFailure(f"{documents}: документы должны лежать внутри data/ — их видит retrieval-сервис")
    return f"{CONTAINER_DATA}/{rel.as_posix()}"
