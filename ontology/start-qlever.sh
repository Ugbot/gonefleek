#!/usr/bin/env bash
set -euo pipefail

readonly index_marker="/data/.gonefleek-index-ready"

cp /ontology/Qleverfile /data/Qleverfile
cp /ontology/gonefleek.ttl /data/gonefleek.ttl

if [[ ! -f "${index_marker}" ]]; then
  qlever index \
    --name gonefleek \
    --format ttl \
    --input-files gonefleek.ttl \
    --cat-input-files "cat gonefleek.ttl" \
    --parallel-parsing false \
    --settings-json "$(cat /ontology/qlever.settings.json)" \
    --stxxl-memory 1G \
    --system native
  touch "${index_marker}"
fi

exec qlever start \
  --name gonefleek \
  --port 7019 \
  --run-in-foreground \
  --system native \
  --memory-for-queries 1G \
  --cache-max-size 512M \
  --cache-max-size-single-entry 128M \
  --cache-max-num-entries 100 \
  --timeout 30s \
  --access-token "${QLEVER_ACCESS_TOKEN:?QLEVER_ACCESS_TOKEN is required}" \
  --persist-updates
