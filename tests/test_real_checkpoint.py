import gc
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.getenv("STILL_RUN_REAL_MODEL_TESTS") != "1",
                                reason="Requires the local 1.13 GB trained checkpoint")


def test_real_v1_matches_original_and_ignores_mood(tmp_path, monkeypatch):
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    from fastapi.testclient import TestClient
    from backend.long_text import token_windows
    from backend.main import create_app
    from backend.model_storage import LABELS

    root = Path(__file__).resolve().parents[1]
    text = "Сьогодні багато справ, я втомилася і хочу трохи відпочити."
    prefix = "Сьогодні звичайний день. " * 72 + "Я тут. Я тут."
    ending = "Мені дуже самотньо. Мені бракує близьких людей і немає з ким поговорити."
    source = root / "Models/ukrainian-comparison/xlm_roberta"
    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained(source, local_files_only=True)
    unbroken = "трава" * 900
    ids = tokenizer(unbroken, add_special_tokens=False, verbose=False)["input_ids"]
    chunks = list(token_windows(tokenizer, unbroken))
    assert len(chunks) > 1 and max(map(len, chunks)) == 512
    assert [token for chunk in chunks for token in chunk[1:-1]] == ids
    reference = AutoModelForSequenceClassification.from_pretrained(source, local_files_only=True).float().eval()
    with torch.inference_mode():
        encoded = tokenizer(text, return_tensors="pt")
        expected = reference(**encoded).logits.float().sigmoid()[0].tolist()
        encoded = tokenizer(prefix, return_tensors="pt")
        assert encoded.input_ids.shape == (1, 512)
        prefix_scores = reference(**encoded).logits.sigmoid()[0].tolist()
        ending_scores = reference(**tokenizer(ending, return_tensors="pt")).logits.sigmoid()[0].tolist()
    del reference, tokenizer, encoded
    gc.collect()

    monkeypatch.setenv("STILL_MODEL_VERSION", "v1")
    app = create_app(tmp_path / "real-smoke.sqlite3", root / "StorageS3")
    with TestClient(app) as client:
        client.headers["X-Still-Client"] = "web"
        assert client.get("/api/ready").status_code == 200
        assert client.get("/api/status").json()["model_version"] == "v1"
        client.post("/api/auth/register", json={"username": "smoke_writer", "password": "synthetic-test-password"})
        scores = []
        for mood in (None, 1, 5):
            if mood is not None:
                assert client.put("/api/moods/today", json={"mood": mood, "utc_offset_minutes": 0}).status_code == 200
            response = client.post("/api/entries", json={"content": text, "entry_date": "2026-11-03"})
            assert response.status_code == 201
            saved = response.json()
            assert saved["analysis"]["model_version"] == "v1"
            assert saved["analysis"]["status"] in {"complete", "uncertain"}
            actual = [saved["analysis"]["scores"][label] for label in LABELS]
            assert actual == pytest.approx(expected, abs=1e-6)
            scores.append(actual)
        assert scores[0] == scores[1] == scores[2]
        summary = client.get("/api/summary").json()
        assert [day["mood"] for day in summary["days"] if day["check_ins"]] == [5]
        long_text = " ".join((prefix, prefix, ending))
        long_entry = client.post("/api/entries", json={"content": long_text, "entry_date": "2026-11-03"}).json()
        analysis = long_entry["analysis"]
        assert long_entry["content"] == long_text and not analysis["truncated"]
        assert analysis["max_length"] == 512 and analysis["chunk_count"] == 3
        expected_peaks = list(map(max, prefix_scores, ending_scores))
        assert [analysis["scores"][label] for label in LABELS] == pytest.approx(expected_peaks, abs=1e-6)
        primary = LABELS[max(range(len(LABELS)), key=prefix_scores.__getitem__)]
        assert max(prefix_scores) >= 0.5 and analysis["primary_marker"] == primary
        tail_only = {label for label, head, tail in zip(LABELS, prefix_scores, ending_scores) if head < 0.5 <= tail}
        assert tail_only and tail_only.issubset(analysis["secondary_markers"])
        print(f"REAL_V1_OK tokens={analysis['input_tokens']} chunks=3 primary={primary} tail_only={sorted(tail_only)}")
