import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
from uuid import uuid4

from .long_text import WINDOW

DEFAULT_STORAGE = Path(__file__).resolve().parents[1] / "StorageS3"
LABELS = (
    "neutral", "positive_mood", "situational_sadness", "anxiety", "stress_overload",
    "irritability", "loneliness", "fatigue", "sleep_disturbance", "appetite_change",
    "concentration_difficulty", "low_motivation", "anhedonia", "social_withdrawal",
    "persistent_low_mood", "hopelessness", "passive_death_wish", "suicidal_ideation",
)


def valid_version(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"v[1-9][0-9]*", value):
        raise ValueError("Version must be v1, v2, ...")
    return value


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_rename(source: Path, target: Path, *, replace: bool = False):
    """Windows scanners may briefly hold freshly written files open."""
    for attempt in range(7):
        try:
            (os.replace if replace else os.rename)(source, target)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 6:
                raise
            time.sleep(0.05 * 2 ** attempt)


@dataclass(frozen=True)
class ModelRelease:
    version: str
    checkpoint: Path
    manifest: dict
    digest: str


class LocalModelStorage:
    """Filesystem implementation; future S3 download can supply the same layout."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.releases = self.root / "models" / "xlm_roberta"

    def load(self, version: str) -> ModelRelease:
        directory = self.releases / valid_version(version)
        if directory.resolve().parent != self.releases.resolve() or directory.is_symlink():
            raise ValueError("Release must stay inside the artifact store")
        manifest_path = directory / "manifest.json"
        if manifest_path.is_symlink():
            raise ValueError("Manifest cannot be a symlink")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (manifest.get("schema_version") != 1 or manifest.get("version") != version
                or manifest.get("family") != "xlm_roberta"
                or manifest.get("labels") != list(LABELS)
                # Existing v1 manifests record the original inference window.
                or manifest.get("max_length") not in (256, WINDOW) or manifest.get("threshold") != 0.5):
            raise ValueError("Unsupported release manifest")
        checkpoint = directory / "checkpoint"
        inventory = manifest.get("files", {})
        actual = {p.name for p in checkpoint.iterdir() if p.is_file()}
        if not inventory or set(inventory) != actual or any(p.is_dir() for p in checkpoint.iterdir()):
            raise ValueError("Checkpoint file inventory does not match manifest")
        if checkpoint.is_symlink():
            raise ValueError("Checkpoint cannot be a symlink")
        for name, expected in inventory.items():
            path = checkpoint / name
            if path.name != name or path.is_symlink() or path.resolve().parent != checkpoint.resolve():
                raise ValueError("Unsafe checkpoint path")
            if sha256(path) != expected:
                raise ValueError(f"Checkpoint checksum mismatch: {name}")
        return ModelRelease(version, checkpoint, manifest, sha256(manifest_path))

    def resolve(self, version: str | None = None) -> ModelRelease | None:
        expected_digest = None
        if version is None:
            pointer = self.root / "active.json"
            if not pointer.exists():
                return None
            selection = json.loads(pointer.read_text(encoding="utf-8"))
            version = selection["version"]
            expected_digest = selection.get("model_digest")
        release = self.load(version)
        if expected_digest is not None and expected_digest != release.digest:
            raise ValueError("Active release manifest changed after activation")
        return release

    def publish(self, source: Path, version: str, training_run: str) -> ModelRelease:
        valid_version(version)
        source = source.resolve()
        config = json.loads((source / "config.json").read_text(encoding="utf-8"))
        if (config.get("model_type") != "xlm-roberta"
                or config.get("problem_type") != "multi_label_classification"
                or config.get("id2label") != {str(i): label for i, label in enumerate(LABELS)}
                or config.get("label2id") != {label: i for i, label in enumerate(LABELS)}
                or config.get("multilabel_threshold") != 0.5):
            raise ValueError("Expected the trained 18-marker XLM-RoBERTa checkpoint")
        required = {"config.json", "tokenizer.json", "tokenizer_config.json", "model.safetensors"}
        if not required.issubset({p.name for p in source.iterdir() if p.is_file()}):
            raise ValueError("Missing model weights or tokenizer files")
        self.releases.mkdir(parents=True, exist_ok=True)
        target = self.releases / version
        if target.exists():
            raise FileExistsError(f"Release {version} already exists; publish a new version")
        staging = self.releases / f".publish-{uuid4().hex}"
        try:
            checkpoint = staging / "checkpoint"
            checkpoint.mkdir(parents=True)
            for path in source.iterdir():
                if path.name in required or path.name in {"special_tokens_map.json", "sentencepiece.bpe.model", "added_tokens.json"}:
                    if path.is_symlink() or not path.is_file():
                        raise ValueError("Inference assets must be regular files")
                    shutil.copy2(path, checkpoint / path.name)
            manifest = {
                "schema_version": 1, "version": version, "family": "xlm_roberta",
                "training_run": training_run, "published_at": datetime.now(timezone.utc).isoformat(),
                "labels": list(LABELS), "max_length": WINDOW, "threshold": 0.5,
                "files": {p.name: sha256(p) for p in sorted(checkpoint.iterdir())},
            }
            (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            atomic_rename(staging, target)
        finally:
            if staging.exists() and staging.resolve().parent == self.releases.resolve() and staging.name.startswith(".publish-"):
                shutil.rmtree(staging)
        return self.load(version)

    def activate(self, version: str):
        from .model import EmotionModel

        candidate = EmotionModel(self.root, valid_version(version), strict=True)
        if candidate.predict("Сьогодні був звичайний спокійний день.")["status"] == "unavailable":
            raise ValueError("Candidate failed inference smoke check; active version unchanged")
        pointer = self.root / f".active-{uuid4().hex}.json"
        try:
            pointer.write_text(json.dumps({"version": version, "model_digest": candidate.release.digest}) + "\n", encoding="utf-8")
            atomic_rename(pointer, self.root / "active.json", replace=True)
        finally:
            pointer.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Manage local model releases.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("publish", "activate", "status"):
        sub = commands.add_parser(command)
        sub.add_argument("--storage", type=Path, default=Path(os.getenv("STILL_MODEL_STORAGE", str(DEFAULT_STORAGE))))
        if command != "status":
            sub.add_argument("--version", required=True)
        if command == "publish":
            sub.add_argument("--source", type=Path, required=True)
            sub.add_argument("--training-run", required=True)
    args = parser.parse_args()
    storage = LocalModelStorage(args.storage)
    if args.command == "publish":
        release = storage.publish(args.source, args.version, args.training_run)
        print(f"Published {release.version}: {release.checkpoint.parent}")
    elif args.command == "activate":
        storage.activate(args.version)
        print(f"Active version: {args.version}. Restart the backend to load it.")
    else:
        release = storage.resolve()
        print(json.dumps({"storage": str(storage.root), "active_version": release.version if release else None,
                          "digest": release.digest if release else None}, indent=2))


if __name__ == "__main__":
    main()
