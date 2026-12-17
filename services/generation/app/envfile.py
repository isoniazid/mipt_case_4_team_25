"""Подхватывает .env из корня репозитория при локальном запуске (уже заданные переменные важнее)."""
import os
from pathlib import Path


def load_dotenv() -> None:
    for parent in Path(__file__).resolve().parents:
        env = parent / ".env"
        if env.is_file():
            break
        if (parent / ".git").exists():
            return
    else:
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)
