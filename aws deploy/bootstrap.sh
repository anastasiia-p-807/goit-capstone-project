#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=4 update
apt-get -o Acquire::Retries=4 install -y docker.io docker-compose-v2 curl unzip sqlite3
if ! command -v aws >/dev/null; then
  staging=$(mktemp -d)
  curl -fsSL --retry 4 https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip -o "$staging/cli.zip"
  unzip -q "$staging/cli.zip" -d "$staging"
  "$staging/aws/install"
  rm -rf -- "$staging"
fi
systemctl enable --now docker
install -d -m 0755 /opt/still /opt/still/releases /opt/still/models
install -d -m 0700 -o 10001 -g 10001 /opt/still/data
