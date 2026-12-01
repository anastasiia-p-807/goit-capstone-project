from datetime import datetime, timezone
import logging
from pathlib import Path
import threading
import time

from .model_storage import LocalModelStorage, LABELS
from .long_text import check_window, classify_text

logger = logging.getLogger(__name__)


class EmotionModel:
    """Keep the adapter boundary; mood, title and topic never enter this class."""

    kind = "XLM-RoBERTa · psychological text markers"

    def __init__(self, storage_path: Path, version: str | None = None,
                 device: str = "cpu", strict: bool = False):
        self.release = None
        self.model = self.tokenizer = None
        self.error = None
        self.device = device
        self.lock = threading.Lock()
        try:
            self.release = LocalModelStorage(storage_path).resolve(version)
            if self.release is None:
                if strict:
                    raise ValueError("No active model release. Publish and activate a version first.")
                return
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer

            if device not in {"cpu", "cuda"}:
                raise ValueError("STILL_MODEL_DEVICE must be cpu or cuda")
            if device == "cuda" and not torch.cuda.is_available():
                raise ValueError("CUDA is unavailable")
            torch.set_num_threads(4)
            tokenizer = AutoTokenizer.from_pretrained(self.release.checkpoint, local_files_only=True)
            model, info = AutoModelForSequenceClassification.from_pretrained(
                self.release.checkpoint, local_files_only=True, output_loading_info=True,
            )
            if any(info.get(key) for key in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs")):
                raise ValueError("Checkpoint weights do not match its configuration")
            config = model.config
            if (config.model_type != "xlm-roberta"
                    or config.problem_type != "multi_label_classification"
                    or tuple(config.id2label[i] for i in range(config.num_labels)) != LABELS
                    or config.label2id != {label: i for i, label in enumerate(LABELS)}
                    or config.multilabel_threshold != self.release.manifest["threshold"]):
                raise ValueError("Checkpoint does not match the 18-marker inference contract")
            check_window(config, tokenizer)
            self.tokenizer = tokenizer
            self.model = model.float().to(device).eval()
        except Exception as exc:
            self.model = self.tokenizer = None
            self.error = type(exc).__name__
            logger.exception("Model release could not be loaded; journal storage remains available")
            if strict:
                raise

    @property
    def ready(self) -> bool:
        return self.model is not None

    @property
    def version(self) -> str | None:
        return self.release.version if self.ready else None

    def info(self) -> dict:
        return {"model_ready": self.ready, "model_version": self.version,
                "model_kind": self.kind if self.ready else None}

    def predict(self, text: str) -> dict:
        if not self.ready:
            return {"status": "unavailable", "markers": [], "emotions": [], "model_version": None}
        started = time.perf_counter()
        try:
            with self.lock:
                result = classify_text(self.model, self.tokenizer, text, LABELS,
                                       self.release.manifest["threshold"], self.device)
            return {
                **result,
                "model_version": self.version, "model_kind": self.kind,
                "model_digest": self.release.digest,
                "analyzed_at": datetime.now(timezone.utc).isoformat(),
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        except Exception:
            # Never log user text or lose a journal entry on ML failure.
            logger.exception("Text inference failed for model %s", self.version)
            return {"status": "unavailable", "markers": [], "emotions": [],
                    "model_version": self.version, "model_digest": self.release.digest}
