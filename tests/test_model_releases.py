import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
import torch
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from tokenizers.processors import TemplateProcessing
from transformers import PreTrainedTokenizerFast, XLMRobertaConfig, XLMRobertaForSequenceClassification

from backend.main import create_app
from backend.long_text import classify_text, token_windows
from backend.model import EmotionModel
from backend.model_storage import LABELS, LocalModelStorage


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    path = tmp_path_factory.mktemp("synthetic-checkpoint")
    tokenizer = Tokenizer(WordLevel({"<s>": 0, "<pad>": 1, "</s>": 2, "<unk>": 3, "text": 4}, unk_token="<unk>"))
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.post_processor = TemplateProcessing(single="<s> $A </s>", special_tokens=[("<s>", 0), ("</s>", 2)])
    fast = PreTrainedTokenizerFast(tokenizer_object=tokenizer, bos_token="<s>", eos_token="</s>",
                                  pad_token="<pad>", unk_token="<unk>")
    fast.model_input_names = ["input_ids", "attention_mask"]
    fast.save_pretrained(path)
    config = XLMRobertaConfig(vocab_size=5, hidden_size=8, num_hidden_layers=1,
                             num_attention_heads=2, intermediate_size=16, max_position_embeddings=514,
                             num_labels=len(LABELS),
                             id2label=dict(enumerate(LABELS)), label2id={s: i for i, s in enumerate(LABELS)},
                             problem_type="multi_label_classification")
    config.multilabel_threshold = 0.5
    model = XLMRobertaForSequenceClassification(config)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.zero_()
        model.classifier.out_proj.bias.fill_(-3)
        model.classifier.out_proj.bias[:2] = 3  # Both neutral and positive_mood.
    model.save_pretrained(path)
    return path


@pytest.fixture
def storage(tmp_path, source):
    store = LocalModelStorage(tmp_path / "StorageS3")
    store.publish(source, "v1", "synthetic-fixture-only")
    store.activate("v1")
    return store


def client_for(path, storage):
    app = create_app(path, storage.root)
    client = TestClient(app)
    client.headers["X-Still-Client"] = "web"
    return app, client


def payload(**changes):
    return {"content": "Сьогодні був спокійний день.", "entry_date": "2026-11-03",
            "title": "My day", "topic": None, **changes}


def test_release_is_immutable_and_rejects_bad_version(storage, source):
    digest = storage.resolve().digest
    with pytest.raises(FileExistsError):
        storage.publish(source, "v1", "another-run")
    for version in ("../v1", "v0", "v1/../../x", "latest"):
        with pytest.raises(ValueError):
            storage.load(version)
    assert storage.resolve().digest == digest


def test_switch_pin_and_rollback(storage, source):
    old = EmotionModel(storage.root, strict=True)
    storage.publish(source, "v2", "synthetic-second-fixture")
    storage.activate("v2")
    assert storage.resolve().version == "v2"
    assert old.version == "v1"  # No implicit hot reload.
    assert EmotionModel(storage.root, version="v1", strict=True).version == "v1"
    storage.activate("v1")
    assert storage.resolve().version == "v1"


def test_corruption_does_not_activate(storage, source):
    release = storage.publish(source, "v2", "synthetic-second-fixture")
    (release.checkpoint / "model.safetensors").write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="checksum"):
        storage.activate("v2")
    assert storage.resolve().version == "v1"


def test_bad_weights_with_valid_hash_do_not_activate(storage, source):
    from backend.model_storage import sha256
    release = storage.publish(source, "v2", "synthetic-second-fixture")
    weights = release.checkpoint / "model.safetensors"
    weights.write_bytes(b"invalid-safetensors")
    manifest = release.manifest
    manifest["files"][weights.name] = sha256(weights)
    (release.checkpoint.parent / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(Exception):
        storage.activate("v2")
    assert storage.resolve().version == "v1"


def test_markers_and_long_text_follow_saved_contract(storage):
    model = EmotionModel(storage.root, strict=True)
    result = model.predict("text " * 510)
    assert result["status"] == "complete"
    assert {x["label"] for x in result["markers"]} == {"neutral", "positive_mood"}
    assert len(result["scores"]) == 18
    assert result["input_tokens"] == result["max_length"] == 512
    assert result["chunk_count"] == 1 and not result["truncated"]
    assert result["primary_marker"] == "neutral" and result["secondary_markers"] == ["positive_mood"]
    assert result["threshold"] == 0.5 and result["model_version"] == "v1"


@pytest.mark.parametrize(("separator", "first_words"), [
    (".» ", 300), ("\n", 300), (", ", 300), (" ", 510),
])
def test_split_boundaries_and_exact_token_coverage(source, separator, first_words):
    tokenizer = PreTrainedTokenizerFast.from_pretrained(source)
    prefix = " ".join(["text"] * first_words) + separator
    text = prefix + "text " * 420
    chunks = list(token_windows(tokenizer, text))
    assert chunks[0] == tokenizer(prefix)["input_ids"]
    assert all(len(chunk) <= 512 for chunk in chunks)
    assert [token for chunk in chunks for token in chunk[1:-1]] == tokenizer(text)["input_ids"][1:-1]


@pytest.mark.parametrize(("logits", "primary", "secondary"), [
    ([[2, -1, -1], [1, -1, -1], [-1, 4, 0]], "a", ["b", "c"]),
    ([[2, -1, -1], [-1, -1, -1], [-1, 4, -1]], "b", ["a"]),
    ([[-1, -1, -1]] * 3, None, []),
])
def test_all_chunks_vote_and_tail_markers_survive(source, logits, primary, secondary):
    tokenizer = PreTrainedTokenizerFast.from_pretrained(source)
    calls = []

    def forward(input_ids, attention_mask):
        calls.append(input_ids[0].tolist())
        return SimpleNamespace(logits=torch.tensor([logits[len(calls) - 1]]))

    text = "text " * 1020 + "tail"
    result = classify_text(forward, tokenizer, text, ("a", "b", "c"), 0.5, "cpu")
    assert [len(ids) for ids in calls] == [512, 512, 3]
    assert [token for ids in calls for token in ids[1:-1]] == tokenizer(text)["input_ids"][1:-1]
    assert result["chunk_count"] == 3 and result["input_tokens"] == 1023
    assert result["primary_marker"] == primary and result["secondary_markers"] == secondary
    assert result["status"] == ("complete" if primary else "uncertain")


def test_api_only_sends_text_and_preserves_history_across_upgrade(tmp_path, storage, source, monkeypatch):
    database = tmp_path / "journal.sqlite3"
    app, first = client_for(database, storage)
    calls = []
    original = app.state.model.predict

    def capture(text):
        calls.append(text)
        return original(text)

    monkeypatch.setattr(app.state.model, "predict", capture)
    with first:
        first.post("/api/auth/register", json={"username": "writer", "password": "test-password-123"})
        assert first.put("/api/moods/today", json={"mood": 1, "utc_offset_minutes": 0}).status_code == 200
        saved = first.post("/api/entries", json=payload()).json()
        assert saved["analysis"]["model_version"] == "v1"
        assert first.put("/api/moods/today", json={"mood": 5, "utc_offset_minutes": 0}).status_code == 200
        first.post("/api/entries", json=payload())
        assert calls == [payload()["content"]] * 2
        assert [day["mood"] for day in first.get("/api/summary").json()["days"] if day["check_ins"]] == [5]
        assert first.get("/api/ready").status_code == 200

    storage.publish(source, "v2", "synthetic-second-fixture")
    storage.activate("v2")
    monkeypatch.setenv("STILL_MODEL_VERSION", "v2")
    app, second = client_for(database, storage)
    with second:
        second.post("/api/auth/login", json={"username": "writer", "password": "test-password-123"})
        assert second.get("/api/status").json()["model_version"] == "v2"
        before = second.get(f"/api/entries/{saved['id']}").json()["analysis"]
        assert before == saved["analysis"]

        def unexpected(text):
            pytest.fail("Metadata-only update called the model")

        original = app.state.model.predict
        monkeypatch.setattr(app.state.model, "predict", unexpected)
        updated = second.put(f"/api/entries/{saved['id']}", json=payload(title="New title", entry_date="2026-11-02", topic="sleep"))
        assert updated.status_code == 200 and updated.json()["analysis"] == before
        monkeypatch.setattr(app.state.model, "predict", original)
        new = second.post("/api/entries", json=payload()).json()
        assert new["analysis"]["model_version"] == "v2"
        assert second.get("/api/summary").json()["model_versions"] == {"v1": 2, "v2": 1}
        changed = second.put(f"/api/entries/{saved['id']}", json=payload(content="Інший текст.")).json()
        assert changed["analysis"]["model_version"] == "v2"


def test_unavailable_model_keeps_mood_and_text(tmp_path, storage):
    (storage.resolve().checkpoint / "model.safetensors").write_bytes(b"bad")
    app, client = client_for(tmp_path / "journal.sqlite3", storage)
    with client:
        client.post("/api/auth/register", json={"username": "writer", "password": "test-password-123"})
        assert client.get("/api/status").status_code == 200
        assert client.get("/api/ready").status_code == 503
        assert client.put("/api/moods/today", json={"mood": 4, "utc_offset_minutes": 0}).status_code == 200
        saved = client.post("/api/entries", json=payload()).json()
        assert saved["content"] == payload()["content"]
        assert saved["analysis"]["status"] == "unavailable"
        summary = client.get("/api/summary").json()
        assert summary["markers"] == []
        assert [day["mood"] for day in summary["days"] if day["check_ins"]] == [4]
