# Relay – AI Workflow Orchestrator

A runnable Airtribe capstone implementation using FastAPI, SQLite, a durable database-backed worker, typed workflow nodes, approvals, traces, idempotency keys, and a browser console.

## Requirements
- Python 3.10+
- VS Code
- The supplied mock-world script

## Windows / VS Code setup

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python scripts/validate_pack.py
```

Open four VS Code terminals:

**Terminal 1 – mock world**
```powershell
python scripts/mock_world.py --port 9210
```

**Terminal 2 – API**
```powershell
uvicorn app.main:app --reload --port 8080
```

**Terminal 3 – worker**
```powershell
python -m app.worker
```

Open http://localhost:8080 for the console and http://localhost:8080/docs for Swagger.

Default API token: `relay-demo-token`. Swagger requests need `Authorization: Bearer relay-demo-token`.

## API
- `GET /workflows`
- `POST /workflows`
- `GET /workflows/{id}`
- `PUT /workflows/{id}` (draft only)
- `POST /workflows/{id}/publish`
- `POST /workflows/{id}/trigger` with `{"input": {...}}`
- `POST /hooks/{id}` with `X-Relay-Secret`
- `GET /runs`, `GET /runs/{id}`
- `POST /runs/{id}/cancel`
- `GET /approvals?status=pending`
- `POST /approvals/{id}/approve`
- `POST /approvals/{id}/reject`

## Architecture and recovery
The API writes a run, immutable workflow snapshot, and queue state (`queued`) to SQLite and returns immediately. The worker polls queued or interrupted running runs. Each completed node has a persisted trace row and output. On restart, the worker resumes from the persisted `current_node` and skips completed nodes. External side effects use `{run_id}:{node_id}` as `Idempotency-Key`, so the mock world absorbs a repeated request if a crash happens after the external action but before local acknowledgment.

Run states: `queued -> running -> waiting_approval -> queued -> running -> succeeded`; failures end `failed`; approval rejection or operator cancellation ends `cancelled`.

Approval is persisted separately. The engine checks the approval record before any catalog node marked `requires_approval` executes. `limits.max_steps` is enforced by the engine.

## AI provider
The `ai_classify` adapter is a deterministic local mock implementation to keep the project runnable without a paid API key. It classifies support requests and validates the output using the workflow's JSON Schema. Replace this adapter with a real provider when desired. Token counts are estimated for demonstration.

## Tests and verification
```powershell
pytest -q
python scripts/smoke_test.py --url http://localhost:8080 --token relay-demo-token
```

For a kill-and-resume drill, reset the world, trigger `wf_slow_fulfillment`, stop the worker during `pack_delay`, restart it, then run:
```powershell
python scripts/duplication_check.py --url http://localhost:9210
```

## Known limitations
This capstone implementation uses SQLite and a single worker for a local demo. It uses a deterministic mock AI adapter rather than a hosted LLM. Retry/backoff, schedule triggers, NL compilation, multi-worker leases, and advanced token/time budgets are not implemented in this starter build. For production, use a broker/queue with leases, stronger auth, secret encryption, structured migrations, and distributed tracing.
