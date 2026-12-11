# Retrieval evaluation

A fixed set of questions with known answer pages, used to score every retrieval method this project
adds: keyword, semantic and hybrid search now, then the pages that M4's answers cite.
Using the same questions each time is what makes the methods comparable. Cited answers are scored on
the same corpus and questions in [answers/](answers/README.md).

## The set

- **Corpus** (`retrieval/corpus.csv`): 40 Federal Register PDFs from the classifier's held-out test months
  (October to December 2025), all four document types, 259 pages. They are US government works in the public
  domain. Each PDF is pinned by SHA-256 and downloaded from govinfo.gov on first run into
  `training/.cache/pdf/` (not committed).
- **Questions** (`retrieval/questions.jsonl`): 40 questions about 9 of those documents, written by hand from
  their text. Each names the document, the page holding the answer, and an `evidence` phrase copied from that
  page. The other 31 documents are distractors.
  - `keyword` (22): the question reuses the document's wording, as someone searching for a known phrase would.
  - `paraphrase` (18): the question says it in other words ("hook helicopters use to carry loads" for a
    "cargo hook"). This is what semantic search should help with.
- **Correct** means a result's document and page contain the evidence phrase. The script refuses to run if
  any phrase is missing from its labelled page, and pages of the same document that also contain the
  phrase count as correct too.

## Running it

```bash
# from backend/, with an empty PostgreSQL database you can wipe (it refuses to use one that holds users)
python -m evaluation.retrieval.evaluate --database-url postgresql+psycopg://user:pass@localhost:5432/docai_eval
```

It extracts and chunks the PDFs with the app's own code, embeds the chunks with the app's own job step
(the model files must be present: `python -m app.embeddings.download`), loads them for one evaluation
user, runs each method and writes `retrieval/results/<method>.json` (keyword, semantic, hybrid) with
per-question ranks. Embedding the 1,573 chunks took 254 s on one CPU thread of a laptop.

## Metrics

- `hit@k`: share of questions whose correct page is in the top k results (results are one per page).
- `mrr@10`: mean of 1/rank of the first correct page, 0 if it is not in the top 10.

## Results

All methods, same 40 questions, same corpus (1,573 chunks), 2026-12-11:

| Method | hit@1 | hit@3 | hit@5 | hit@10 | MRR@10 | No results |
|---|---|---|---|---|---|---|
| Keyword, every word | 0.450 | 0.450 | 0.450 | 0.450 | 0.450 | 22 of 40 |
| Keyword, any word | 0.400 | 0.650 | 0.700 | 0.825 | 0.544 | 0 of 40 |
| **Semantic** (BGE-small-en-v1.5, cosine) | **0.675** | **0.900** | **0.925** | **0.975** | **0.794** | 0 of 40 |
| Hybrid (any-word keyword + semantic, RRF k = 60) | 0.625 | 0.800 | 0.850 | 0.900 | 0.726 | 0 of 40 |

By question style (hit@5): semantic search finds 0.909 of `keyword` questions and 0.944 of
`paraphrase` questions; hybrid finds 0.909 and 0.778.

What this shows: semantic search is better than keyword search on both styles, not only on reworded
questions. Hybrid search equals semantic on `keyword` questions but loses on `paraphrase` ones: there
the keyword list mostly ranks wrong pages, and fusion gives them as much weight as the semantic list.
So the app searches by meaning by default, offers exact words as a choice, and keeps hybrid in the API
only. Weighting the two lists, or keyword search in every-word mode, might change this; that was not
tuned here, to avoid fitting 40 questions.

### Keyword search detail

Keyword search (PostgreSQL full-text search, English stemming), 40 questions:

| Mode | hit@1 | hit@3 | hit@5 | hit@10 | MRR@10 | No results |
|---|---|---|---|---|---|---|
| `all` (every word must appear; the search box) | 0.450 | 0.450 | 0.450 | 0.450 | 0.450 | 22 of 40 |
| `any` (at least one word, ranked) | 0.400 | 0.650 | 0.700 | 0.825 | 0.544 | 0 of 40 |

By question style (hit@5): `all` finds 0.818 of `keyword` questions and 0.000 of `paraphrase`
questions; `any` finds 0.818 and 0.556.

What this shows: requiring every word is precise when it matches but finds nothing for most questions
asked in plain language, and nothing at all for reworded ones. Matching any word always returns
something, but ranks the right page first less often.

## Limitations

- 40 questions over 9 documents is enough to compare methods, not to give tight estimates: one question
  is 2.5 percentage points.
- I wrote the questions, so their wording reflects one person's phrasing. They were written and
  committed (PR #8) before any semantic method was tried, so they were not tuned to favour one.
- Semantic results are for one model (BGE-small-en-v1.5, English) on Federal Register text; other
  kinds of documents may score differently.
- Page-level only: it checks that the right page is found, not that the best passage on it is.
