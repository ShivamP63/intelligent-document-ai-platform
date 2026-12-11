from io import BytesIO
from uuid import uuid4
from pypdf import PdfWriter
from reportlab.pdfgen import canvas


def sample_text_pdf(text: str = "Portfolio PDF document with selectable text") -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(80, 730, text)
    pdf.save()
    return buffer.getvalue()


def upload(client, headers, name="sample.pdf", data=None, content_type="application/pdf"):
    data = sample_text_pdf() if data is None else data
    return client.post("/api/documents", headers=headers, files={"file": (name, data, content_type)})


def test_upload_list_detail_and_pages(client, auth):
    response = upload(client, auth)
    assert response.status_code == 201, response.text
    doc = response.json()
    assert doc["original_filename"] == "sample.pdf"
    assert doc["page_count"] == 1
    assert [d["id"] for d in client.get("/api/documents", headers=auth).json()] == [doc["id"]]
    assert client.get(f"/api/documents/{doc['id']}", headers=auth).status_code == 200
    pages = client.get(f"/api/documents/{doc['id']}/pages", headers=auth).json()
    assert pages[0]["page_number"] == 1
    assert "selectable text" in pages[0]["extracted_text"]


def test_document_endpoints_require_sign_in(client):
    assert client.get("/api/documents").status_code == 401
    assert upload(client, {}).status_code == 401


def test_users_only_see_their_own_documents(client, register):
    _, alice = register()
    _, bob = register()
    doc_id = upload(client, alice).json()["id"]
    assert client.get("/api/documents", headers=bob).json() == []
    assert client.get(f"/api/documents/{doc_id}", headers=bob).status_code == 404
    assert client.get(f"/api/documents/{doc_id}/pages", headers=bob).status_code == 404


def test_reject_invalid_signature(client, auth):
    assert upload(client, auth, "bad.pdf", b"not a pdf").status_code == 422


def test_reject_other_extension(client, auth):
    assert upload(client, auth, "bad.txt", b"text", "text/plain").status_code == 415


def test_reject_file_over_size_limit(client, auth):
    too_big = b"%PDF-1.4\n" + b"0" * (10 * 1024 * 1024)
    assert upload(client, auth, "big.pdf", too_big).status_code == 413


def test_reject_image_only_pdf(client, auth):
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    assert upload(client, auth, "blank.pdf", output.getvalue()).status_code == 422


def test_missing_document_returns_404(client, auth):
    assert client.get(f"/api/documents/{uuid4()}", headers=auth).status_code == 404


def test_delete_removes_document_pages_and_file(client, auth, tmp_path):
    doc_id = upload(client, auth).json()["id"]
    stored = list((tmp_path / "uploads").iterdir())
    assert len(stored) == 1
    assert client.delete(f"/api/documents/{doc_id}", headers=auth).status_code == 204
    assert client.get(f"/api/documents/{doc_id}", headers=auth).status_code == 404
    assert client.get(f"/api/documents/{doc_id}/pages", headers=auth).status_code == 404
    assert client.get("/api/documents", headers=auth).json() == []
    assert not stored[0].exists()


def test_users_cannot_delete_each_others_documents(client, register):
    _, alice = register()
    _, bob = register()
    doc_id = upload(client, alice).json()["id"]
    assert client.delete(f"/api/documents/{doc_id}", headers=bob).status_code == 404
    assert client.get(f"/api/documents/{doc_id}", headers=alice).status_code == 200


def test_pages_come_back_in_order(client, auth):
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    for n in range(1, 4):
        pdf.drawString(80, 730, f"This is page number {n}")
        pdf.showPage()
    pdf.save()
    doc_id = upload(client, auth, "three.pdf", buffer.getvalue()).json()["id"]
    pages = client.get(f"/api/documents/{doc_id}/pages", headers=auth).json()
    assert [p["page_number"] for p in pages] == [1, 2, 3]
    assert "page number 3" in pages[2]["extracted_text"]
