#!/bin/bash
# Runs as root through SSM. The publisher supplies a unique release directory.
set -euo pipefail
cd "$(dirname "$0")"
release=$PWD
base=/opt/still
exec 9>/run/still-deploy.lock
flock 9
source ./release.env
export AWS_DEFAULT_REGION
registry=${WEB_IMAGE%%/*}
aws ecr get-login-password | docker login --username AWS --password-stdin "$registry"

# Only publish a complete model directory to Compose.
model_dir="$base/models/$MODEL_DIGEST"
if [[ ! -d "$model_dir" ]]; then
  staging=$(mktemp -d "$base/models/.incoming-XXXXXX")
  trap 'rm -rf -- "$staging"' EXIT
  target="$staging/models/xlm_roberta/$MODEL_VERSION"
  mkdir -p "$target"
  aws s3 cp --recursive --only-show-errors "s3://$BUCKET/models/$MODEL_DIGEST/" "$target/"
  (cd "$target"; echo "$MODEL_DIGEST  manifest.json" | sha256sum -c -)
  chmod -R a+rX "$staging"
  mv -T "$staging" "$model_dir"
  trap - EXIT
fi
chmod 644 literature.sqlite3
[[ $(sqlite3 -readonly literature.sqlite3 'PRAGMA quick_check;') == ok ]]
hosts=localhost,127.0.0.1
origins=http://localhost:8000,http://127.0.0.1:8000
secure=0
proxy_config=Caddyfile
if [[ -n "$DOMAIN" ]]; then
  hosts="$hosts,$DOMAIN"
  origins="https://$DOMAIN"
  secure=1
  if [[ "$DOMAIN" =~ ^[0-9.]+$ ]]; then
    proxy_config=Caddyfile.ip
  fi
fi
cat release.env > .env
cat >> .env <<EOF
MODEL_DIR=$model_dir
ALLOWED_HOSTS=$hosts
ALLOWED_ORIGINS=$origins
SECURE_COOKIES=$secure
PROXY_CONFIG=$proxy_config
COMPOSE_PROFILES=$(if [[ -n "$DOMAIN" ]]; then echo public; fi)
EOF
docker compose pull

# Restore only onto a fresh host, before the first web process can open SQLite.
db="$base/data/journal.sqlite3"
if [[ ! -e "$db" ]]; then
  copies=$(aws s3api list-objects-v2 --bucket "$BUCKET" --prefix recovery/journal.sqlite3 \
    --no-paginate --max-keys 1 --query KeyCount --output text)
  if [[ "$copies" != 0 ]]; then
    restore=$(mktemp "$base/data/.restore-XXXXXX")
    aws s3 cp --only-show-errors "s3://$BUCKET/recovery/journal.sqlite3" "$restore"
    [[ $(sqlite3 -readonly "$restore" 'PRAGMA quick_check;') == ok ]]
    chown 10001:10001 "$restore"
    mv -T "$restore" "$db"
  fi
fi
printf 'BUCKET=%s\nexport AWS_DEFAULT_REGION=%s\n' "$BUCKET" "$AWS_DEFAULT_REGION" > "$base/backup.env"
install -m 0755 backup.sh "$base/backup.sh"
"$base/backup.sh"
cat >/etc/systemd/system/still-backup.service <<'EOF'
[Unit]
Description=Back up Still Journal SQLite to S3
[Service]
Type=oneshot
ExecStart=/opt/still/backup.sh
EOF
cat >/etc/systemd/system/still-backup.timer <<'EOF'
[Unit]
Description=Hourly Still Journal backup
[Timer]
OnCalendar=hourly
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now still-backup.timer

# Keep the previous Compose release available until web, model and catalog are ready.
previous=$(readlink -f "$base/current" || true)
rollback() {
  if [[ -f "$previous/.env" && "$previous" != "$release" ]]; then
    (cd "$previous" && docker compose up -d --remove-orphans)
  fi
}
if ! docker compose up -d --remove-orphans; then rollback; exit 1; fi
for attempt in {1..90}; do
  if curl -fsS --max-time 4 http://127.0.0.1:8000/api/ready >/dev/null &&
     { [[ -z "$DOMAIN" ]] || curl -fsS --max-time 4 --connect-to "$DOMAIN:443:127.0.0.1:443" "https://$DOMAIN/api/ready" >/dev/null; }; then
    "$base/backup.sh"
    ln -sfn "$release" "$base/current.next"
    mv -Tf "$base/current.next" "$base/current"
    exit 0
  fi
  sleep 2
done
rollback
exit 1
