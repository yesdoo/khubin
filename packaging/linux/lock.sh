#!/bin/bash
# Writes requirements.txt in this folder: every package of ../../requirements.txt with all that it needs, exact versions and checksums, for the
# Python versions that Khubin runs on. Needs uv (https://docs.astral.sh/uv).
set -euo pipefail
cd "$(dirname "$0")/../.."
uv pip compile --quiet --universal --python-version 3.12 --generate-hashes --no-annotate --custom-compile-command packaging/linux/lock.sh \
  requirements.txt -o packaging/linux/requirements.txt
