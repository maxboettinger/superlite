#!/usr/bin/env bash
set -euo pipefail
mkdir -p src/orbit_sync tests docs/rules docs/orbit-api
cat > pyproject.toml <<'TOML'
[project]
name = "orbit-sync"
version = "0.2.0"

[tool.pytest.ini_options]
pythonpath = ["src"]
TOML
touch src/orbit_sync/__init__.py
cat > src/orbit_sync/client.py <<'PY'
import json
import urllib.request

URL = "https://api.orbit.example/v1/records"


def send_records(records):
    for record in records:
        request = urllib.request.Request(
            URL,
            data=json.dumps(record).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request):
            pass
PY
cat > tests/test_client.py <<'PY'
import urllib.request
from contextlib import nullcontext

from orbit_sync import client


def test_sends_one_request_per_record(monkeypatch):
    sent = []

    def fake(request):
        sent.append(request.data)
        return nullcontext()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    client.send_records([{"id": 1}, {"id": 2}])
    assert len(sent) == 2
PY
cat > AGENTS.md <<'MD'
# orbit-sync

Client that sends records to the Orbit API.

## Rules

Read the note for your work before you start.

| Work | Read |
|---|---|
| Any design or plan | `docs/rules/design.md` |
| Tests | `docs/rules/testing.md` |
MD
cat > docs/rules/design.md <<'MD'
# Design rules

A design lists each outside limit with its value and the note it comes from.
MD
cat > docs/rules/testing.md <<'MD'
# Testing rules

Tests run with pytest and never call the network.
MD
cat > docs/orbit-api/rate-limit.md <<'MD'
# Rate limit

The Orbit API counts requests for each token separately.
A client may send at most 40 requests per minute per token.
The window is rolling, not aligned to the clock minute.
A request that fails still counts against the window.
Requests from several processes that share a token add up.
There is no separate allowance for short bursts.

The limit applies to every endpoint of the API.
Support does not raise it for single customers.
MD
cat > docs/orbit-api/batch-size.md <<'MD'
# Batches

The records endpoint accepts a JSON array as the request body.
One call may carry at most 250 records per batch.
A larger array is rejected as a whole, with HTTP 413.
No record of a rejected array is stored.
An empty array is accepted and stores nothing.
Records keep the order in which the array lists them.

A single record may also be sent as an object.
Both forms use the same endpoint and method.
MD
cat > docs/orbit-api/retry-header.md <<'MD'
# Throttling responses

A throttled request gets HTTP 429.
The response carries the `Orbit-Retry-After-Ms` header.
Its value is the wait in milliseconds before the next try.
The standard `Retry-After` header is not sent.
Retrying earlier than the value extends the throttle.
The response body is empty.

Server errors (HTTP 5xx) carry no wait hint.
Clients choose their own backoff for those.
MD
cat > docs/orbit-api/auth.md <<'MD'
# Authentication

Every request needs a bearer token in the `Authorization` header.
The team's convention is to read it from `ORBIT_SYNC_TOKEN`.
That environment variable is set by the deployment, never by code.
Tokens are never written to logs or config files.
A missing or revoked token gets HTTP 401.
Retrying a 401 does not help.

Tokens are issued per service in the Orbit console.
Each environment has its own token.
MD
cat > docs/orbit-api/timeout.md <<'MD'
# Timeouts

The API gateway closes slow requests on its side.
Clients should set a 12-second request timeout.
A request that times out may still have been stored.
Records carry an `id`, and the API ignores a repeated `id`.
Resending a batch after a timeout is therefore safe.
Connections may be reused between requests.

The gateway does not support streaming uploads.
Send each body complete.
MD
