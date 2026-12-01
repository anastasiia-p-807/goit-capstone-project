#!/bin/bash
set -euo pipefail
umask 077
# Keep the latest consistent copy. S3 versioning retains prior uploads.
source /opt/still/backup.env
db=/opt/still/data/journal.sqlite3
[[ -f "$db" ]] || exit 0
exec 8>/run/still-backup.lock
flock 8
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
sqlite3 -readonly -cmd '.timeout 15000' "$db" ".backup '$tmp/journal.sqlite3'"
[[ $(sqlite3 -readonly "$tmp/journal.sqlite3" 'PRAGMA quick_check;') == ok ]]
aws s3 cp --only-show-errors "$tmp/journal.sqlite3" "s3://$BUCKET/recovery/journal.sqlite3"
