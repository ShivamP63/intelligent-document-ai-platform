"""Keyword search, against real PostgreSQL (see the postgres fixtures in conftest.py)."""
from io import BytesIO
from reportlab.pdfgen import canvas
from app.search.keyword import START, STOP, segments
from conftest import run_jobs


def pdf(pages: list[list[str]]) -> bytes:
    buffer = BytesIO()
    doc = canvas.Canvas(buffer)
    for lines in pages:
        for n, line in enumerate(lines):
            doc.drawString(60, 760 - 16 * n, line)
        doc.showPage()
    doc.save()
    return buffer.getvalue()


AIR = pdf([
    ["Air Plan Approval for the State of Ohio.", "The agency proposes to approve revisions to the plan."],
    ["Ozone monitoring stations must report hourly readings.", "Comments are due by March 3."],
])
FISH = pdf([["Fishery closure notice for the Gulf region.", "Red snapper harvesting is closed until further notice."]])


def upload(client, headers, name, data):
    response = client.post("/api/documents", headers=headers, files={"file": (name, data, "application/pdf")})
    assert response.status_code == 201, response.text
    assert run_jobs(client) == 1  # passages are made by the background job
    return response.json()["id"]


def search(client, headers, **params):
    return client.get("/api/documents/search", headers=headers, params=params)


def test_search_finds_the_right_page_with_a_highlighted_excerpt(pg_client, pg_register):
    _, alice = pg_register()
    air = upload(pg_client, alice, "air.pdf", AIR)
    upload(pg_client, alice, "fish.pdf", FISH)

    body = search(pg_client, alice, q="ozone readings").json()
    assert body["mode"] == "keyword"
    top = body["results"][0]
    assert (top["document_id"], top["filename"], top["page_number"]) == (air, "air.pdf", 2)
    matched = {s["text"].lower() for s in top["excerpt"] if s["match"]}
    assert {"ozone", "readings"} <= matched
    assert all(START not in s["text"] and STOP not in s["text"] for s in top["excerpt"])


def test_search_uses_stemming_and_web_search_syntax(pg_client, pg_register):
    _, alice = pg_register()
    upload(pg_client, alice, "air.pdf", AIR)
    upload(pg_client, alice, "fish.pdf", FISH)
    assert search(pg_client, alice, q="approving revision").json()["results"][0]["filename"] == "air.pdf"
    assert [r["filename"] for r in search(pg_client, alice, q='"red snapper"').json()["results"]] == ["fish.pdf"]
    assert search(pg_client, alice, q="notice -snapper").json()["results"] == []


def test_results_are_one_per_page_and_can_be_limited_to_a_document(pg_client, pg_register):
    _, alice = pg_register()
    air = upload(pg_client, alice, "air.pdf", AIR)
    fish = upload(pg_client, alice, "fish.pdf", FISH)
    results = search(pg_client, alice, q="plan OR notice OR comments").json()["results"]
    pages = [(r["document_id"], r["page_number"]) for r in results]
    assert len(pages) == len(set(pages))
    only_fish = search(pg_client, alice, q="plan OR notice", document_id=fish).json()["results"]
    assert {r["document_id"] for r in only_fish} == {fish}
    assert air not in {r["document_id"] for r in only_fish}


def test_search_only_sees_the_users_own_documents(pg_client, pg_register):
    _, alice = pg_register()
    _, bob = pg_register()
    upload(pg_client, alice, "air.pdf", AIR)
    assert search(pg_client, bob, q="ozone").json()["results"] == []
    assert pg_client.get("/api/documents/search", params={"q": "ozone"}).status_code == 401


def test_deleted_documents_disappear_from_search(pg_client, pg_register):
    _, alice = pg_register()
    air = upload(pg_client, alice, "air.pdf", AIR)
    assert pg_client.delete(f"/api/documents/{air}", headers=alice).status_code == 204
    assert search(pg_client, alice, q="ozone").json()["results"] == []


def test_any_mode_ranks_pages_with_more_of_the_words_first(pg_client, pg_register):
    _, alice = pg_register()
    upload(pg_client, alice, "air.pdf", AIR)
    upload(pg_client, alice, "fish.pdf", FISH)
    question = "how often do stations send their ozone measurements?"
    assert search(pg_client, alice, q=question).json()["results"] == []  # "all" needs every word
    body = search(pg_client, alice, q=question, match="any").json()
    assert body["match"] == "any"
    assert (body["results"][0]["filename"], body["results"][0]["page_number"]) == ("air.pdf", 2)
    assert search(pg_client, alice, q="ozone", match="every").status_code == 422


def test_queries_without_meaningful_words_are_rejected_clearly(pg_client, pg_register):
    _, alice = pg_register()
    response = search(pg_client, alice, q="the and of")
    assert response.status_code == 422
    assert "common word" in response.json()["detail"]
    assert search(pg_client, alice, q="the and of", match="any").status_code == 422
    assert search(pg_client, alice, q="").status_code == 422
    assert search(pg_client, alice, q="x" * 201).status_code == 422


def test_semantic_search_finds_a_page_by_meaning_without_shared_words(pg_client, pg_register):
    _, alice = pg_register()
    air = upload(pg_client, alice, "air.pdf", AIR)
    upload(pg_client, alice, "fish.pdf", FISH)
    question = "deadline for public feedback"
    assert search(pg_client, alice, q=question, match="any").json()["results"] == []  # no word in common
    body = search(pg_client, alice, q=question, mode="semantic").json()
    assert body["mode"] == "semantic" and body["match"] is None
    top = body["results"][0]
    assert (top["document_id"], top["page_number"]) == (air, 2)
    assert 0 < top["score"] <= 1
    scores = [r["score"] for r in body["results"]]
    assert scores == sorted(scores, reverse=True)
    pages = [(r["document_id"], r["page_number"]) for r in body["results"]]
    assert len(pages) == len(set(pages))


def test_hybrid_search_combines_both_and_keeps_keyword_highlights(pg_client, pg_register):
    _, alice = pg_register()
    upload(pg_client, alice, "air.pdf", AIR)
    fish = upload(pg_client, alice, "fish.pdf", FISH)
    body = search(pg_client, alice, q="red snapper season", mode="hybrid").json()
    top = body["results"][0]
    assert top["document_id"] == fish
    assert any(s["match"] for s in top["excerpt"])  # from the keyword side
    # A question of only common words still gets semantic results instead of an error.
    assert search(pg_client, alice, q="what is it about", mode="hybrid").status_code == 200


def test_semantic_search_only_sees_the_users_own_documents(pg_client, pg_register):
    _, alice = pg_register()
    _, bob = pg_register()
    upload(pg_client, alice, "air.pdf", AIR)
    assert search(pg_client, bob, q="ozone", mode="semantic").json()["results"] == []
    assert search(pg_client, bob, q="ozone", mode="hybrid").json()["results"] == []
    assert search(pg_client, alice, q="ozone", mode="vibes").status_code == 422


def test_embeddings_follow_the_chunks(pg_client, pg_register):
    from sqlalchemy import text
    _, alice = pg_register()
    air = upload(pg_client, alice, "air.pdf", AIR)
    count = lambda: pg_client.engine.connect().execute(text(
        "select count(*), count(distinct model) from chunk_embeddings e join document_chunks c on c.id = e.chunk_id")).one()
    chunks = pg_client.engine.connect().execute(text("select count(*) from document_chunks")).scalar()
    assert tuple(count()) == (chunks, 1)  # one vector per chunk
    pg_client.post(f"/api/documents/{air}/process", headers=alice)
    assert run_jobs(pg_client) == 1
    assert tuple(count()) == (chunks, 1)  # replaced, not duplicated
    pg_client.delete(f"/api/documents/{air}", headers=alice)
    assert tuple(count()) == (0, 0)


def test_segments_turn_markers_into_plain_text():
    parsed = segments(f"the\n {START}ozone{STOP}  rule {START}text{STOP}")
    assert [(s.text, s.match) for s in parsed] == [("the ", False), ("ozone", True), (" rule ", False), ("text", True)]
