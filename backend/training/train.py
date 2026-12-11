"""Train and evaluate the document-type classifier, then write the model the app serves.

    python -m training.fetch_dataset          # once: download the texts in data/manifest.csv
    python -m training.train [--pdf-check 40]

Steps: clean every text with the app's own preprocessing; refuse to train if any label-revealing
publishing metadata survives cleaning; drop exact duplicates; choose the regularisation strength
on the validation months; refit on train + validation; evaluate once on the test months. Writes
app/ml/artifacts/<version>.json.gz (weights, no pickle) and <version>.card.json (metrics).
"""
import argparse
import gzip
import hashlib
import json
import random
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.pipeline import Pipeline

from sklearn.preprocessing import normalize

from app.ml.classifier import ARTIFACTS, LABEL_NAMES, LOW_CONFIDENCE_BELOW, VECTORIZER_SETTINGS, load_model
from app.ml.classifier import LoadedModel
from app.ml.preprocess import LEAK_MARKERS, MAX_CHARS, clean_text
from training.fetch_dataset import MANIFEST, TEXT_CACHE, get, read_manifest

VERSION = "document-type-v1"
LABELS = list(LABEL_NAMES)
C_GRID = [0.5, 2.0, 8.0, 32.0]
MIN_CHARS = 200
SIMILARITY_PERCENTILE = 1  # below the 1st percentile of validation documents counts as unfamiliar
OTHER_DOCUMENTS = Path(__file__).resolve().parent / "data" / "other_documents"
PDF_CACHE = TEXT_CACHE.parent / "pdf"


def make_pipeline(c: float) -> Pipeline:
    return Pipeline([
        ("tfidf", TfidfVectorizer(**VECTORIZER_SETTINGS)),
        # scikit-learn 1.10 replaces C with alpha = 1 / C (identical results); C is kept in reports.
        ("model", LogisticRegression(alpha=1 / c, class_weight="balanced", max_iter=3000)),
    ])


def load_dataset(clean=clean_text):
    rows, kept, seen, dropped = read_manifest(), [], set(), Counter()
    for row in rows:
        text = clean((TEXT_CACHE / f"{row['document_number']}.txt").read_text(encoding="utf-8"))
        if len(text) < MIN_CHARS:
            dropped["shorter than 200 characters after cleaning"] += 1
            continue
        digest = hashlib.sha256(text.encode()).hexdigest()
        if digest in seen:
            dropped["exact duplicate text"] += 1
            continue
        seen.add(digest)
        kept.append({**row, "text": text})
    return rows, kept, dropped


def audit_leaks(docs) -> None:
    leaks = [(d["document_number"], m) for d in docs for m in set(LEAK_MARKERS.findall(d["text"]))]
    if leaks:
        for doc, marker in leaks[:20]:
            print(f"leak: {doc} still contains {marker!r}", file=sys.stderr)
        sys.exit(f"{len(leaks)} label-revealing markers survived cleaning; fix app/ml/preprocess.py")


def scores(y_true, y_pred) -> dict:
    report = classification_report(y_true, y_pred, labels=LABELS, output_dict=True, zero_division=0)
    return {
        "accuracy": round(accuracy_score(y_true, y_pred), 4),
        "macro_f1": round(f1_score(y_true, y_pred, labels=LABELS, average="macro", zero_division=0), 4),
        "per_class": {label: {k: round(report[label][k], 4) for k in ("precision", "recall", "f1-score")}
                      | {"support": int(report[label]["support"])} for label in LABELS},
        "confusion_matrix": {"labels": LABELS, "rows_are": "true label", "matrix": confusion_matrix(y_true, y_pred, labels=LABELS).tolist()},
    }


def centroids(pipeline: Pipeline, texts: list[str], labels: list[str]) -> np.ndarray:
    """Unit-length mean TF-IDF vector of each class, in the model's class order."""
    vectors, y = pipeline.named_steps["tfidf"].transform(texts), np.array(labels)
    classes = pipeline.named_steps["model"].classes_
    return normalize(np.vstack([np.asarray(vectors[y == c].mean(axis=0)) for c in classes]))


def export(pipeline: Pipeline, class_centroids: np.ndarray, threshold: float) -> bytes:
    vec, model = pipeline.named_steps["tfidf"], pipeline.named_steps["model"]
    vocabulary = sorted(vec.vocabulary_, key=vec.vocabulary_.get)
    payload = {
        "version": VERSION,
        "classes": model.classes_.tolist(),
        "vocabulary": vocabulary,
        "idf": [float(x) for x in vec.idf_],
        "coef": model.coef_.tolist(),
        "intercept": model.intercept_.tolist(),
        "centroids": class_centroids.tolist(),
        "similarity_threshold": threshold,
    }
    return gzip.compress(json.dumps(payload, separators=(",", ":")).encode(), mtime=0)


def pdf_check(pipeline: Pipeline, test_docs, count: int) -> dict:
    """Run some test documents through the app's own PDF extraction, as an uploaded file would be."""
    import logging
    from app.processing.pdf import extract_pages

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # font warnings on government PDFs; text is unaffected

    PDF_CACHE.mkdir(parents=True, exist_ok=True)
    by_label = {label: [d for d in test_docs if d["label"] == label] for label in LABELS}
    rng = random.Random(VERSION)
    sample = [d for label in LABELS for d in rng.sample(by_label[label], min(count // len(LABELS), len(by_label[label])))]
    agree = correct = checked = 0
    skipped = Counter()
    for doc in sample:
        path = PDF_CACHE / f"{doc['document_number']}.pdf"
        if not path.exists():
            path.write_bytes(get(doc["pdf_url"]))
        try:
            text = clean_text(" ".join(extract_pages(path.read_bytes())))
        except Exception as error:  # the app would reject this upload
            skipped[getattr(error, "detail", type(error).__name__)] += 1
            continue
        leaked = set(LEAK_MARKERS.findall(text))
        if leaked:
            sys.exit(f"leak in PDF text of {doc['document_number']}: {leaked}")
        predicted = pipeline.predict([text])[0]
        checked += 1
        correct += predicted == doc["label"]
        agree += predicted == pipeline.predict([doc["text"]])[0]
    return {"documents": checked, "accuracy": round(correct / checked, 4) if checked else None,
            "agreement_with_text_path": round(agree / checked, 4) if checked else None, "skipped": dict(skipped)}


def other_documents_check(model: LoadedModel) -> dict:
    """How the app would present each hand-written non-Federal-Register document."""
    results = []
    for path in sorted(OTHER_DOCUMENTS.glob("*.txt")):
        text = clean_text(path.read_text(encoding="utf-8"))
        similarity = float(model.similarity([text])[0])
        confidence = float(model.pipeline.predict_proba([text]).max())
        outcome = ("not recognised" if similarity < model.similarity_threshold
                   else "uncertain" if confidence < LOW_CONFIDENCE_BELOW else "presented as a confident label")
        results.append({"document": path.stem, "outcome": outcome, "similarity": round(similarity, 4), "confidence": round(confidence, 4)})
    return {"documents": len(results), "outcomes": dict(Counter(r["outcome"] for r in results)), "details": results,
            "note": "hand-written documents in training/data/other_documents; a sanity check, not a benchmark"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf-check", type=int, default=40, help="test documents to also run through PDF extraction (0 to skip)")
    args = parser.parse_args()

    rows, docs, dropped = load_dataset()
    audit_leaks(docs)
    split = {name: [d for d in docs if d["split"] == name] for name in ("train", "validation", "test")}
    xy = {name: ([d["text"] for d in part], [d["label"] for d in part]) for name, part in split.items()}

    tuning = []
    for c in C_GRID:
        candidate = make_pipeline(c).fit(*xy["train"])
        f1 = f1_score(xy["validation"][1], candidate.predict(xy["validation"][0]), average="macro")
        tuning.append({"C": c, "validation_macro_f1": round(f1, 4)})
        print(f"C={c:<5} validation macro F1 {f1:.4f}", flush=True)
    best_c = max(tuning, key=lambda t: t["validation_macro_f1"])["C"]

    validation_model = make_pipeline(best_c).fit(*xy["train"])
    validation = scores(xy["validation"][1], validation_model.predict(xy["validation"][0]))
    # The "recognised" cut-off is set on the validation months with a model that never saw them.
    validation_view = LoadedModel(validation_model, centroids(validation_model, *xy["train"]), 0.0)
    threshold = float(np.percentile(validation_view.similarity(xy["validation"][0]), SIMILARITY_PERCENTILE))

    final = make_pipeline(best_c).fit(xy["train"][0] + xy["validation"][0], xy["train"][1] + xy["validation"][1])
    test_x, test_y = xy["test"]
    test = scores(test_y, final.predict(test_x))

    majority = Counter(xy["train"][1] + xy["validation"][1]).most_common(1)[0][0]
    baseline = scores(test_y, [majority] * len(test_y))

    probabilities = final.predict_proba(test_x)
    confidence = probabilities.max(axis=1)
    predicted = final.classes_[probabilities.argmax(axis=1)]
    sure = confidence >= LOW_CONFIDENCE_BELOW
    confidence_report = {
        "threshold": LOW_CONFIDENCE_BELOW,
        "share_below_threshold": round(float((~sure).mean()), 4),
        "accuracy_at_or_above": round(float((predicted[sure] == np.array(test_y)[sure]).mean()), 4) if sure.any() else None,
        "accuracy_below": round(float((predicted[~sure] == np.array(test_y)[~sure]).mean()), 4) if (~sure).any() else None,
    }

    # What the same model would appear to score if the publishing metadata were left in.
    _, raw_docs, _ = load_dataset(clean=lambda t: " ".join(t.split())[:MAX_CHARS])
    raw = {name: [d for d in raw_docs if d["split"] == name] for name in ("train", "validation", "test")}
    leaky = make_pipeline(best_c).fit([d["text"] for d in raw["train"] + raw["validation"]], [d["label"] for d in raw["train"] + raw["validation"]])
    leaky_f1 = f1_score([d["label"] for d in raw["test"]], leaky.predict([d["text"] for d in raw["test"]]), average="macro")

    final_centroids = centroids(final, xy["train"][0] + xy["validation"][0], xy["train"][1] + xy["validation"][1])
    served = LoadedModel(final, final_centroids, threshold)
    test_recognised = served.similarity(test_x) >= threshold
    recognition = {
        "similarity_threshold": round(threshold, 4),
        "how_set": f"{SIMILARITY_PERCENTILE}st percentile of validation documents' similarity to the nearest class centroid (train-only model)",
        "test_documents_not_recognised": round(float((~test_recognised).mean()), 4),
        "other_documents": other_documents_check(served),
    }

    artifact = export(final, final_centroids, threshold)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    model_path = ARTIFACTS / f"{VERSION}.json.gz"
    model_path.write_bytes(artifact)
    reloaded = load_model(model_path)
    drift = np.abs(reloaded.pipeline.predict_proba(test_x) - probabilities).max()
    sim_drift = np.abs(reloaded.similarity(test_x) - served.similarity(test_x)).max()
    if (reloaded.pipeline.predict(test_x) != final.predict(test_x)).any() or drift > 1e-9 or sim_drift > 1e-9:
        sys.exit(f"exported model does not reproduce the trained model (probability {drift}, similarity {sim_drift})")

    card = {
        "version": VERSION,
        "task": "Federal Register document type",
        "trained_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "artifact": model_path.name,
        "artifact_sha256": hashlib.sha256(artifact).hexdigest(),
        "labels": LABEL_NAMES,
        "dataset": {
            "source": "Federal Register API (federalregister.gov), US government works in the public domain",
            "manifest": str(MANIFEST.relative_to(MANIFEST.parents[2])).replace("\\", "/"),
            "manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
            "sampled": len(rows),
            "dropped": dict(dropped),
            "splits": {name: {"documents": len(part), "published": f"{min(d['publication_date'] for d in part)} to {max(d['publication_date'] for d in part)}",
                              "per_class": dict(sorted(Counter(d["label"] for d in part).items()))} for name, part in split.items()},
            "leak_audit": "no label-revealing publishing metadata found after cleaning",
        },
        "settings": {"alpha": 1 / best_c, "vectorizer": {k: (v.__name__ if isinstance(v, type) else v) for k, v in VECTORIZER_SETTINGS.items()}, "model": "LogisticRegression(class_weight='balanced')",
                     "C": best_c, "tuning": tuning, "max_chars": MAX_CHARS, "features": len(final.named_steps["tfidf"].vocabulary_),
                     "scikit_learn": sklearn.__version__},
        "metrics": {
            "validation": validation,
            "test": test,
            "test_majority_class_baseline": {"predicts": majority, "accuracy": baseline["accuracy"], "macro_f1": baseline["macro_f1"]},
            "test_confidence": confidence_report,
            "recognition": recognition,
            "test_if_metadata_not_removed": {"macro_f1": round(leaky_f1, 4),
                                             "note": "same model trained and tested without cleaning; shows how much the metadata would inflate the score"},
        },
    }
    if args.pdf_check:
        card["metrics"]["test_pdf_path"] = pdf_check(final, split["test"], args.pdf_check)
    (ARTIFACTS / f"{VERSION}.card.json").write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({k: card["metrics"][k] for k in card["metrics"] if k not in ("validation",)}, indent=1)[:4000])
    print(f"wrote {model_path} ({len(artifact) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
