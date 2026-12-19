import json
import logging
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from app.alexr import asgi
from app.alexr.default_engine import DefaultEngine
from app.alexr.tokens import token_counter
from test_default_engine import NO, ask, reply


@pytest.mark.parametrize("model,ru", [("openai/gpt-4.1-mini", 10), ("qwen3:4b", 15), ("qwen2.5:3b", 15)])
def test_model_token_counts(model, ru):
    count = token_counter(model)
    assert count("Hello, world!") == 4
    assert count("Заявление за 14 календарных дней.") == ru


def test_custom_tokenizer_uses_full_input(tmp_path):
    from tokenizers import Tokenizer, models, pre_tokenizers

    tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0, "один": 1}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.enable_truncation(max_length=1)
    path = str(tmp_path / "tokenizer.json")
    tokenizer.save(path)
    assert token_counter("private-model", path)("один два три") == 3


def fragment(i, text):
    return {"id": i, "source_type": "local", "doc_id": str(i), "text": text}


def sent_fragments(body):
    user = body["messages"][-1]["content"]
    return json.loads(user[user.index("{"):])["fragments"]


def test_demo_02_sends_full_top_hit(client, fake_llm, monkeypatch, caplog):
    repo = Path(__file__).resolve().parents[3]
    question = json.loads((repo / "eval/datasets/demo.jsonl").read_text(encoding="utf-8").splitlines()[1])
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with ZipFile(repo / "data/demo/DEMO-HR-001.docx") as doc:
        root = ElementTree.fromstring(doc.read("word/document.xml"))
    paragraphs = []
    for p in root.findall(".//w:body/w:p", ns):
        text = "".join(t.text or "" for t in p.findall(".//w:t", ns))
        if text:
            paragraphs.append(("# " if p.find("w:pPr/w:pStyle", ns) is not None else "") + text)
    hr = "\n\n".join(paragraphs)
    quote = "не позднее чем за 14 календарных дней до его начала"
    assert len(hr) == 740 and hr.index("14") > 445
    fragments = [fragment(17, hr)] + [fragment(i, "Справочные сведения. " * 35) for i in range(2, 7)]
    monkeypatch.setenv("LLM_MODEL", "qwen3:4b")
    monkeypatch.setenv("LLM_CONTEXT_TOKENS", "8192")
    monkeypatch.setattr(asgi.state, "engine", DefaultEngine())
    fake_llm.replies = [reply("За 14 календарных дней.", [(17, quote)])]
    with caplog.at_level(logging.INFO, logger="generation.context"):
        result = ask(client, question=question["question"], fragments=fragments)
    assert result["status"] == "answered" and result["citations"] == [17]
    sent = sent_fragments(fake_llm.requests[0][1])
    assert [(f["source_id"], f["text"]) for f in sent] == [(f["id"], f["text"]) for f in fragments]
    assert "included=6 excluded=0 shortened=0" in caplog.text
    assert quote not in caplog.text


@pytest.mark.parametrize("response_format", ["text", "json_schema"])
def test_rank_and_window(client, fake_llm, monkeypatch, response_format):
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-4.1-mini")
    monkeypatch.setenv("LLM_RESPONSE_FORMAT", response_format)
    monkeypatch.setenv("LLM_CONTEXT_TOKENS", "1600")
    monkeypatch.setattr(asgi.state, "engine", DefaultEngine())
    top = fragment(51, 'Значение поля "отпуск".\n' * 12)
    long = fragment(12, "Длинное предложение. " * 600 + "Хвост документа.")
    later = fragment(87, "Доплата 48 рублей.")
    omitted = fragment(98, "Иной документ. " * 700)
    chunks = [top, long, later, omitted]
    fake_llm.replies = [reply("Доплата 48 рублей.", [(87, later["text"])]),
                        reply("Хвост документа.", [(12, "Хвост документа.")]),
                        reply("Иной документ.", [(98, "Иной документ.")])]
    assert ask(client, fragments=chunks)["citations"] == [87]
    request, body = fake_llm.requests[0]
    count = token_counter(body["model"])
    assert count(request.content.decode()) + body["max_tokens"] + 256 <= 1600
    sent = sent_fragments(body)
    assert [f["source_id"] for f in sent] == [51, 12, 87]
    assert sent[0]["text"] == top["text"] and sent[-1]["text"] == later["text"]
    assert long["text"].startswith(sent[1]["text"]) and sent[1]["text"].endswith(".")
    for _ in range(2):
        result = ask(client, fragments=chunks)
        assert result["status"] == "error" and not result["citations"]


def test_oversized_question_makes_no_provider_call(client, fake_llm, monkeypatch):
    monkeypatch.setenv("LLM_CONTEXT_TOKENS", "1600")
    monkeypatch.setattr(asgi.state, "engine", DefaultEngine())
    result = ask(client, question="Каков срок? " * 220)
    assert result["status"] == "error" and "бюджет" in result["error_message"]
    assert fake_llm.requests == []


def test_only_first_whole_chunk_has_priority(client, fake_llm, monkeypatch):
    monkeypatch.setenv("LLM_CONTEXT_TOKENS", "1600")
    monkeypatch.setattr(asgi.state, "engine", DefaultEngine())
    chunk = "Факт. " * 100
    fake_llm.replies = [(200, NO)]
    ask(client, fragments=[fragment(91, chunk), fragment(7, chunk)])
    sent = sent_fragments(fake_llm.requests[0][1])
    assert sent[0]["source_id"] == 91 and sent[0]["text"] == chunk
    assert all(len(f["text"]) < len(chunk) for f in sent[1:])
