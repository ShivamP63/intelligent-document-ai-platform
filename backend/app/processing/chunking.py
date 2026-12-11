"""Split extracted pages into passages for search and, later, embeddings and cited answers.

A chunk never crosses a page boundary, so every search hit and every citation points at exactly
one page. Chunks overlap a little so a sentence cut at a boundary still appears whole in one of
them, and they end at a sentence boundary when one is near. Offsets refer to the page's stored
text, so a hit can be located precisely in the reader.
"""
import re
from dataclasses import dataclass

CHUNKER_VERSION = "pages-v1"
TARGET_WORDS = 180   # roughly 230-260 tokens: well inside small embedding models' 512-token limit
OVERLAP_WORDS = 30
MIN_TAIL_WORDS = 40  # a shorter remainder is folded into the previous chunk
SENTENCE_END = re.compile(r"[.!?:;][\"')\]]*$")
WORD = re.compile(r"\S+")


@dataclass(frozen=True)
class Chunk:
    page_number: int
    chunk_index: int  # position within the document, across pages
    char_start: int
    char_end: int
    text: str


def _windows(words: list[re.Match]) -> list[tuple[int, int]]:
    """Word-index ranges [start, end) covering the page."""
    spans, start, n = [], 0, len(words)
    while start < n:
        end = min(start + TARGET_WORDS, n)
        if n - end < MIN_TAIL_WORDS:
            end = n
        else:
            # Prefer to stop after a sentence, looking back at most a third of the window.
            for candidate in range(end, start + (2 * TARGET_WORDS) // 3, -1):
                if SENTENCE_END.search(words[candidate - 1].group()):
                    end = candidate
                    break
        spans.append((start, end))
        if end == n:
            break
        start = max(end - OVERLAP_WORDS, start + 1)
    return spans


def chunk_pages(pages: list[str]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page_number, text in enumerate(pages, start=1):
        words = list(WORD.finditer(text))
        for start, end in _windows(words):
            char_start, char_end = words[start].start(), words[end - 1].end()
            chunks.append(Chunk(page_number, len(chunks), char_start, char_end, text[char_start:char_end]))
    return chunks
