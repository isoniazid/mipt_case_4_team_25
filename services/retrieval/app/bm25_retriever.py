"""Локальный поиск BM25 для RAG. Алгоритмы перенесены из 02_BM25_experiments.ipynb."""
from pathlib import Path
from functools import lru_cache
import argparse
import json
import os
import re
import time
import numpy as np
import yaml
import pymorphy3
from rank_bm25 import BM25Okapi
from docx import Document
from docx.text.paragraph import Paragraph
from docx.table import Table

# Извлечение текста и таблиц в порядке исходного документа.
def extract(p):
    from docx.oxml.ns import qn

    d = Document(p)
    blocks = []

    for e in d.element.body:

        # Обрабатываем обычные абзацы
        if e.tag.endswith('}p'):
            a = Paragraph(e, d)
            t = a.text.strip()

            style_name = getattr(a.style, 'name', None) or ''

            if t:
                prefix = '# ' if style_name.startswith(
                    ('Heading', 'Заголовок')
                ) else ''

                blocks.append(prefix + t)

        # Обрабатываем таблицы
        elif e.tag.endswith('}tbl'):

            if e.find(qn('w:tblGrid')) is not None:

                # Прежний алгоритм для корректных таблиц
                t = Table(e, d)
                n = len(t.columns)

                cell_rows = [
                    [c.text for c in r.cells]
                    for r in t.rows
                ]

            else:

                # Резервный алгоритм для таблиц без tblGrid
                cell_rows = []

                for row in e.findall(qn('w:tr')):

                    cells = []

                    for cell in row.findall(qn('w:tc')):

                        # Извлекаем текст абзацев каждой ячейки
                        cell_text = '\n'.join(
                            Paragraph(paragraph, d).text
                            for paragraph in cell.findall(qn('w:p'))
                        )

                        cells.append(cell_text)

                    cell_rows.append(cells)

                # Определяем число столбцов по фактическим ячейкам
                n = max(
                    (len(row) for row in cell_rows),
                    default=0
                )

                # Дополняем короткие строки пустыми ячейками
                cell_rows = [
                    row + [''] * (n - len(row))
                    for row in cell_rows
                ]

            if n == 0:
                continue

            # Сохраняем прежний формат Markdown
            rows = [
                '| ' + ' | '.join(
                    f'Столбец {i+1}' for i in range(n)
                ) + ' |',
                '| ' + ' | '.join(['---'] * n) + ' |'
            ]

            for row in cell_rows:
                rows.append(
                    '| ' + ' | '.join(
                        c.replace('\n', ' ').strip().replace('|', r'\|')
                        for c in row
                    ) + ' |'
                )

            blocks.append('\n'.join(rows))

    return '\n\n'.join(blocks)

# Очистка текста по согласованным правилам.
disclaimer='Учебный документ. Все реальные данные заменены на учебные псевдонимы. Электронные адреса на example.org недействительны. Подготовлен для учебных целей RAG-хакатона.'
def clean(text):
    out=[]
    for b in text.split('\n\n'):
        b=b.strip()
        if not b: continue
        if b.startswith('|'): out.append(b); continue
        b=re.sub(r'[ \t]+',' ',b).replace(disclaimer,'').strip()
        if re.fullmatch(r'\[страница\s+\d+\]',b,re.I): continue
        b=re.sub(r'[.…]{5,}',' ',b)
        b=re.sub(r'[ \t]+',' ',b).strip()
        if b: out.append(b)
    return '\n\n'.join(out)


# Разбиение по словам с детерминированными идентификаторами.
def chunks(docs, size, overlap):
    out=[]
    for doc,text in docs.items():
        w=list(re.finditer(r'\S+',text))
        for number,i in enumerate(range(0,len(w),size-int(size*overlap)),1):
            j=min(i+size,len(w))
            a=w[i].start(); b=w[j-1].end()
            out.append(dict(chunk_id=f"{doc}_{number:04d}",doc_id=doc,start=a,end=w[j].start() if j<len(w) else b,text=text[a:b]))
            if j==len(w): break
    return out

# Четыре варианта токенизации.
morph=None
pattern=re.compile(r'[А-Яа-яЁёA-Za-z]+|\d+')
compound=re.compile(r'[а-яёa-z0-9]+(?:[-./_][а-яёa-z0-9]+)+|[а-яёa-z]+\d+[а-яёa-z0-9]*|\d+[а-яёa-z][а-яёa-z0-9]*')
protected=set('ас пдн по ит иб фз рф гост фстэк фсб скзи сзи суиб испдн эцп эп эвм лна тз сэд арм'.split())
stop=set('и а но или либо в во на о об обо к ко с со у из от за же ли бы'.split())
def t1(s): return pattern.findall(s.lower())

def t2(s):
    s=s.lower().translate(str.maketrans({'–':'-','—':'-','‑':'-','−':'-'}))
    return t1(s)+[m.group() for m in compound.finditer(s) if any(c.isdigit() for c in m.group())]

@lru_cache(maxsize=100000)
def lemma(t):
    global morph
    if morph is None:
        morph=pymorphy3.MorphAnalyzer()
    return t if len(t)<=2 or t in protected or not re.fullmatch('[а-яё]+',t) else morph.parse(t)[0].normal_form

def t3(s): return [lemma(t) for t in t2(s)]

def t4(s): return [t for t in t3(s) if t not in stop]

tokenizers={'T1':t1,'T2':t2,'T3':t3,'T4':t4}



# Загрузка корректных документов и регистрация проблем.
def load_documents(data_dir):
    """Возвращает словарь очищенных документов и список проблем."""

    data_dir = data_dir if data_dir is not None else os.environ.get("DATA_DIR")

    if not data_dir or not Path(data_dir).is_dir():
        raise ValueError("Укажите существующий каталог DATA_DIR")

    root = Path(data_dir)
    docs = {}
    issues = []

    # Сортировка обеспечивает воспроизводимый порядок обработки.
    paths = sorted(
        p for p in root.rglob("*")
        if p.is_file()
        and "__MACOSX" not in p.parts
        and not p.name.startswith("._")
    )

    for p in paths:
        relative_path = p.relative_to(root).as_posix()

        # Неподдерживаемые форматы не индексируем.
        if p.suffix.lower() != ".docx":
            issues.append({
                "file": relative_path,
                "doc_id": None,
                "severity": "warning",
                "message": "Неподдерживаемый формат"
            })
            continue

        doc_id = p.stem

        # Сохраняем первый корректный документ с данным doc_id.
        if doc_id in docs:
            issues.append({
                "file": relative_path,
                "doc_id": doc_id,
                "severity": "error",
                "message": "Повторяющийся doc_id"
            })
            continue

        # Используем существующие функции извлечения и очистки.
        # Ошибка отдельного файла не останавливает загрузку корпуса.
        try:
            content = clean(extract(p))
        except Exception as exc:
            issues.append({
                "file": relative_path,
                "doc_id": doc_id,
                "severity": "error",
                "message": f"Не удалось прочитать: {exc}"
            })
            continue

        # Проверяем наличие содержательного текста после очистки.
        if not content.strip() or not pattern.search(content):
            issues.append({
                "file": relative_path,
                "doc_id": doc_id,
                "severity": "error",
                "message": "Документ не содержит поисковых токенов"
            })
            continue

        docs[doc_id] = content

    return docs, issues



class BM25PositiveIDF(BM25Okapi):
    """BM25 с положительным IDF по формуле Lucene."""

    def _calc_idf(self, nd):
        # nd содержит количество чанков с каждым токеном
        N = self.corpus_size

        self.idf = {
            token: float(np.log1p(
                (N - n + 0.5) / (n + 0.5)
            ))
            for token, n in nd.items()
        }

        self.average_idf = (
            float(np.mean(list(self.idf.values())))
            if self.idf else 0.0
        )


class BM25Retriever:
    """Индекс в оперативной памяти. После изменения параметров нужен reindex."""

    def __init__(self, config_path):
        with Path(config_path).open(encoding="utf-8") as f:
            cfg = yaml.safe_load(f)["retrieval"]
        if cfg.get("method", "bm25") != "bm25":
            raise ValueError("Модуль поддерживает только BM25")
        self.size = cfg["chunking"]["chunk_size_words"]
        self.overlap = cfg["chunking"]["overlap_ratio"]
        self.tokenizer = tokenizers[cfg["tokenizer"]]
        self.params = {k: float(cfg["bm25"][k]) for k in ("k1", "b", "epsilon")}
        self.top_k = cfg.get("top_k", 5)
        if type(self.size) is not int or self.size <= 0 or not 0 <= self.overlap < 1:
            raise ValueError("Некорректные параметры чанкинга")
        if type(self.top_k) is not int or self.top_k <= 0:
            raise ValueError("top_k должен быть положительным целым")
        if not all(np.isfinite(v) for v in self.params.values()) or self.params["k1"] <= 0 or not 0 <= self.params["b"] <= 1 or self.params["epsilon"] < 0:
            raise ValueError("Некорректные параметры BM25")
        self.index = None
        self.records = []
        self.documents_indexed = 0
        self.index_ready = False

    def reindex(self, data_dir=None):
        """Перестраивает индекс и возвращает отчёт о проблемах."""

        started = time.perf_counter()

        # Загружаем только корректные документы.
        docs, issues = load_documents(data_dir)

        # Сохраняем прежний алгоритм чанкинга и токенизации.
        records = chunks(docs, self.size, self.overlap)
        corpus = [self.tokenizer(r["text"]) for r in records]

        # Строим индекс при наличии поисковых токенов.
        # При пустом корпусе удаляем предыдущий индекс.
        index = BM25PositiveIDF(corpus, **self.params) if any(corpus) else None

        self.index = index
        self.records = records if index is not None else []
        self.documents_indexed = len(docs) if index is not None else 0

        # Отмечаем завершение индексации даже для пустого корпуса.
        self.index_ready = True

        # Возвращаем статистику и проблемы отдельных документов.
        return {
            "status": "ok",
            "documents_indexed": self.documents_indexed,
            "chunks_indexed": len(self.records),
            "elapsed_sec": time.perf_counter() - started,
            "issues": issues
        }

    def search(self, question, top_k=None):
        """Возвращает ранжированные чанки, включая кандидатов с нулевой оценкой."""
        if not self.index_ready:
            raise RuntimeError("Индекс не построен")
        k = self.top_k if top_k is None else top_k
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Вопрос не должен быть пустым")
        if type(k) is not int or k <= 0:
            raise ValueError("top_k должен быть положительным целым")
        if self.index is None:
            return []
        scores = self.index.get_scores(self.tokenizer(question))
        ids = np.argsort(-scores, kind="stable")[:k]
        return [dict(chunk_id=self.records[i]["chunk_id"],
                     doc_id=self.records[i]["doc_id"], text=self.records[i]["text"],
                     rank=j+1, score=float(scores[i]), source_type="local")
                for j,i in enumerate(ids)]

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Локальный поиск BM25")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--question", required=True)
    parser.add_argument("--top-k", type=int, default=None)
    args = parser.parse_args()
    retriever = BM25Retriever(args.config)
    print(json.dumps(retriever.reindex(args.data_dir), ensure_ascii=False))
    print(json.dumps(retriever.search(args.question, args.top_k), ensure_ascii=False, indent=2))
