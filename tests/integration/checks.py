"""Проверки формы ответов по «Единому минимальному контракту проверки».

Каждая функция возвращает список нарушений (пустой — всё хорошо), чтобы тест показал их все сразу:

    problems = ask_problems(r.json, mode="local_only")
    assert not problems, problems
"""
import re

ASK_STATUSES = {"answered", "insufficient_evidence", "error"}
EXTERNAL_STATUSES = {"ok", "disabled", "unavailable", "timeout", "error"}
SOURCE_TYPES = {"local", "external"}
ASK_LIMIT_SEC = 60
INDEX_LIMIT_SEC = 300

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def doc_id_problems(doc_id) -> list[str]:
    """Правило doc_id для локальных документов: имя файла без пути, без .docx, без UUID."""
    if not isinstance(doc_id, str) or not doc_id.strip():
        return [f"doc_id пустой или не строка: {doc_id!r}"]
    out = []
    if "/" in doc_id or "\\" in doc_id:
        out.append(f"doc_id с путём: {doc_id!r}")
    if doc_id.lower().endswith(".docx"):
        out.append(f"doc_id с расширением: {doc_id!r}")
    if _UUID.search(doc_id):
        out.append(f"doc_id с UUID: {doc_id!r}")
    return out


def _item_problems(kind: str, i: int, item, required: tuple[str, ...]) -> list[str]:
    where = f"{kind}[{i}]"
    if not isinstance(item, dict):
        return [f"{where} не объект"]
    out = [f"{where}: нет поля {k}" for k in required if k not in item]
    for k in ("doc_id", "excerpt"):
        if k in item and not isinstance(item[k], str):
            out.append(f"{where}.{k} не строка: {item[k]!r}")
    if "url" in item and item["url"] is not None and not isinstance(item["url"], str):
        out.append(f"{where}.url не строка: {item['url']!r}")
    if "rank" in required and "rank" in item and not is_int(item["rank"]):
        out.append(f"{where}.rank не целое: {item['rank']!r}")
    if "score" in required and "score" in item and not is_num(item["score"]):
        out.append(f"{where}.score не число: {item['score']!r}")
    st = item.get("source_type")
    if st not in SOURCE_TYPES:
        out.append(f"{where}.source_type={st!r}")
    if st == "local":
        out += [f"{where}: {p}" for p in doc_id_problems(item.get("doc_id"))]
    if st == "external" and not item.get("url"):
        out.append(f"{where}: внешний источник без url")
    return out


def ask_problems(resp, mode: str = "local_only") -> list[str]:
    """Все нарушения контракта в ответе POST /ask (HTTP 200)."""
    if not isinstance(resp, dict):
        return [f"ответ не JSON-объект: {str(resp)[:200]}"]
    out = []
    for key, typ in {"status": str, "answer": str, "sources": list, "retrieved": list,
                     "external_source": dict}.items():
        if key not in resp:
            out.append(f"нет поля {key}")
        elif not isinstance(resp[key], typ):
            out.append(f"{key} неверного типа: {type(resp[key]).__name__}")
    if out:
        return out

    status = resp["status"]
    if status not in ASK_STATUSES:
        out.append(f"status={status!r}")

    sources, retrieved = resp["sources"], resp["retrieved"]
    for i, s in enumerate(sources):
        out += _item_problems("sources", i, s, ("doc_id", "source_type", "excerpt", "url"))
    if status == "answered" and not sources:
        out.append("answered без sources")

    for i, x in enumerate(retrieved):
        out += _item_problems("retrieved", i, x, ("doc_id", "source_type", "rank", "score", "excerpt"))
    ranks = [x.get("rank") for x in retrieved if isinstance(x, dict)]
    if ranks != list(range(1, len(ranks) + 1)):
        out.append(f"rank не идут 1, 2, 3…: {ranks}")
    if status != "error" and not retrieved:
        out.append(f"retrieved пустой при status={status}")

    ext = resp["external_source"]
    if not isinstance(ext.get("used"), bool):
        out.append(f"external_source.used не bool: {ext.get('used')!r}")
    if ext.get("status") not in EXTERNAL_STATUSES:
        out.append(f"external_source.status={ext.get('status')!r}")
    if ext.get("used") and ext.get("status") != "ok":
        out.append(f"external_source.used=true при status={ext.get('status')!r}")
    if mode == "local_only":
        if ext.get("used"):
            out.append("local_only, но external_source.used=true")
        foreign = {str(x.get("source_type")) for x in sources + retrieved
                   if isinstance(x, dict) and x.get("source_type") != "local"}
        if foreign:
            out.append(f"local_only, но есть source_type={sorted(foreign)}")
    return out


def local_doc_ids(items) -> list[str]:
    return [x["doc_id"] for x in items or [] if isinstance(x, dict) and x.get("source_type") == "local"]


def error_body_problems(r, expected_code: int = 400) -> list[str]:
    """Ошибка запроса: нужный HTTP-код и JSON с непустым error_message (не HTML, не 500)."""
    out = []
    if r.status_code != expected_code:
        out.append(f"HTTP {r.status_code}, ждали {expected_code}")
    if not isinstance(r.json, dict):
        out.append(f"тело не JSON: {str(r.json)[:200]!r}")
    elif not (isinstance(r.json.get("error_message"), str) and r.json["error_message"].strip()):
        out.append(f"нет error_message: {r.json}")
    return out
