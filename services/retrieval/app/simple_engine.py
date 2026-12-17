"""Встроенный простой движок: BM25 + стемминг Snowball.

Это ЗАГЛУШКА-ПРИМЕР, чтобы сервис работал «из коробки» и тесты/CI были зелёными
ещё до того, как подключён настоящий поиск. Замените его своим движком (см. engine.py).
"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

import snowballstemmer
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from .engine import Hit, IndexStats, Issue, RetrievalEngine

CHUNK_WORDS = 200
K1, B = 1.5, 0.75

_word = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)
_ru = snowballstemmer.stemmer("russian")
_en = snowballstemmer.stemmer("english")
_stop = set("и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне было вот от меня "
            "еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь опять уж вам ведь там "
            "потом себя ничего ей может они тут где есть надо ней для мы тебя их чем была сам чтоб без будто чего раз тоже себе "
            "под будет ж тогда кто этот того потому этого какой совсем ним здесь этом один почти мой тем чтобы нее были куда "
            "зачем всех никогда можно при наконец два об другой хоть после над больше тот через эти нас про всего них какая "
            "много разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя такой им более всегда конечно "
            "всю между the a an of to in and or is are for on".split())


def tokenize(text: str) -> list[str]:
    out = []
    for w in _word.findall(text.lower().replace("ё", "е")):
        if w in _stop:
            continue
        out.append(_ru.stemWord(w) if re.match("[а-я]", w) else _en.stemWord(w))
    return out


def read_docx(path: Path) -> tuple[str | None, list[tuple[str, str]]]:
    """Возвращает (заголовок документа, [(раздел, текст блока)]) в порядке документа; таблицы — «Колонка: значение»."""
    doc = Document(str(path))
    title, section, blocks = None, "", []
    for el in doc.element.body:
        if el.tag.endswith("}p"):
            p = Paragraph(el, doc)
            text = p.text.strip()
            if not text:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            if style.lower().startswith(("heading", "заголовок", "title")):
                section = text
                title = title or text
                continue
            blocks.append((section, text))
        elif el.tag.endswith("}tbl"):
            rows = [[c.text.strip() for c in r.cells] for r in Table(el, doc).rows]
            if not rows:
                continue
            header = rows[0]
            for row in rows[1:] or rows:
                cells = [f"{h}: {v}" if h and h != v else v for h, v in zip(header, row)]
                blocks.append((section, "; ".join(c for c in cells if c)))
    if title is None and doc.core_properties.title:
        title = doc.core_properties.title
    return title, blocks


class SimpleBm25Engine(RetrievalEngine):
    name = "simple"
    methods = ["bm25"]

    def __init__(self) -> None:
        self.chunks: list[dict] = []
        self.tf: list[Counter] = []
        self.df: Counter = Counter()
        self.avgdl = 0.0

    def reindex(self, data_dir: Path) -> IndexStats:
        issues: list[Issue] = []
        chunks: list[dict] = []
        seen: dict[str, Path] = {}
        docs = 0
        for path in sorted(data_dir.rglob("*")):
            if not path.is_file() or path.name.startswith(("~$", "._")) or "__MACOSX" in path.parts:
                continue
            if path.suffix.lower() != ".docx":
                issues.append(Issue(path.name, "Неподдерживаемый формат — пропущен", "warning"))
                continue
            doc_id = path.stem
            if doc_id in seen:
                issues.append(Issue(path.name, f"Повторяющийся doc_id (уже есть {seen[doc_id].name}) — пропущен", "error", doc_id))
                continue
            try:
                title, blocks = read_docx(path)
            except Exception as e:  # битый файл не должен ронять индексацию
                issues.append(Issue(path.name, f"Не удалось прочитать: {e}", "error", doc_id))
                continue
            if not blocks:
                issues.append(Issue(path.name, "Документ пустой", "warning", doc_id))
                continue
            seen[doc_id] = path
            docs += 1
            chunks.extend(self._chunk(doc_id, title, blocks))

        self.chunks = chunks
        self.tf = [Counter(tokenize(f"{c['title'] or ''} {c['section']} {c['text']}")) for c in chunks]
        self.df = Counter(t for tf in self.tf for t in tf)
        self.avgdl = sum(sum(tf.values()) for tf in self.tf) / max(len(self.tf), 1)
        return IndexStats(docs, len(chunks), issues)

    @staticmethod
    def _chunk(doc_id: str, title: str | None, blocks: list[tuple[str, str]]) -> list[dict]:
        out, buf, words, section = [], [], 0, blocks[0][0]
        def flush():
            nonlocal buf, words
            if buf:
                out.append(dict(chunk_id=f"{doc_id}_{len(out) + 1:04d}", doc_id=doc_id, title=title,
                                section=section, text="\n".join(buf)))
            buf, words = [], 0
        for sec, text in blocks:
            n = len(text.split())
            if buf and (sec != section or words + n > CHUNK_WORDS):
                flush()
            section = sec
            buf.append(text)
            words += n
        flush()
        return out

    def search(self, question: str, top_k: int, method: str) -> list[Hit]:
        q = tokenize(question)
        n = len(self.chunks)
        scored = []
        for i, tf in enumerate(self.tf):
            dl = sum(tf.values())
            s = 0.0
            for t in q:
                f = tf.get(t)
                if not f:
                    continue
                idf = math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                s += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * dl / self.avgdl))
            scored.append((s, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [Hit(score=s, **self.chunks[i]) for s, i in scored[:top_k]]
