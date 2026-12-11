"""Build or re-download the Federal Register document-type dataset.

    python -m training.fetch_dataset --build-manifest   # sample documents, write data/manifest.csv
    python -m training.fetch_dataset                    # download the texts listed in the manifest

Federal Register documents are works of the US government and in the public domain. Texts are
cached in training/.cache/ (not committed); the manifest pins each text's SHA-256, so a later
download that differs is reported instead of silently changing the dataset.
"""
import argparse
import csv
import hashlib
import json
import random
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "data" / "manifest.csv"
TEXT_CACHE = ROOT / ".cache" / "text"
API = "https://www.federalregister.gov/api/v1/documents.json"
USER_AGENT = "docai-dataset-builder/1.0"

# Federal Register document type → label used by the model.
TYPES = {"RULE": "rule", "PRORULE": "proposed_rule", "NOTICE": "notice", "PRESDOCU": "presidential_document"}
PER_CLASS_PER_MONTH = 30
MAX_PAGES = 50  # the app's upload limit
SEED = 20261211
FIELDS = ["document_number", "label", "publication_date", "split", "page_length", "raw_text_url", "pdf_url", "text_sha256"]


def months():
    for year in (2024, 2025):
        for month in range(1, 13):
            yield year, month


def split_for(year: int, month: int) -> str:
    # Split by time, so the model is always evaluated on documents newer than its training data.
    if (year, month) <= (2025, 6):
        return "train"
    return "validation" if month <= 9 else "test"


def get(url: str, attempts: int = 4) -> bytes:
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def list_month(doc_type: str, year: int, month: int) -> list[dict]:
    last_day = (31, 29 if year % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[month - 1]
    params = [
        ("per_page", "1000"), ("order", "oldest"), ("conditions[type][]", doc_type),
        ("conditions[publication_date][gte]", f"{year}-{month:02d}-01"),
        ("conditions[publication_date][lte]", f"{year}-{month:02d}-{last_day}"),
    ] + [("fields[]", f) for f in ("document_number", "publication_date", "page_length", "raw_text_url", "pdf_url")]
    url, results = f"{API}?{urllib.parse.urlencode(params)}", []
    while url:
        page = json.loads(get(url))
        results += page.get("results", [])
        url = page.get("next_page_url")
    return results


def build_manifest() -> list[dict]:
    rows = []
    for year, month in months():
        for doc_type, label in TYPES.items():
            docs = [d for d in list_month(doc_type, year, month)
                    if d.get("raw_text_url") and d.get("pdf_url") and 1 <= (d.get("page_length") or 0) <= MAX_PAGES]
            docs.sort(key=lambda d: d["document_number"])
            chosen = random.Random(f"{SEED}-{label}-{year}-{month}").sample(docs, min(PER_CLASS_PER_MONTH, len(docs)))
            rows += [{"document_number": d["document_number"], "label": label, "publication_date": d["publication_date"],
                      "split": split_for(year, month), "page_length": d["page_length"],
                      "raw_text_url": d["raw_text_url"], "pdf_url": d["pdf_url"], "text_sha256": ""} for d in chosen]
            print(f"{year}-{month:02d} {label:22} {len(chosen):3} of {len(docs)}", flush=True)
    rows.sort(key=lambda r: (r["publication_date"], r["document_number"]))
    return rows


def extract_text(page: bytes) -> str:
    """The raw-text endpoint wraps the document in HTML; keep only the <pre> body."""
    body = page.decode("utf-8", errors="replace")
    match = re.search(r"<pre>(.*)</pre>", body, re.DOTALL)
    return match.group(1) if match else body


def govinfo_url(row: dict) -> str:
    # The Government Publishing Office serves the same text and is much faster than the API host.
    return f"https://www.govinfo.gov/content/pkg/FR-{row['publication_date']}/html/{row['document_number']}.htm"


def download(row: dict) -> tuple[dict, str | None]:
    path = TEXT_CACHE / f"{row['document_number']}.txt"
    if not path.exists():
        try:
            page = get(govinfo_url(row), attempts=2)
        except Exception:
            page = get(row["raw_text_url"])
        path.write_text(extract_text(page), encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if row["text_sha256"] and row["text_sha256"] != digest:
        return row, f"{row['document_number']}: text differs from the manifest"
    row["text_sha256"] = digest
    return row, None


def read_manifest() -> list[dict]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_manifest(rows: list[dict]) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build-manifest", action="store_true", help="sample a new manifest from the API")
    args = parser.parse_args()

    if args.build_manifest:
        write_manifest(build_manifest())
    rows = read_manifest()
    TEXT_CACHE.mkdir(parents=True, exist_ok=True)
    problems = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for n, (_, problem) in enumerate(pool.map(download, rows), start=1):
            if problem:
                problems.append(problem)
            if n % 200 == 0:
                print(f"downloaded {n}/{len(rows)}", flush=True)
    write_manifest(rows)
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"{len(rows)} documents, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
