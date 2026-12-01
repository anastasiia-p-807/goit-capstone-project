from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from typing import Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, field_validator

from .catalog import RESOURCES, TOPICS, recommend
from .database import Database
from .model import EmotionModel
from .remote_model import RemoteModel
from .model_storage import DEFAULT_STORAGE
from .auth import install_auth
from .demo import examples
from .literature import install_literature
from .preferences import install_preferences, get_preferences

ROOT = Path(__file__).resolve().parents[1]


class EntryInput(BaseModel):
    title: str = Field(default="", max_length=120)
    content: str = Field(min_length=1)
    entry_date: date
    topic: Literal["stress", "self-compassion", "worry", "sleep"] | None = None

    @field_validator("title", "content")
    @classmethod
    def trim_text(cls, value: str, info):
        value = value.strip()
        if info.field_name == "content" and not value:
            raise ValueError("Write something before saving your entry.")
        return value


class MoodInput(BaseModel):
    mood: int = Field(ge=1, le=5, strict=True)
    utc_offset_minutes: int = Field(ge=-720, le=840, strict=True)


def create_app(database_path: Path | None = None, model_path: Path | None = None,
               literature_path: Path | None = None) -> FastAPI:
    """model_path is the StorageS3 root, not a baseline .joblib checkpoint."""
    app = FastAPI(title="Still Journal API", version="0.2.0")
    database = Database(database_path or Path(os.getenv("STILL_DATABASE", str(ROOT / "data/journal.sqlite3"))))
    inference_url = os.getenv("STILL_INFERENCE_URL")
    model = RemoteModel(inference_url) if inference_url else EmotionModel(
        model_path or Path(os.getenv("STILL_MODEL_STORAGE", str(DEFAULT_STORAGE))),
        version=os.getenv("STILL_MODEL_VERSION") or None,
        device=os.getenv("STILL_MODEL_DEVICE", "cpu"),
    )
    app.state.model = model
    current_user = install_auth(app, database)
    install_preferences(app, database, current_user)
    install_literature(app, database, current_user, literature_path)
    allowed_hosts = os.getenv("STILL_ALLOWED_HOSTS", "127.0.0.1,localhost,testserver").split(",")
    allowed_origins = os.getenv("STILL_ALLOWED_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5173,http://localhost:5173").split(",")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    @app.middleware("http")
    async def local_protection(request: Request, call_next):
        # No CORS wildcard; reject browser writes initiated by unrelated sites.
        if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
            if request.headers.get("x-still-client") != "web":
                return JSONResponse({"detail": "Missing request protection header."}, status_code=403)
            origin = request.headers.get("origin")
            if origin and origin not in allowed_origins:
                return JSONResponse({"detail": "This local app only accepts same-site writes."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def serialize(row):
        item = dict(row)
        item.pop("mood", None)  # The column is retained for legacy migration only.
        item["analysis"] = json.loads(item["analysis"])
        item["analysis"].setdefault("markers", item["analysis"].get("emotions", []))
        item["recommendations"] = (recommend(item["topic"], item["analysis"]["markers"])
            if get_preferences(database, item["user_id"])["reading_language"] == "en" else [])
        return item

    def get_entry(entry_id: str, user_id: str):
        with database.connect() as conn:
            row = conn.execute("SELECT * FROM entries WHERE id = ? AND user_id = ?", (entry_id, user_id)).fetchone()
        if row is None:
            raise HTTPException(404, "Entry not found.")
        return serialize(row)

    @app.get("/api/status")
    def status():
        info = model.info()
        return {
            "status": "ok", "language": "multilingual", "training_language": "uk", "storage": "local-sqlite",
            **info,
            "model_input": "text_only",
            "scope": "Journal prototype with local accounts. No clinical validation.",
            "registration_open": os.getenv("STILL_ALLOW_REGISTRATION", "1") == "1",
        }

    @app.get("/api/ready")
    def ready():
        # Separate ML deployment readiness from journal liveness (/api/status).
        info = model.info()
        return JSONResponse({"model_ready": info["model_ready"], "model_version": info["model_version"]},
                            status_code=200 if info["model_ready"] else 503)

    @app.get("/api/demo")
    def demo():
        return examples()

    @app.get("/api/resources")
    def resources():
        return {"items": RESOURCES, "topics": TOPICS}

    @app.get("/api/moods")
    def list_moods(user: dict = Depends(current_user)):
        with database.connect() as conn:
            rows = conn.execute(
                "SELECT date, mood FROM daily_moods WHERE user_id=? ORDER BY date", (user["id"],),
            ).fetchall()
        return {"items": [dict(row) for row in rows]}

    @app.put("/api/moods/today")
    def save_mood(payload: MoodInput, user: dict = Depends(current_user)):
        local_timezone = timezone(timedelta(minutes=payload.utc_offset_minutes))
        day = datetime.now(local_timezone).date().isoformat()
        with database.connect() as conn:
            conn.execute("""
                INSERT INTO daily_moods (user_id, date, mood) VALUES (?, ?, ?)
                ON CONFLICT (user_id, date) DO UPDATE SET mood=excluded.mood
            """, (user["id"], day, payload.mood))
        return {"date": day, "mood": payload.mood}

    @app.get("/api/entries")
    def list_entries(q: str = Query(default="", max_length=200),
                     limit: int = Query(default=100, ge=1, le=500),
                     offset: int = Query(default=0, ge=0), user: dict = Depends(current_user)):
        where = "WHERE user_id = ?"
        params = (user["id"],)
        with database.connect() as conn:
            conn.execute("BEGIN")
            if q:
                conn.create_function("casefold", 1, str.casefold, deterministic=True)
                where += " AND (instr(casefold(title), ?) OR instr(casefold(content), ?))"
                params += (q.casefold(), q.casefold())
            total = conn.execute(f"SELECT COUNT(*) FROM entries {where}", params).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM entries {where} ORDER BY entry_date DESC, created_at DESC, id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return {"items": [serialize(row) for row in rows], "total": total}

    @app.get("/api/entries/{entry_id}")
    def read_entry(entry_id: str, user: dict = Depends(current_user)):
        return get_entry(entry_id, user["id"])

    def entry_values(payload: EntryInput, previous: dict | None = None):
        title = payload.title or " ".join(re.findall(r"\S+", payload.content)[:7])[:120]
        # Metadata-only edits must not reanalyse text under a newer model version.
        analysis = (previous["analysis"] if previous and previous["content"] == payload.content
                    else model.predict(payload.content))
        return title, payload.content, payload.entry_date.isoformat(), payload.topic, json.dumps(analysis)

    @app.post("/api/entries", status_code=201)
    def create_entry(payload: EntryInput, user: dict = Depends(current_user)):
        entry_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        values = entry_values(payload)
        with database.connect() as conn:
            conn.execute("""INSERT INTO entries
                         (id, title, content, entry_date, topic, analysis, created_at, updated_at, user_id)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                         (entry_id, *values, now, now, user["id"]))
        return get_entry(entry_id, user["id"])

    @app.put("/api/entries/{entry_id}")
    def update_entry(entry_id: str, payload: EntryInput, user: dict = Depends(current_user)):
        previous = get_entry(entry_id, user["id"])
        values = entry_values(payload, previous)
        with database.connect() as conn:
            conn.execute("""UPDATE entries SET title=?, content=?, entry_date=?, topic=?,
                         analysis=?, updated_at=? WHERE id=? AND user_id=?""",
                         (*values, datetime.now(timezone.utc).isoformat(), entry_id, user["id"]))
        return get_entry(entry_id, user["id"])

    @app.delete("/api/entries/{entry_id}", status_code=204)
    def delete_entry(entry_id: str, user: dict = Depends(current_user)):
        with database.connect() as conn:
            cursor = conn.execute("DELETE FROM entries WHERE id=? AND user_id=?", (entry_id, user["id"]))
            if cursor.rowcount == 0:
                raise HTTPException(404, "Entry not found.")
        return Response(status_code=204)

    @app.get("/api/summary")
    def summary(user: dict = Depends(current_user)):
        with database.connect() as conn:
            conn.execute("BEGIN")
            rows = conn.execute("SELECT entry_date, analysis FROM entries WHERE user_id=?", (user["id"],)).fetchall()
            moods = dict(conn.execute("SELECT date, mood FROM daily_moods WHERE user_id=?", (user["id"],)).fetchall())
        emotion_counts: dict[str, int] = {}
        versions: dict[str, int] = {}
        writing_days = {row["entry_date"] for row in rows}
        for row in rows:
            analysis = json.loads(row["analysis"])
            if analysis.get("model_version"):
                version = analysis["model_version"]
                versions[version] = versions.get(version, 0) + 1
            for emotion in analysis.get("markers", analysis.get("emotions", [])):
                emotion_counts[emotion["label"]] = emotion_counts.get(emotion["label"], 0) + 1
        return {
            "entries": len(rows), "writing_days": len(writing_days),
            "model_versions": versions,
            "markers": sorted([{"label": k, "count": v} for k, v in emotion_counts.items()],
                              key=lambda item: item["count"], reverse=True),
            "emotions": sorted([{"label": k, "count": v} for k, v in emotion_counts.items()],
                               key=lambda item: item["count"], reverse=True),
            "days": [{"date": day, "mood": moods.get(day), "check_ins": int(day in moods)}
                     for day in sorted(writing_days | moods.keys())],
        }

    dist = ROOT / "frontend/dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        @app.get("/insights", include_in_schema=False)
        @app.get("/library", include_in_schema=False)
        @app.get("/demo", include_in_schema=False)
        def index():
            return FileResponse(dist / "index.html")

    return app
