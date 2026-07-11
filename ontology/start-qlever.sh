#!/usr/bin/env bash
set -euo pipefail

readonly index_marker="/data/.gonefleek-index-ready"

cp /ontology/Qleverfile /data/Qleverfile
cp /ontology/gonefleek.ttl /data/gonefleek.ttl

ontology_hash="$(sha256sum /ontology/gonefleek.ttl | cut -d ' ' -f 1)"
indexed_hash=""
if [[ -f "${index_marker}" ]]; then
  read -r indexed_hash < "${index_marker}" || true
fi

if [[ "${indexed_hash}" != "${ontology_hash}" ]]; then
  qlever index \
    --name gonefleek \
    --format ttl \
    --input-files gonefleek.ttl \
    --cat-input-files "cat gonefleek.ttl" \
    --parallel-parsing false \
    --settings-json "$(cat /ontology/qlever.settings.json)" \
    --stxxl-memory 1G \
    --system native \
    --overwrite-existing
  printf '%s\n' "${ontology_hash}" > "${index_marker}"
fi

exec qlever-server \
  --index-basename gonefleek \
  --port 7019 \
  --memory-max-size 1G \
  --cache-max-size 512M \
  --cache-max-size-single-entry 128M \
  --cache-max-num-entries 100 \
  --default-query-timeout 30s \
  --access-token "${QLEVER_ACCESS_TOKEN:?QLEVER_ACCESS_TOKEN is required}" \
  --persist-updates \
  --log-level WARN
