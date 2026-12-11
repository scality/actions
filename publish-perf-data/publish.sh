#!/usr/bin/env bash
# Publish a perf-data-hub ingestion envelope, authenticated with GitHub OIDC,
# then fetch the run's trend chart. Inputs come from action.yaml as env vars.
set -euo pipefail

PDH_URL=${PDH_URL%/}

# Prints one top-level field of the JSON document on stdin, or nothing.
json_field() {
    python3 -c '
import json, sys
try:
    value = json.load(sys.stdin).get(sys.argv[1])
except (ValueError, AttributeError):
    value = None
print("" if value is None else value)' "$1"
}

if [ ! -f "${ENVELOPE}" ]; then
    echo "::error::envelope not found: ${ENVELOPE}"
    exit 1
fi

# The runner sets both only when the job has `id-token: write`.
if [ -z "${ACTIONS_ID_TOKEN_REQUEST_URL:-}" ] || [ -z "${ACTIONS_ID_TOKEN_REQUEST_TOKEN:-}" ]; then
    echo "::error::no OIDC token can be requested: add 'id-token: write' to the job's permissions"
    exit 1
fi

# Responses are captured before being parsed, so that on an error status
# --fail-with-body leaves the reason in hand rather than in a broken pipe.
if ! RESPONSE=$(curl -sS --fail-with-body \
        -H "Authorization: bearer ${ACTIONS_ID_TOKEN_REQUEST_TOKEN}" \
        "${ACTIONS_ID_TOKEN_REQUEST_URL}&audience=${AUDIENCE}"); then
    echo "::error::could not get an OIDC token from GitHub: ${RESPONSE}"
    exit 1
fi
TOKEN=$(json_field value <<< "${RESPONSE}")
if [ -z "${TOKEN}" ]; then
    echo "::error::GitHub answered without an OIDC token"
    exit 1
fi
echo "::add-mask::${TOKEN}"

# 403 means the token verified but the repository is not on the hub's
# allowlist; 422 that the envelope does not match the schema.
if ! RESPONSE=$(curl -sS --fail-with-body -X POST "${PDH_URL}/api/v1/runs" \
        -H "Authorization: Bearer ${TOKEN}" \
        -H 'Content-Type: application/json' \
        --data-binary "@${ENVELOPE}"); then
    echo "::error::perf-data-hub rejected ${ENVELOPE}: ${RESPONSE}"
    exit 1
fi
RUN_ID=$(json_field id <<< "${RESPONSE}")
if ! [[ "${RUN_ID}" =~ ^[0-9]+$ ]]; then
    echo "::error::unexpected answer from perf-data-hub: ${RESPONSE}"
    exit 1
fi
echo "Published ${ENVELOPE} as run ${RUN_ID}"
echo "run-id=${RUN_ID}" >> "${GITHUB_OUTPUT}"
echo "Published run ${RUN_ID} to perf-data-hub (${ENVELOPE})" >> "${GITHUB_STEP_SUMMARY}"

if [ "${TREND}" != "true" ]; then
    echo "trend-png=" >> "${GITHUB_OUTPUT}"
    exit 0
fi

# Not fatal: the run is published either way. On an error status the hub's
# reason lands in the output file, so show it before dropping the file.
mkdir -p "$(dirname "${TREND_OUTPUT}")"
if curl -sS --fail-with-body -o "${TREND_OUTPUT}" \
        -H "Authorization: Bearer ${TOKEN}" \
        "${PDH_URL}/api/v1/runs/${RUN_ID}/trend.png${TREND_QUERY:+?${TREND_QUERY}}"; then
    echo "trend-png=${TREND_OUTPUT}" >> "${GITHUB_OUTPUT}"
else
    REASON=$(head -c 500 "${TREND_OUTPUT}" 2> /dev/null | tr '\n' ' ' || true)
    rm -f "${TREND_OUTPUT}"
    echo "::warning::no trend chart for run ${RUN_ID}: ${REASON:-no response body}"
    echo "trend-png=" >> "${GITHUB_OUTPUT}"
fi
