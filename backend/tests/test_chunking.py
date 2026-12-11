from app.processing.chunking import MIN_TAIL_WORDS, OVERLAP_WORDS, TARGET_WORDS, chunk_pages


def words(n: int, sentence_every: int = 0) -> str:
    return " ".join(f"w{i}." if sentence_every and i % sentence_every == sentence_every - 1 else f"w{i}" for i in range(n))


def test_short_pages_become_one_chunk_each_and_never_cross_pages():
    chunks = chunk_pages(["alpha beta gamma.", "delta epsilon."])
    assert [(c.page_number, c.chunk_index, c.text) for c in chunks] == [(1, 0, "alpha beta gamma."), (2, 1, "delta epsilon.")]


def test_empty_pages_produce_no_chunks_but_keep_page_numbers():
    chunks = chunk_pages(["", "   \n ", "only page three"])
    assert [(c.page_number, c.text) for c in chunks] == [(3, "only page three")]


def test_offsets_point_at_the_stored_page_text():
    page = "  Leading space.\n" + words(500, sentence_every=17)
    for chunk in chunk_pages([page]):
        assert page[chunk.char_start:chunk.char_end] == chunk.text


def test_long_pages_are_covered_with_overlap_and_bounded_size():
    page = words(1000, sentence_every=23)
    chunks = chunk_pages([page])
    assert len(chunks) > 1
    seen = set()
    for c in chunks:
        tokens = c.text.split()
        assert len(tokens) <= TARGET_WORDS + MIN_TAIL_WORDS
        seen.update(tokens)
    assert seen == set(page.split())  # every word is in some chunk
    first, second = chunks[0].text.split(), chunks[1].text.split()
    assert set(first[-OVERLAP_WORDS:]) & set(second[:OVERLAP_WORDS])  # consecutive chunks overlap


def test_chunks_prefer_to_end_at_a_sentence():
    chunks = chunk_pages([words(600, sentence_every=20)])
    assert all(c.text.endswith(".") for c in chunks)


def test_a_short_remainder_is_folded_into_the_last_chunk():
    chunks = chunk_pages([words(TARGET_WORDS + MIN_TAIL_WORDS - 5)])
    assert len(chunks) == 1
