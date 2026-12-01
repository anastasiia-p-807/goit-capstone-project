from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
import pytest

from backend.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "journal.sqlite3", tmp_path / "missing.joblib")) as value:
        value.headers["X-Still-Client"] = "web"
        assert value.post("/api/auth/register", json={"username": "writer", "password": "test-password-123"}).status_code == 201
        yield value


def test_training_consent_is_explicit_reversible_and_private(client):
    endpoint = '/api/preferences'
    assert client.get(endpoint).json()['training_consent'] is None
    assert client.put(endpoint, json={'training_consent': 'yes'}).status_code == 422
    for choice in (False, True):
        assert client.put(endpoint, json={'training_consent': choice}).json()['training_consent'] is choice
    assert client.put(endpoint, json={'ui_language': 'uk'}).json()['training_consent'] is True
    client.post('/api/auth/logout')
    assert client.put(endpoint, json={'training_consent': True}).status_code == 401
    client.post('/api/auth/register', json={'username': 'other', 'password': 'other-password'})
    assert client.get(endpoint).json()['training_consent'] is None
    client.post('/api/auth/logout')
    client.post('/api/auth/login', json={'username': 'writer', 'password': 'test-password-123'})
    assert client.get(endpoint).json()['training_consent'] is True
    assert client.put(endpoint, json={'training_consent': False}).json()['ui_language'] == 'uk'
    assert client.get(endpoint).json()['training_consent'] is False


def entry(**overrides):
    return {"title": "Маленька радість після прогулянки", "content": "Сьогодні після роботи я прогулявся парком. Мені стало спокійніше, я відчув радість і вдячність за розмову з другом. Хочу частіше залишати час для таких простих речей.",
            "entry_date": date.today().isoformat(), "topic": "stress", **overrides}


def test_entry_lifecycle_and_summary(client):
    response = client.post("/api/entries", json=entry())
    assert response.status_code == 201
    saved = response.json()
    assert saved["analysis"]["status"] == "unavailable"
    assert saved["recommendations"] == []  # Legacy editorial resources are English-only.
    assert client.get("/api/entries").json()["total"] == 1
    summary = client.get("/api/summary").json()
    assert summary["days"][0]["mood"] is None
    assert summary["emotions"] == []  # A self-report must not become a model prediction.
    updated = client.put(f"/api/entries/{saved['id']}", json=entry(content="Завтра важлива зустріч, і я хвилююся. Постійно думаю, що щось забуду, хоча вже підготувався. Хочу трохи відпочити й зосередитися на одному завданні.", topic=None))
    assert updated.status_code == 200
    assert updated.json()["recommendations"] == []
    assert client.get("/api/moods").json() == {"items": []}
    assert client.delete(f"/api/entries/{saved['id']}").status_code == 204
    assert client.get(f"/api/entries/{saved['id']}").status_code == 404
    assert client.get("/api/summary").json()["entries"] == 0


@pytest.mark.parametrize("changes", [{"content": "  "},
                                     {"topic": "diagnosis"}, {"entry_date": "not-a-date"}])
def test_invalid_input_is_not_saved(client, changes):
    assert client.post("/api/entries", json=entry(**changes)).status_code == 422
    assert client.get("/api/entries").json()["total"] == 0


def test_ukrainian_text_is_accepted_without_mood(client):
    saved = client.post("/api/entries", json=entry(content="Сьогодні я дуже радію новинам."))
    assert saved.status_code == 201
    assert "mood" not in saved.json()
    assert client.get("/api/summary").json()["days"][0]["check_ins"] == 0


def test_long_entry_reaches_model_and_storage_in_full(client):
    text = "Сьогодні я багато писала. " * 410 + "Наприкінці я відчула радість."
    calls = []
    def capture(content):
        calls.append(content)
        return {"status": "uncertain", "markers": []}
    client.app.state.model.predict = capture
    response = client.post("/api/entries", json=entry(content=text))
    assert len(text) > 10000 and response.status_code == 201
    assert response.json()["content"] == text and calls == [text]


def test_local_origin_and_literal_search(client):
    blocked = client.post("/api/entries", json=entry(), headers={"origin": "https://unrelated.example"})
    assert blocked.status_code == 403
    client.post("/api/entries", json=entry(title="100% effort"))
    client.post("/api/entries", json=entry(title="Another entry"))
    assert client.get("/api/entries", params={"q": "%"}).json()["total"] == 1
    assert client.get("/api/entries", params={"q": "СЬОГОДНІ"}).json()["total"] == 2
    assert client.get("/api/entries").headers["cache-control"] == "no-store"


def test_storage_survives_app_recreation(tmp_path):
    path = tmp_path / "journal.sqlite3"
    with TestClient(create_app(path, tmp_path / "missing.joblib")) as first:
        first.headers["X-Still-Client"] = "web"
        first.post("/api/auth/register", json={"username": "writer", "password": "test-password-123"})
        saved = first.post("/api/entries", json=entry()).json()
    with TestClient(create_app(path, tmp_path / "missing.joblib")) as second:
        second.headers["X-Still-Client"] = "web"
        second.post("/api/auth/login", json={"username": "writer", "password": "test-password-123"})
        assert second.get(f"/api/entries/{saved['id']}").json()["content"] == entry()["content"]


def test_account_isolation_and_logout(client):
    saved = client.post("/api/entries", json=entry()).json()
    mood = client.put("/api/moods/today", json={"mood": 4, "utc_offset_minutes": 0}).json()
    old_cookie = client.cookies.get("still_session")
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/entries").status_code == 401
    assert client.get("/api/summary").status_code == 401
    assert client.get("/api/moods").status_code == 401
    assert client.put("/api/moods/today", json={"mood": 1, "utc_offset_minutes": 0}).status_code == 401
    client.cookies.set("still_session", old_cookie)
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.clear()
    assert client.post("/api/auth/register", json={"username": "second", "password": "another-password"}).status_code == 201
    assert client.get("/api/entries").json()["total"] == 0
    assert client.get("/api/summary").json()["entries"] == 0
    assert client.get("/api/moods").json() == {"items": []}
    assert client.put("/api/moods/today", json={"mood": 1, "utc_offset_minutes": 0}).status_code == 200
    for method in ("get", "put", "delete"):
        kwargs = {"json": entry()} if method == "put" else {}
        assert getattr(client, method)(f"/api/entries/{saved['id']}", **kwargs).status_code == 404
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"username": "WRITER", "password": "test-password-123"}).status_code == 200
    assert client.get("/api/entries").json()["total"] == 1
    assert client.get("/api/moods").json() == {"items": [mood]}


def test_credentials_csrf_and_demo_separation(client):
    assert client.post("/api/auth/register", json={"username": "WRITER", "password": "different-pass"}).status_code == 409
    assert client.post("/api/auth/login", json={"username": "writer", "password": "incorrect-password"}).status_code == 401
    assert client.post("/api/entries", json=entry(), headers={"X-Still-Client": ""}).status_code == 403
    assert client.get("/api/status", headers={"host": "attacker.example"}).status_code == 400
    before = client.get("/api/summary").json()
    demo = client.get("/api/demo").json()
    assert len(demo["items"]) == 3
    assert all(item["analysis"]["status"] == "demo" for item in demo["items"])
    assert client.get("/api/summary").json() == before
    # Clients cannot inject fabricated analysis into stored records.
    saved = client.post("/api/entries", json=entry(analysis=demo["items"][0]["analysis"])).json()
    assert saved["analysis"]["status"] == "unavailable"


def test_entry_pagination(client):
    for _ in range(3):
        assert client.post("/api/entries", json=entry()).status_code == 201
    first = client.get("/api/entries?limit=2").json()
    second = client.get("/api/entries?limit=2&offset=2").json()
    assert first["total"] == second["total"] == 3
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert not ({x["id"] for x in first["items"]} & {x["id"] for x in second["items"]})


def test_daily_mood_updates_independently_of_entries(client):
    day = datetime.now(timezone.utc).date().isoformat()
    for mood in (1, 5):
        response = client.put("/api/moods/today", json={"mood": mood, "utc_offset_minutes": 0})
        assert response.status_code == 200
        assert response.json() == {"date": day, "mood": mood}
    assert client.put("/api/moods/today", json={"mood": 6, "utc_offset_minutes": 0}).status_code == 422
    assert client.get("/api/moods").json() == {"items": [{"date": day, "mood": 5}]}
    assert client.get("/api/entries").json()["total"] == 0

    saved = client.post("/api/entries", json=entry(entry_date=day)).json()
    assert client.delete(f"/api/entries/{saved['id']}").status_code == 204
    summary = client.get("/api/summary").json()
    assert summary["entries"] == summary["writing_days"] == 0
    assert summary["days"] == [{"date": day, "mood": 5, "check_ins": 1}]


def test_session_expiry_and_password_storage(client, tmp_path):
    import sqlite3
    with sqlite3.connect(tmp_path / "journal.sqlite3") as conn:
        encoded = conn.execute("SELECT password_hash FROM users").fetchone()[0]
        assert "test-password" not in encoded
        stored_token = conn.execute("SELECT token_hash FROM sessions").fetchone()[0]
        assert stored_token != client.cookies.get("still_session")
        conn.execute("UPDATE sessions SET expires_at=0")
    assert client.get("/api/entries").status_code == 401


def test_registration_toggle_and_rate_limit(client, monkeypatch):
    monkeypatch.setenv("STILL_ALLOW_REGISTRATION", "0")
    assert client.get("/api/status").json()["registration_open"] is False
    assert client.post("/api/auth/register", json={"username": "closed", "password": "test-password-123"}).status_code == 403
    for _ in range(9):
        assert client.post("/api/auth/login", json={"username": "writer", "password": "wrong-password"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "writer", "password": "wrong-password"}).status_code == 429


def test_legacy_migration_preserves_unassigned_entries(tmp_path):
    import sqlite3
    from backend.database import Database
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("""CREATE TABLE entries (id TEXT PRIMARY KEY, title TEXT, content TEXT,
            entry_date TEXT, mood INTEGER, topic TEXT, analysis TEXT, created_at TEXT, updated_at TEXT)""")
        conn.execute("INSERT INTO entries VALUES ('legacy', 'old', 'original text', '2026-10-01', NULL, NULL, '{}', '', '')")
    Database(path)
    Database(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT content, user_id FROM entries").fetchone() == ("original text", None)


def test_legacy_claim_is_explicit_and_does_not_reassign_owned_entries(client, tmp_path, monkeypatch):
    import sqlite3
    from backend.claim_legacy import main
    saved = client.post("/api/entries", json=entry()).json()
    path = tmp_path / "journal.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE entries SET user_id=NULL, mood=3 WHERE id=?", (saved["id"],))
    other = client.post("/api/entries", json=entry(title="Already owned")).json()
    client.post("/api/auth/register", json={"username": "new_owner", "password": "test-password-123"})
    args = ["claim_legacy", "--database", str(path), "--username", "new_owner"]
    monkeypatch.setattr("sys.argv", args)
    main()
    assert client.get("/api/entries").json()["total"] == 0
    monkeypatch.setattr("sys.argv", args + ["--apply"])
    main()
    assert client.get(f"/api/entries/{saved['id']}").status_code == 200
    assert client.get(f"/api/entries/{other['id']}").status_code == 404
    assert client.get("/api/moods").json() == {"items": [{"date": saved["entry_date"], "mood": 3}]}


def test_migration_preserves_latest_mood_without_recopying_edited_entries(tmp_path):
    import sqlite3
    from backend.database import Database

    path = tmp_path / "legacy.sqlite3"
    Database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE daily_moods")
        conn.executemany("""INSERT INTO entries
            (id, user_id, title, content, entry_date, mood, analysis, created_at, updated_at)
            VALUES (?, 'writer', '', 'original text', '2026-10-01', ?, '{}', '2026-10-01', ?)""",
            [("first", 2, "2026-10-01"), ("latest", 4, "2026-10-02")])
    Database(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT date, mood FROM daily_moods").fetchall() == [("2026-10-01", 4)]
        conn.execute("UPDATE entries SET entry_date='2026-10-02' WHERE id='latest'")
        conn.execute("UPDATE daily_moods SET mood=5")
    Database(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT date, mood FROM daily_moods").fetchall() == [("2026-10-01", 5)]
        assert conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == 2


def test_session_cookie_flags(tmp_path, monkeypatch):
    monkeypatch.setenv("STILL_SECURE_COOKIES", "1")
    app = create_app(tmp_path / "secure.sqlite3", tmp_path / "missing.joblib")
    with TestClient(app, base_url="https://localhost") as client:
        response = client.post("/api/auth/register", json={"username": "secure_user", "password": "test-password-123"}, headers={"X-Still-Client": "web"})
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
        assert client.get("/api/auth/me").status_code == 200
