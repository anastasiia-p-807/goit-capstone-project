"""Publish Still Journal to an existing Terraform stack. Run with --help for options."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
APP = HERE.parent
sys.path.insert(0, str(APP))
from backend.model_storage import LocalModelStorage


def run(*args, capture=False, stdin=None):
    result = subprocess.run(args, check=True, text=True, input=stdin,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else None


def snapshot(source, destination):
    with closing(sqlite3.connect(source.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError(f"SQLite check failed for {source.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=["podman", "docker"], default=os.getenv("STILL_BUILD_ENGINE", "podman"))
    parser.add_argument("--model-version", default=os.getenv("STILL_RELEASE_VERSION", "v1"))
    parser.add_argument("--catalog", type=Path, default=Path(os.getenv("STILL_RELEASE_CATALOG",
                                                                       APP.parent / "data/literature.sqlite3")))
    parser.add_argument("--seed-journal", type=Path, default=os.getenv("STILL_SEED_JOURNAL") or None,
                        help="First deploy only: upload a consistent copy of this existing journal.")
    args = parser.parse_args()
    for tool in ("terraform", "aws", args.engine):
        if not shutil.which(tool):
            parser.error(f"{tool} is required")
    model = LocalModelStorage(APP / "StorageS3").load(args.model_version)
    cfg = json.loads(os.getenv("STILL_DEPLOYMENT_JSON") or
                     run("terraform", f"-chdir={HERE}", "output", "-json", "deployment", capture=True))
    region, host = cfg["region"], cfg["instance_id"]
    bucket, repo = cfg["bucket"], cfg["repository"]
    os.environ["AWS_PAGER"] = ""

    def aws(*parts, capture=False):
        return run("aws", "--region", region, *parts, capture=capture)

    def wait_online():
        for _ in range(120):
            state = aws("ssm", "describe-instance-information", "--filters",
                        f"Key=InstanceIds,Values={host}", "--query", "InstanceInformationList[0].PingStatus",
                        "--output", "text", capture=True)
            if state == "Online":
                return
            time.sleep(5)
        raise RuntimeError("EC2 is offline in SSM. Start the instance and check its network and IAM role.")

    release = uuid4().hex
    with tempfile.TemporaryDirectory() as scratch:
        temp = Path(scratch)
        snapshot(args.catalog, temp / "literature.sqlite3")
        with closing(sqlite3.connect(temp / "literature.sqlite3")) as db:
            for table in ("sources", "reading_units", "recommendation_mappings", "markers"):
                db.execute(f"SELECT 1 FROM {table} LIMIT 1")
        if args.seed_journal:
            snapshot(args.seed_journal, temp / "journal.sqlite3")
            with closing(sqlite3.connect(temp / "journal.sqlite3")) as db:
                db.execute("SELECT 1 FROM entries LIMIT 1")

        wait_online()
        registry = repo.split("/")[0]
        token = aws("ecr", "get-login-password", capture=True)
        run(args.engine, "login", "--username", "AWS", "--password-stdin", registry, stdin=token + "\n")
        images = {}
        for target in ("web", "inference"):
            tag = f"{target}-{release}"
            image = f"{repo}:{tag}"
            run(args.engine, "build", "--platform", "linux/amd64", "--target", target, "-t", image, str(APP))
            run(args.engine, "push", image)
            digest = aws("ecr", "describe-images", "--repository-name", repo.split("/", 1)[1],
                         "--image-ids", f"imageTag={tag}", "--query", "imageDetails[0].imageDigest",
                         "--output", "text", capture=True)
            images[target] = f"{repo}@{digest}"

        prefix = f"models/{model.digest}"
        existing = aws("s3api", "list-objects-v2", "--bucket", bucket, "--prefix", prefix + "/manifest.json",
                       "--no-paginate", "--max-keys", "1", "--query", "KeyCount", "--output", "text", capture=True)
        if existing == "0":
            dest = f"s3://{bucket}/{prefix}"
            aws("s3", "cp", "--only-show-errors", "--recursive", str(model.checkpoint), dest + "/checkpoint/")
            aws("s3", "cp", "--only-show-errors", str(model.checkpoint.parent / "manifest.json"), dest + "/manifest.json")

        if args.seed_journal:
            aws("s3api", "put-object", "--bucket", bucket, "--key", "recovery/journal.sqlite3",
                "--if-none-match", "*", "--body", str(temp / "journal.sqlite3"))

        env = {"AWS_DEFAULT_REGION": region, "BUCKET": bucket, "WEB_IMAGE": images["web"],
               "MODEL_IMAGE": images["inference"], "MODEL_VERSION": model.version,
               "MODEL_DIGEST": model.digest, "DOMAIN": cfg["domain"]}
        (temp / "release.env").write_text("".join(f"{key}={value}\n" for key, value in env.items()),
                                          encoding="ascii", newline="\n")
        bundle = temp / "app.tar.gz"
        deployment_files = ("compose.yaml", "Caddyfile", "Caddyfile.ip", "activate.sh", "backup.sh")
        with tarfile.open(bundle, "w:gz") as archive:
            for name in deployment_files:
                # Windows checkouts can use CRLF. Linux scripts and Compose receive LF.
                (temp / name).write_bytes((HERE / name).read_bytes().replace(b"\r\n", b"\n"))
            for name in (*deployment_files, "release.env", "literature.sqlite3"):
                archive.add(temp / name, arcname=name)
        bundle_uri = f"s3://{bucket}/releases/{release}/app.tar.gz"
        aws("s3", "cp", "--only-show-errors", str(bundle), bundle_uri)
        checksum = hashlib.sha256(bundle.read_bytes()).hexdigest()
        commands = ["set -eu", "cloud-init status --wait >/dev/null || test $? -eq 2",
                    "command -v aws >/dev/null", "docker compose version",
                    f"install -d /opt/still/releases/{release}", f"cd /opt/still/releases/{release}",
                    f"aws s3 cp --region {region} --only-show-errors {bundle_uri} app.tar.gz",
                    f"echo '{checksum}  app.tar.gz' | sha256sum -c -", "tar -xzf app.tar.gz", "bash activate.sh"]
        spec = {"InstanceIds": [host], "DocumentName": "AWS-RunShellScript",
                "Parameters": {"commands": commands, "executionTimeout": ["1800"]}}
        request = temp / "command.json"
        request.write_text(json.dumps(spec), encoding="ascii")
        command = aws("ssm", "send-command", "--cli-input-json", f"file://{request}",
                      "--query", "Command.CommandId", "--output", "text", capture=True)
        print(f"SSM command {command} on {host}", flush=True)
        for _ in range(390):
            status = aws("ssm", "list-command-invocations", "--command-id", command, "--instance-id", host,
                         "--query", "CommandInvocations[0].Status", "--output", "text", capture=True)
            if status == "Success":
                print(f"Release {release} ready. Model {model.version}.")
                return
            if status not in ("Pending", "InProgress", "Delayed", "None"):
                raise RuntimeError(f"Deployment {status}. Inspect SSM command {command} in {region}.")
            time.sleep(5)
        raise TimeoutError(f"Inspect SSM command {command} before retrying.")


if __name__ == "__main__":
    main()
