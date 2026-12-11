import hashlib
from io import BytesIO
import pytest
from reportlab.pdfgen import canvas
from app.ml import classifier
from app.ml.classifier import LABEL_NAMES, NotEnoughText, classify, model_card
from app.ml.preprocess import LEAK_MARKERS, clean_text
from test_documents import upload
from conftest import run_jobs

PROPOSED_RULE = [
    "ENVIRONMENTAL PROTECTION AGENCY 40 CFR Part 52",
    "Air Plan Approval; State Implementation Plan Revisions",
    "AGENCY: Environmental Protection Agency (EPA).",
    "SUMMARY: The Environmental Protection Agency is proposing to approve revisions",
    "to the State Implementation Plan submitted by the State. We are proposing this",
    "action under the Clean Air Act and invite comments on the proposal.",
    "DATES: Comments must be received on or before February 2, 2026.",
    "ADDRESSES: Submit your comments, identified by Docket ID No. EPA-R05-OAR-2025-0001,",
    "at https://www.regulations.gov. Follow the online instructions for submitting comments.",
    "Public participation: the EPA will consider all comments received in developing a final",
    "action. List of Subjects in 40 CFR Part 52: Environmental protection, Air pollution control.",
]


def text_pdf(lines: list[str]) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    for n, line in enumerate(lines):
        pdf.drawString(60, 760 - 16 * n, line)
    pdf.save()
    return buffer.getvalue()


def test_cleaning_removes_label_revealing_metadata():
    raw = """[Federal Register Volume 90, Number 247 (Wednesday, December 31, 2025)]
[Proposed Rules]
[Pages 61356-61361]
\x00========================
\x00Proposed Rules
This section of the FEDERAL REGISTER contains notices to the public of the proposed issuance
of rules and regulations. The purpose of these notices is to give interested persons an
opportunity to participate in the rule making prior to the adoption of the final rules.
  Federal Register / Vol. 90, No. 247 / Wednesday, December 31, 2025 /
Proposed Rules
[[Page 61356]]
VerDate Sep<11>2014 16:28 Dec 30, 2025 Jkt 268001 PO 00000 Frm 00001 Fmt 4700 Sfmt 4702 E:\\FR\\FM\\31DEP1.SGM 31DEP1
AGENCY: Environmental Protection Agency (EPA).
ACTION: Proposed rule.
SUMMARY: The EPA is proposing to grant a vari-
ance for the site.
[FR Doc. 2025-24134 Filed 12-30-25; 8:45 am]
BILLING CODE 6560-50-P"""
    cleaned = clean_text(raw)
    assert LEAK_MARKERS.findall(cleaned) == []
    assert "proposed rule." not in cleaned.lower()
    assert "31DEP1" not in cleaned
    assert cleaned.startswith("AGENCY: Environmental Protection Agency (EPA). SUMMARY:")
    assert "variance for the site" in cleaned  # words broken across lines are joined


def test_cleaning_handles_header_and_citation_variants():
    text = ("Federal Register / Vol. 89 , No. 70 / Wednesday, April 10, 2024 / Proclamation 10714 of April 5, 2024 "
            "This corrects FR Doc. 2024-01234, published January 9, 2024.\n[FR Doc. 2024-07777 Filed 4-9-24; 8:45 am]")
    cleaned = clean_text(text)
    assert LEAK_MARKERS.findall(cleaned) == []
    assert cleaned.startswith("Proclamation 10714")
    assert "FR Doc. 2024-01234" in cleaned  # a citation inside the text is content and is kept


def test_model_file_matches_its_card():
    card = model_card()
    data = (classifier.ARTIFACTS / card["artifact"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == card["artifact_sha256"]
    test = card["metrics"]["test"]
    total = sum(sum(row) for row in test["confusion_matrix"]["matrix"])
    assert total == card["dataset"]["splits"]["test"]["documents"]
    assert set(test["per_class"]) == set(LABEL_NAMES)


def test_classify_returns_a_known_label_with_scores():
    prediction = classify("\n".join(PROPOSED_RULE))
    assert prediction.label in LABEL_NAMES
    assert set(prediction.scores) == set(LABEL_NAMES)
    assert prediction.confidence == max(prediction.scores.values())
    assert abs(sum(prediction.scores.values()) - 1) < 1e-3


def test_unrelated_documents_are_not_presented_as_confident_labels():
    from pathlib import Path
    folder = Path(__file__).resolve().parents[1] / "training" / "data" / "other_documents"
    for path in sorted(folder.glob("*.txt")):
        prediction = classify(path.read_text(encoding="utf-8"))
        assert not prediction.recognised or prediction.low_confidence, (path.name, prediction)


def test_too_little_text_is_not_classified():
    with pytest.raises(NotEnoughText):
        classify("Short note.")


def test_upload_is_classified_and_can_be_reclassified(client, auth):
    doc = upload(client, auth, "proposal.pdf", text_pdf(PROPOSED_RULE)).json()
    assert doc["classification"] is None and doc["processing"]["status"] == "queued"  # classified in the background
    assert run_jobs(client) == 1
    doc = client.get(f"/api/documents/{doc['id']}", headers=auth).json()
    assert doc["processing"]["status"] == "succeeded"
    first = doc["classification"]
    assert first["label"] in LABEL_NAMES
    assert first["label_name"] == LABEL_NAMES[first["label"]]
    assert first["model_version"] == "document-type-v1"
    assert isinstance(first["low_confidence"], bool)
    assert first["recognised"] is True  # a Federal Register-style proposal is familiar text

    again = client.post(f"/api/documents/{doc['id']}/classify", headers=auth)
    assert again.status_code == 200, again.text
    assert again.json()["label"] == first["label"]
    listed = client.get("/api/documents", headers=auth).json()[0]
    assert listed["classification"]["created_at"] == again.json()["created_at"]


def test_short_document_is_uploaded_without_a_classification(client, auth):
    doc = upload(client, auth).json()
    assert run_jobs(client) == 1
    doc = client.get(f"/api/documents/{doc['id']}", headers=auth).json()
    assert doc["processing"]["status"] == "succeeded"  # too short to classify is not a failure
    assert doc["classification"] is None
    response = client.post(f"/api/documents/{doc['id']}/classify", headers=auth)
    assert response.status_code == 422
    assert "too little text" in response.json()["detail"]


def test_a_classifier_failure_does_not_affect_the_upload_and_is_retried(client, auth, monkeypatch):
    def broken(text):
        raise RuntimeError("model unavailable")
    monkeypatch.setattr("app.ml.records.classify", broken)
    response = upload(client, auth, "proposal.pdf", text_pdf(PROPOSED_RULE))
    assert response.status_code == 201
    doc_id = response.json()["id"]
    assert run_jobs(client) == 1
    doc = client.get(f"/api/documents/{doc_id}", headers=auth).json()
    assert doc["classification"] is None
    assert (doc["processing"]["status"], doc["processing"]["attempts"]) == ("queued", 1)  # will be retried
    assert client.get(f"/api/documents/{doc_id}/pages", headers=auth).json()[0]["extracted_text"]


def test_classify_is_scoped_to_the_owner(client, register):
    _, alice = register()
    _, bob = register()
    doc_id = upload(client, alice, "proposal.pdf", text_pdf(PROPOSED_RULE)).json()["id"]
    assert client.post(f"/api/documents/{doc_id}/classify", headers=bob).status_code == 404


def test_deleting_a_document_removes_its_classifications(client, auth):
    doc_id = upload(client, auth, "proposal.pdf", text_pdf(PROPOSED_RULE)).json()["id"]
    run_jobs(client)
    assert client.get(f"/api/documents/{doc_id}", headers=auth).json()["classification"] is not None
    assert client.delete(f"/api/documents/{doc_id}", headers=auth).status_code == 204
    assert client.post(f"/api/documents/{doc_id}/classify", headers=auth).status_code == 404


def test_model_card_endpoint(client, auth):
    assert client.get("/api/models/document-type").status_code == 401
    card = client.get("/api/models/document-type", headers=auth).json()
    assert card["version"] == "document-type-v1"
    assert card["labels"] == LABEL_NAMES
    assert "macro_f1" in card["metrics"]["test"]
    assert "validation" not in card["metrics"]
