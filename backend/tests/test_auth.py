from conftest import PASSWORD


def login(client, email, password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_register_then_sign_in(client, register):
    email, _ = register("Reader@Example.com")
    response = login(client, "reader@example.com")  # emails are case-insensitive
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"


def test_duplicate_email_is_rejected(client, register):
    register("dup@example.com")
    response = client.post("/api/auth/register", json={"email": "DUP@example.com", "password": PASSWORD})
    assert response.status_code == 409


def test_short_password_is_rejected_by_the_server(client):
    response = client.post("/api/auth/register", json={"email": "short@example.com", "password": "1234567"})
    assert response.status_code == 422


def test_wrong_password_is_rejected(client, register):
    email, _ = register()
    assert login(client, email, "not-the-password").status_code == 401


def test_repeated_failures_are_throttled(client, register):
    email, _ = register()
    for _ in range(5):
        assert login(client, email, "wrong-password").status_code == 401
    blocked = login(client, email)  # even the right password waits out the lockout
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def test_successful_sign_in_clears_earlier_failures(client, register):
    email, _ = register()
    for _ in range(4):
        login(client, email, "wrong-password")
    assert login(client, email).status_code == 200
    assert login(client, email, "wrong-password").status_code == 401  # counter started over


def test_tampered_token_is_rejected(client, auth):
    bad = {"Authorization": auth["Authorization"][:-2] + "xx"}
    assert client.get("/api/documents", headers=bad).status_code == 401


def test_me_returns_the_signed_in_account(client, register):
    email, headers = register("Me@Example.com")
    body = client.get("/api/auth/me", headers=headers).json()
    assert body["email"] == "me@example.com"
    assert client.get("/api/auth/me").status_code == 401
