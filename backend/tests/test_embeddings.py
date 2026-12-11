"""The local embedding model: real vectors, pinned files, and clear failure when files are wrong."""
import shutil
import numpy as np
import pytest
from app.embeddings.bge import BgeSmall, get_embedder
from app.embeddings.files import DIMENSIONS, MODEL_FILES, NAME, model_dir
from app.embeddings.provider import EmbeddingUnavailable


def cosine(a, b):
    return float(np.dot(a, b))  # vectors are unit length


def test_vectors_are_unit_length_with_the_model_size_and_repeatable():
    embedder = get_embedder()
    assert (embedder.name, embedder.dimensions) == (NAME, DIMENSIONS)
    first, second = embedder.embed_documents(["The FAA proposes to inspect cargo hooks.", "Red snapper fishing is closed."])
    assert len(first) == DIMENSIONS
    assert abs(np.linalg.norm(first) - 1) < 1e-4
    assert embedder.embed_documents(["The FAA proposes to inspect cargo hooks."])[0] == pytest.approx(first, abs=1e-5)
    assert cosine(first, second) < 0.9


def test_a_question_is_closest_to_the_passage_that_answers_it_without_shared_words():
    embedder = get_embedder()
    passages = embedder.embed_documents([
        "This proposed AD would require inspecting the gap between the filler and the side plates of the cargo hook.",
        "Red snapper harvesting in the Gulf region is closed until further notice.",
        "Comments on the proposed rule must be received by March 3.",
    ])
    query = embedder.embed_query("What check is planned for the hook helicopters use to carry loads?")
    scores = [cosine(query, p) for p in passages]
    assert scores.index(max(scores)) == 0


def test_missing_or_altered_model_files_are_refused(tmp_path):
    with pytest.raises(EmbeddingUnavailable, match="missing"):
        BgeSmall(tmp_path)
    for name in MODEL_FILES:
        shutil.copy(model_dir() / name.split("/")[-1], tmp_path)
    (tmp_path / "tokenizer.json").write_text("{}")
    with pytest.raises(EmbeddingUnavailable, match="SHA-256"):
        BgeSmall(tmp_path)
