# Answer evaluation

Scores the answers from `POST /api/questions` on real documents with known answers. Every question goes
through the app's own answer service: retrieval, prompt, citation checks and fallbacks.

## The set

- **Corpus and answerable questions:** the retrieval evaluation's 40 Federal Register PDFs and its 40
  questions with known answer pages (see [../README.md](../README.md)).
- **Expected facts** (`expected.jsonl`): for each question, the facts a correct answer must state, as groups
  of phrases (every group must appear, any phrase in a group will do, whole words, case ignored). The
  script refuses to run unless every question's facts are on its labelled page. This is a lenient automatic
  check of content, not a judgement of wording.
- **Unanswerable questions** (`unanswerable.jsonl`): 14 questions the corpus does not answer. Some are
  unrelated (Jupiter's moons); some are close to a document but not answered by it (the boiling point of a
  chemical a DEA notice regulates, the salary of a company a lawsuit names). Each lists phrases that would
  hold the answer, and the script refuses to run if any appears anywhere in the corpus. That check caught
  three drafted questions, which were replaced.

## Metrics

- `retrieval_success`: the correct page is among the five passages given to the model.
- `answer_correct`: the answer states every expected fact.
- `citation_correct`: at least one citation is a page holding the answer.
- `correct_and_grounded`: correct, and every expected fact is also in the passages it cites.
- `wrongly_declined`: answerable questions answered "not in your documents".
- `correctly_declined`: unanswerable questions answered "not in your documents".
- Latency, and tokens per model call (Groq's free plan is limited by tokens).

## Running it

```bash
# from backend/, with an empty PostgreSQL database you can wipe
python -m evaluation.answers.evaluate --database-url postgresql+psycopg://user:pass@localhost:5432/docai_eval --model none
GROQ_API_KEY=... python -m evaluation.answers.evaluate --database-url ... --model groq
```

With Groq, the run is paced to stay under the free plan's tokens per minute and waits when Groq answers
429, so a rate-limited question is never scored as a quoted answer. 54 questions at about 2,000 tokens
each use roughly half of the free plan's daily tokens. Results go to `results/<method>.json`, with every
question's answer, citations and scores.

## Results

Same corpus (1,573 chunks), 40 answerable and 14 unanswerable questions, prompt `answer-v1`, five passages,
not-found cut-off 0.55, 2026-12-11:

| Method | Retrieval success | Answer correct | Citation correct | Correct and grounded | Correctly declined (of 14) | Wrongly declined (of 40) | Median latency |
|---|---|---|---|---|---|---|---|
| Quoted sentences (no language model) | 0.925 | 0.675 | 0.800 | 0.675 | 2 (0.143) | 0 | 0.88 s |
| **Groq `openai/gpt-oss-120b`** (free plan, low reasoning effort) | 0.925 | **0.775** | **0.875** | **0.775** | **14 (1.000)** | 3 (0.075) | 0.51 s |

Groq used 1,557 tokens per question on average (at most 1,886), so the free plan's 200,000 tokens a day
allow roughly 125 questions a day across all users. 52 of 54 questions reached the model; the 2 below the
cut-off were declined without a call.

Reading the Groq results (every answer is in `results/groq-gpt-oss-120b.json`):

- **Refusals work.** All 14 unanswerable questions were declined, including the hard ones close to a
  document (a chemical's boiling point, a company's executive salary), where the quoted baseline quoted
  something every time.
- **9 answerable questions were scored wrong. Reading them by hand:**
  - 2 are right but missed by the lenient check: "80 %" written with a space (q01), and "no significant
    difference" (q16). The scores above are left as the script computed them.
  - 4 are real mistakes despite citing the right page: "within about 2.5%" instead of 1% (q04), "as soon
    as you discover" instead of within three months (q24), 45 days instead of 30 (q26), and the remaining
    BEAD funding instead of non-deployment funds (q37). Citations make these checkable, which is why the
    app says to check the cited pages, but they show the model can misread a correct passage.
  - 2 were declined because retrieval missed the page (q07, q23): the right outcome given the passages.
  - 1 was declined although the page was retrieved (q13).
- Compared with quoting: answers +0.100, citations +0.075, refusals 14 of 14 against 2 of 14, at the
  cost of sending passages to Groq and of occasional misreadings.

Reading the quoted baseline:

- Retrieval is not the bottleneck: the right page reaches the passages for 37 of 40 questions. Quoting
  fails mostly at choosing the sentence: it states the expected fact for 27, and cites the right page
  for 32, because the closest sentence is often near the answer, not the answer.
- It cannot recognise unanswerable questions: it always finds something to quote. Only the similarity
  cut-off declines questions, and only the two most unrelated ones (Jupiter, a hurricane).
- **The cut-off.** The closest passage scored 0.649 or more for every answerable question but 0.522 to 0.750 for
  the unanswerable ones, so no cut-off separates them. Short, general questions also score low ("When are
  comments due?" scored 0.608 against a page that answers it, in the tests), so it is set at 0.55 to avoid
  turning away real questions; the model's NOT_FOUND catches the rest (14 of 14 with Groq).
