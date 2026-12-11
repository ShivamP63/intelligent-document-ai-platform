# Document-type classifier: data and training

The app predicts which of four kinds of Federal Register document an uploaded PDF is. This
folder holds everything needed to rebuild the model from scratch; the trained model and its
model card live in `app/ml/artifacts/`.

## Labels

Each label is the document type assigned by the Federal Register itself, so no hand labelling
is involved.

| Label | Federal Register type | What it is |
|---|---|---|
| `rule` | Rule | A final regulation, or an amendment, correction or delay of one |
| `proposed_rule` | Proposed Rule | A regulation proposed for public comment |
| `notice` | Notice | Meetings, applications, decisions, information collections and other announcements |
| `presidential_document` | Presidential Document | Executive orders, proclamations, memoranda and other presidential documents |

## Data

- **Source:** the [Federal Register API](https://www.federalregister.gov/developers/documentation/api/v1),
  with texts downloaded from the Government Publishing Office (govinfo.gov). These are works of
  the US government and in the public domain.
- **Sample:** for each type and each month of 2024 and 2025, up to 30 documents chosen with a
  fixed seed from those of 1 to 50 pages (the app's upload limit). Presidential documents are
  fewer than 30 in some months, so that class is smaller.
- **Split by publication date:** train January 2024 to June 2025, validation July to September
  2025, test October to December 2025. The model is evaluated only on documents published
  after everything it learned from, which is how it is used.
- **`data/manifest.csv`** lists every document, its label, split and source URLs, and the
  SHA-256 of its text, so a rebuilt dataset is checked against the original.
- Exact duplicate texts (after cleaning) and texts under 200 characters are dropped; the model
  card records how many.

## Label leakage

Federal Register documents state their own type in publishing metadata: section headings such
as `[Proposed Rules]`, running page headers, section boilerplate, the `ACTION: Final rule.` line,
and printer's marks whose file names encode the section. `app/ml/preprocess.py` removes all of
it, with the same code used in training and for every prediction in the app. `train.py`
refuses to train if any of these markers survive cleaning, and it reports what the same model
would appear to score with the metadata left in.

## Model

TF-IDF over words and two-word phrases (letters only, so dates and docket numbers are ignored),
then logistic regression with balanced class weights. The regularisation strength `C` is chosen
on the validation months; the final model is refitted on train and validation together and
evaluated once on the test months, against a majority-class baseline. Some test documents are
also downloaded as PDFs and run through the app's own text extraction, to check that uploads
are classified like the plain text the model was trained on.

**Recognition.** The mean TF-IDF vector of each class (its centroid) is stored with the model. A
document whose cosine similarity to the nearest centroid is below the 1st percentile of the
validation documents (measured with a model that never saw them) is reported as not recognised.

The model is saved as JSON (vocabulary, IDF weights, coefficients) rather than a pickle, so
loading it cannot run code; `train.py` checks that the saved model reproduces the trained one
exactly, and the app checks the file's SHA-256 against the model card before using it.

## Rebuild

From `backend/`, with the dev dependencies installed:

```bash
python -m training.fetch_dataset      # download the texts in data/manifest.csv (cached in training/.cache/)
python -m training.train              # train, evaluate, write app/ml/artifacts/
```

`python -m training.fetch_dataset --build-manifest` samples a new manifest from the API; only
do that for a new model version.

## Limitations

- It only knows these four types. A document whose wording is less similar to the class
  centroids than 99% of validation documents is shown as "not recognised" instead of labelled,
  and predictions under 60% confidence are marked uncertain. The "not recognised" check was only
  sanity-tested on eight short hand-written documents (`data/other_documents/`); its real
  false-negative rate on other kinds of document is unmeasured, and long documents that borrow
  government language (a policy memo, a legal brief) may pass it and receive a label.
- Notices are far more common than the other types in reality, but the sample is close to
  balanced, so the test scores describe a balanced mix rather than a day's real publications.
- Scanned PDFs are not supported (the app rejects them before classification).
