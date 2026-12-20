"""Загрузка и проверка Dataset A."""

import hashlib
import json
from pathlib import Path

import gdown

FOLDER_ID = "1yMA0maMzmKWlYqJVvIm3laCkKQLR4589"
DEST = Path("data/dataset_a/documents")

EXPECTED_HASH = (
    "07725ee7b4bbb65f2fe2ffd1ac29ec305"
    "7459a28a9071b3c658e1829de8de4b1"
)

DEST.mkdir(parents=True, exist_ok=True)

if len(list(DEST.glob("*.docx"))) != 88:
    gdown.download_folder(
        id=FOLDER_ID,
        output=str(DEST),
        quiet=True
    )

# Доступ на чтение для непривилегированного пользователя Docker.
for directory in (Path("data"), Path("data/dataset_a"), DEST):
    directory.chmod(0o755)

files = sorted(DEST.glob("*.docx"))
for file in files:
    file.chmod(0o644)

hashes = {
    f.name: hashlib.sha256(f.read_bytes()).hexdigest()
    for f in files
}

actual_hash = hashlib.sha256(
    json.dumps(hashes, sort_keys=True).encode()
).hexdigest()

print("Documents:", len(files))
print("SHA-256:", actual_hash)

if len(files) != 88 or actual_hash != EXPECTED_HASH:
    raise RuntimeError("Dataset A verification failed")

print("DATASET A: PASS")
