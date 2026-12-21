"""Token counters for models accepted by the AlexR client."""
import logging
import re
from functools import lru_cache

import tiktoken
from tokenizers import Tokenizer

QWEN = {
    "qwen3": ("Qwen/Qwen3-4B", "1cfa9a7208912126459214e8b04321603b3df60c"),
    "qwen2.5": ("Qwen/Qwen2.5-3B-Instruct", "aa8e72537993ba99e69dfaafa59ed015b17504d1"),
}


@lru_cache(maxsize=32)
def token_counter(model: str, override: str = ""):
    name = model.removeprefix("openai/")
    family = re.search(r"(?:^|/)(qwen3|qwen2\.5)(?:$|[:-])", name.lower())
    if override.endswith(".json"):
        tokenizer = Tokenizer.from_file(override)
    elif not override and family:
        repo, revision = QWEN[family[1]]
        tokenizer = Tokenizer.from_pretrained(repo, revision=revision)
    else:
        try:
            enc = tiktoken.get_encoding(override) if override else tiktoken.encoding_for_model(name)
        except KeyError:
            logging.getLogger("generation.context").warning(
                "Unknown model encoding: estimating with o200k_base. Set LLM_TOKENIZER for an exact match.")
            enc = tiktoken.get_encoding("o200k_base")
        return lambda text: len(enc.encode_ordinary(text))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    tokenizer.encode_special_tokens = True
    return lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids)
