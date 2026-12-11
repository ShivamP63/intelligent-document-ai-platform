"""The pinned embedding model files (standard library only, so the image can fetch them early)."""
import hashlib
import os
from pathlib import Path

NAME = "bge-small-en-v1.5"
DIMENSIONS = 384
REPOSITORY = "BAAI/bge-small-en-v1.5"  # MIT licence
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
MODEL_FILES = {  # file in the repository -> SHA-256
    "onnx/model.onnx": "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
}
DEFAULT_DIR = Path(__file__).resolve().parents[2] / "models" / NAME


def model_dir() -> Path:
    return Path(os.getenv("EMBEDDING_MODEL_DIR", str(DEFAULT_DIR)))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
