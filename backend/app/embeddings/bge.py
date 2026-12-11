"""BAAI/bge-small-en-v1.5 (MIT licence) run locally with ONNX Runtime: no GPU, no PyTorch, no data
leaves the server. 384-dimensional vectors from the [CLS] token, L2-normalised, as the model card
specifies; queries get the model's retrieval instruction, passages do not.

The files are pinned by revision and SHA-256 (see MODEL_FILES) and are put in place at image build
time by `python -m app.embeddings.download`, never fetched while serving.
"""
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Sequence

import numpy as np

from app.embeddings.files import DIMENSIONS, MODEL_FILES, NAME, model_dir, sha256
from app.embeddings.provider import EmbeddingUnavailable

QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "
MAX_TOKENS = 512
BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "1"))  # measured fastest and smallest: no padding
class BgeSmall:
    name = NAME
    dimensions = DIMENSIONS

    def __init__(self, directory: Path, threads: int = 1):
        import onnxruntime
        from tokenizers import Tokenizer

        paths = {name: directory / Path(name).name for name in MODEL_FILES}
        for name, path in paths.items():
            if not path.exists():
                raise EmbeddingUnavailable(f"{path} is missing; run python -m app.embeddings.download")
            if sha256(path) != MODEL_FILES[name]:
                raise EmbeddingUnavailable(f"{path} does not match its pinned SHA-256")
        self._tokenizer = Tokenizer.from_file(str(paths["tokenizer.json"]))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        options = onnxruntime.SessionOptions()
        # One thread by default: the host has two cores shared with two APIs and PostgreSQL.
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        # No memory arena: by default ONNX Runtime keeps its largest-ever allocation for reuse, which
        # pinned about a gigabyte after one long batch. Without it, memory is returned after each run.
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        self._session = onnxruntime.InferenceSession(str(paths["onnx/model.onnx"]), options,
                                                     providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._lock = threading.Lock()  # one inference at a time keeps memory predictable

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = []
        for start in range(0, len(texts), BATCH_SIZE):
            encodings = self._tokenizer.encode_batch(list(texts[start:start + BATCH_SIZE]))
            feed = {
                "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in encodings], dtype=np.int64),
            }
            with self._lock:
                hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
            cls = hidden[:, 0, :]
            cls = cls / np.linalg.norm(cls, axis=1, keepdims=True)
            vectors.extend(cls.astype(np.float32).tolist())
        return vectors

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([QUERY_INSTRUCTION + text])[0]


@lru_cache(maxsize=1)
def get_embedder() -> BgeSmall:
    """Loaded once per process, on first use."""
    return BgeSmall(model_dir(), threads=int(os.getenv("EMBEDDING_THREADS", "1")))
