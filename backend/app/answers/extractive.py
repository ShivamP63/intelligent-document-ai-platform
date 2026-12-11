"""Answers without a language model: the retrieved sentences closest in meaning to the question.

Used when the answer model is not configured, its free quota is used up, it fails, or its answer
does not cite the passages. It runs on the server with the local embedding model, costs nothing and
sends nothing anywhere. The sentences are quoted word for word, so the answer cannot say anything
the documents do not; but it can only quote, not combine or rephrase.
"""
import re
import numpy as np
from app.answers.prompt import Passage
from app.embeddings.provider import Embedder

PASSAGES_USED = 3
SENTENCES = 2
MIN_WORDS, MAX_WORDS = 6, 80
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"'])")


def sentences(text: str) -> list[str]:
    parts = _SENTENCE_END.split(" ".join(text.split()))
    return [s for s in parts if MIN_WORDS <= len(s.split()) <= MAX_WORDS]


def quote_answer(question: str, passages: list[Passage], embedder: Embedder) -> tuple[str, list[int]]:
    """The best sentences, each followed by its passage number, and the numbers cited."""
    candidates = [(p.number, s) for p in passages[:PASSAGES_USED] for s in sentences(p.text)]
    if not candidates:  # passages too short or without sentence breaks: quote the best passage
        best = passages[0]
        return f"{' '.join(best.text.split())} [{best.number}]", [best.number]
    query = np.asarray(embedder.embed_query(question))
    vectors = np.asarray(embedder.embed_documents([s for _, s in candidates]))
    order = np.argsort(-(vectors @ query))[:SENTENCES]
    chosen = sorted(order, key=lambda i: i)  # keep the documents' own order, so quotes read naturally
    text = " ".join(f"{candidates[i][1]} [{candidates[i][0]}]" for i in chosen)
    cited: list[int] = []
    for i in chosen:
        if candidates[i][0] not in cited:
            cited.append(candidates[i][0])
    return text, cited
