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
    d=Document(p); blocks=[]
    for e in d.element.body:
        if e.tag.endswith('}p'):
            a=Paragraph(e,d); t=a.text.strip()
            if t: blocks.append(('# ' if a.style.name.startswith(('Heading','Заголовок')) else '')+t)
        elif e.tag.endswith('}tbl'):
            t=Table(e,d); n=len(t.columns)
            rows=['| '+' | '.join(f'Столбец {i+1}' for i in range(n))+' |','| '+' | '.join(['---']*n)+' |']
            for r in t.rows:
                rows.append('| '+' | '.join(c.text.replace('\n',' ').strip().replace('|',r'\|') for c in r.cells)+' |')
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

    def reindex(self, data_dir=None):
        """Полностью перестраивает индекс из DOCX в DATA_DIR или указанной папке."""
        started = time.perf_counter()
        data_dir = data_dir if data_dir is not None else os.environ.get("DATA_DIR")
        if not data_dir or not Path(data_dir).is_dir():
            raise ValueError("Укажите существующий каталог DATA_DIR")
        paths = sorted(p for p in Path(data_dir).rglob("*.docx")
                       if "__MACOSX" not in p.parts and not p.name.startswith("._"))
        if not paths:
            raise ValueError("В каталоге нет DOCX")
        if len({p.stem for p in paths}) != len(paths):
            raise ValueError("Обнаружены повторяющиеся doc_id")
        # При ошибке чтения не подменяем прежний индекс частичным.
        docs = {p.stem: clean(extract(p)) for p in paths}
        if any(not t.strip() for t in docs.values()):
            raise ValueError("Обнаружен пустой документ после очистки")
        records = chunks(docs, self.size, self.overlap)
        corpus = [self.tokenizer(r["text"]) for r in records]
        if not any(corpus):
            raise ValueError("Корпус не содержит поисковых токенов")
        index = BM25Okapi(corpus, **self.params)
        self.index, self.records = index, records
        self.documents_indexed = len(docs)
        return {"status": "ok", "documents_indexed": len(docs),
                "chunks_indexed": len(records), "elapsed_sec": time.perf_counter()-started}

    def search(self, question, top_k=None):
        """Возвращает ранжированные чанки, включая кандидатов с нулевой оценкой."""
        if self.index is None:
            raise RuntimeError("Индекс не построен")
        k = self.top_k if top_k is None else top_k
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Вопрос не должен быть пустым")
        if type(k) is not int or k <= 0:
            raise ValueError("top_k должен быть положительным целым")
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
