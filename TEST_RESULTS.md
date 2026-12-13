# RELAY – AI WORKFLOW ORCHESTRATOR
# PROJECT TESTING REPORT

## 1. PROJECT INFORMATION

Project Name: Relay – AI Workflow Orchestrator  
Project Type: AI-first Workflow Automation Platform

Technology Stack:
- Python 3.12
- FastAPI
- SQLAlchemy
- SQLite
- HTTPX
- Mock World API
- Python Worker
- HTML, CSS, JavaScript

Testing Environment:
- Operating System: Windows
- Terminal: PowerShell
- Python Environment: Virtual Environment (.venv)
- API Server: http://127.0.0.1:8000
- Swagger Documentation: http://127.0.0.1:8000/docs
- Mock World: http://localhost:9210

------------------------------------------------------------

## 2. OVERALL TESTING SUMMARY

| No. | Feature | Result |
|---|---|---|
| 1 | FastAPI Backend | PASS |
| 2 | Workflow Execution | PASS |
| 3 | AI Classification | PASS |
| 4 | Conditional Routing | PASS |
| 5 | Human Approval | PASS |
| 6 | Approval Rejection | PASS |
| 7 | HTTP Integrations | PASS |
| 8 | Retry with Exponential Backoff | PASS - Basic behavior |
| 9 | Idempotency | PASS - Manual replay |
| 10 | Worker Restart Recovery | PASS - Manual test |
| 11 | Dashboard | PASS |
| 12 | Automated Tests | PASS - 3 tests |

------------------------------------------------------------

## 3. DETAILED TEST CASES WITH PROOF

### TEST CASE 01: FASTAPI BACKEND

Objective:
Verify that the FastAPI application starts successfully and exposes API endpoints.

Command:

uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

API Documentation:

http://127.0.0.1:8000/docs

Dashboard:

http://127.0.0.1:8000

Verification:
- FastAPI application started successfully.
- API endpoints were accessible.
- Workflow trigger endpoint was used.
- Run inspection endpoint returned workflow execution details.
- Swagger documentation was accessible.

Result: PASS

Evidence:
Successful API requests were used throughout workflow testing.

------------------------------------------------------------

### TEST CASE 02: WORKFLOW EXECUTION

Objective:
Verify that a workflow executes all configured nodes in the correct sequence.

Workflow:
wf_slow_fulfillment

Trigger Input:

{
    "input": {
        "order_id": "ord_2002",
        "customer_email": "relay-test@example.com"
    }
}

API Endpoint:

POST /workflows/wf_slow_fulfillment/trigger

Successful Run ID:

run_c4358b4e04f8

Actual API Response:

{
    "run_id": "run_c4358b4e04f8",
    "workflow_id": "wf_slow_fulfillment",
    "status": "succeeded",
    "error": "",
    "steps_executed": 4
}

Executed Nodes:

1. confirm - succeeded
2. pack_delay - succeeded
3. create_shipment - succeeded
4. shipped_notice - succeeded

Verification:
All four workflow nodes executed successfully.

Result: PASS

------------------------------------------------------------

### TEST CASE 03: AI CLASSIFICATION

Objective:
Verify that the AI node classifies incoming customer support requests.

Workflow:
wf_support_triage

Sample Classification Output:

{
    "category": "refund_request",
    "priority": "high",
    "summary": "Customer support request received."
}

Verification:
- Support message was processed.
- Category was identified as refund_request.
- Priority was classified as high.
- Classification output was passed to the next workflow node.

Implementation Note:
The project currently uses a local deterministic AI adapter. This test does not demonstrate integration with an external LLM provider.

Result: PASS

------------------------------------------------------------

### TEST CASE 04: CONDITIONAL ROUTING

Objective:
Verify that workflow execution follows the configured condition.

Workflow:
wf_support_triage

Actual Output:

{
    "result": true
}

Verification:
- Classification node executed successfully.
- Condition evaluated to true.
- Workflow proceeded to the approval gate.

Result: PASS

------------------------------------------------------------

### TEST CASE 05: HUMAN APPROVAL

Objective:
Verify that sensitive workflow actions wait for human approval before execution.

Workflow:
wf_support_triage

Successful Run ID:

run_45bf3d9d0e15

Approval Information:

{
    "decision": "approved",
    "decided_by": "demo-approver"
}

Refund Action Output:

{
    "status": "refunded",
    "reference_id": "ref_79e964f605",
    "amount_usd": 45.5
}

Notification Output:

{
    "delivered": true,
    "notification_id": "eml_9212af7241"
}

Verification:
- Approval gate was reached.
- Approval was granted.
- Refund action executed.
- Customer notification was delivered.
- Workflow completed successfully.

Result: PASS

------------------------------------------------------------

### TEST CASE 06: APPROVAL REJECTION

Objective:
Verify that rejecting an approval prevents the protected action from executing.

Run ID:

run_f439d11e634c

Approval ID:

apr_45b3c64299

Actual Run Information:

{
    "run_id": "run_f439d11e634c",
    "status": "cancelled",
    "error": "Approval rejected",
    "steps_executed": 2
}

Verification:
- Classification completed.
- Conditional routing completed.
- Approval was rejected.
- Workflow was cancelled.
- Refund and notification side effects were not executed.

Mock World Ledger Verification:
No refund or email side effects were recorded for this rejected run.

Result: PASS

------------------------------------------------------------

### TEST CASE 07: HTTP INTEGRATION

Objective:
Verify that the workflow can communicate with an external HTTP service.

Integration:
Mock World API

Endpoint:

POST http://localhost:9210/shipments

Sample Request:

{
    "order_id": "ord_2002"
}

Actual Response:

{
    "status": 201,
    "body": {
        "shipment_id": "shp_f2ee003f9f",
        "order_id": "ord_2002",
        "status": "created"
    }
}

Verification:
- HTTP POST request executed.
- Mock World returned HTTP 201 Created.
- Shipment ID was generated.
- Shipment details were passed to the next workflow node.

Result: PASS

------------------------------------------------------------

### TEST CASE 08: RETRY WITH EXPONENTIAL BACKOFF

Objective:
Verify that temporary HTTP failures trigger automatic retries.

Failure Simulation:

Mock World configuration:

{
    "mode": "down"
}

Observed Worker Output:

Temporary HTTP error 503. Retrying in 1 seconds (attempt 2/3)...

Temporary HTTP error 503. Retrying in 2 seconds (attempt 3/3)...

Request failed after 3 attempts. HTTP status: 503

Retry Configuration Verified in engine.py:

- Maximum attempts: 3
- Retryable HTTP status codes: 500, 502, 503, 504
- First retry delay: 1 second
- Second retry delay: 2 seconds
- Transport errors are also retried.

Verification:
- HTTP 503 was recognized as a temporary error.
- Automatic retry was triggered.
- Exponential backoff was applied.
- Request stopped after three failed attempts.

Result: PASS - Basic retry behavior verified.

Note:
The successful shipment run reported attempt=1. The worker logs showed two retry sequences, but they were not conclusively mapped to the shipment node. Therefore, shipment-specific retry behavior still requires a targeted test.

------------------------------------------------------------

### TEST CASE 09: IDEMPOTENCY

Objective:
Verify that repeated requests using the same idempotency key do not execute the same side effect twice.

Test Endpoint:

POST http://localhost:9210/email/send

Idempotency Key:

relay-manual-test-001

Sample Request:

{
    "to": "relay-test@example.com",
    "subject": "Idempotency Test",
    "message": "Testing duplicate request protection."
}

The same request was submitted twice using the same Idempotency-Key.

Mock World Ledger Output:

First Request:

{
    "action": "email.send",
    "idempotency_key": "relay-manual-test-001",
    "replayed": false,
    "status": 200
}

Second Request:

{
    "action": "email.send",
    "idempotency_key": "relay-manual-test-001",
    "replayed": true,
    "status": 200
}

Verification:
- First request executed normally.
- Second request was identified as a replay.
- Same idempotency key was reused.
- Ledger recorded the replay.

Result: PASS - Manual replay test.

------------------------------------------------------------

### TEST CASE 10: WORKER RESTART RECOVERY

Objective:
Verify that workflow execution can recover after the worker process is interrupted.

Test Procedure:
1. Started the workflow worker.
2. Triggered a slow-fulfillment workflow.
3. Interrupted the worker while the workflow was in the delay node.
4. Restarted the worker.
5. Inspected the workflow run.

Worker Command:

python -m app.worker

Worker Startup Output:

Relay worker started. Press Ctrl+C to stop.

Verification:
- Worker restarted successfully.
- Previously interrupted workflow was recovered.
- Workflow continued execution.
- Workflow eventually completed successfully.

Result: PASS - Manual recovery test.

Note:
This verifies recovery during the delay step. It does not establish recovery guarantees for every possible interruption point.

------------------------------------------------------------

### TEST CASE 11: DASHBOARD

Objective:
Verify that the Relay dashboard is accessible.

Dashboard URL:

http://127.0.0.1:8000

Verification:
- Dashboard was accessible through the local FastAPI application.
- Dashboard was used for workflow monitoring.
- API was used for workflow triggering and run inspection.

Result: PASS

------------------------------------------------------------

### TEST CASE 12: AUTOMATED PYTEST SUITE

Objective:
Execute the automated test suite and verify that the implemented tests pass.

Command:

python -m pytest -q

Actual Terminal Output:

...                                                                                                     [100%]

3 passed in 0.53s

Verification:
- Pytest executed successfully.
- All three currently defined automated tests passed.
- No test failures were reported.

Result: PASS

------------------------------------------------------------

## 4. ADDITIONAL FAILURE TESTING

### Test: Missing Workflow Input

Scenario:
Triggered slow fulfillment without the required customer_email field.

Observed Error:

ValueError: Unresolvable template reference: trigger.body.customer_email

Resolution:
Provided both required fields:

- order_id
- customer_email

The corrected workflow input allowed execution to proceed.

This confirmed that workflow template references require their corresponding trigger input fields.

### Test: Mock World Service Unavailable

Scenario:
Configured Mock World with:

{
    "mode": "down"
}

Observed:
HTTP 503 Service Unavailable.

The workflow correctly reported failure when the required service was unavailable.

Mock World was subsequently restored to normal mode.

------------------------------------------------------------

## 5. FINAL TEST EXECUTION SUMMARY

Total Feature Areas Reviewed: 12

Verified:
- FastAPI backend
- Workflow execution
- Local AI classification
- Conditional routing
- Human approval
- Approval rejection
- HTTP integrations
- Basic retry behavior
- Manual idempotency replay
- Worker restart recovery
- Dashboard access
- Automated test suite

Latest Automated Test Result:

3 passed in 0.53s

Overall Status:

RELAY PROTOTYPE TESTING COMPLETED SUCCESSFULLY.

------------------------------------------------------------

## 6. KNOWN LIMITATIONS

The following improvements remain:

1. Automated test coverage is currently limited to three tests.
2. AI classification uses a local deterministic adapter rather than a live LLM provider.
3. Durable scheduling and atomic worker claiming need improvement.
4. Approval-to-sensitive-action binding needs stronger guarantees.
5. Retry attempts are not persisted as separate execution records.
6. Concurrent idempotency requests may have a race condition.
7. Shipment-specific retry behavior needs a dedicated verification run.

The current implementation should be presented as a working prototype, not as a production-ready workflow orchestration platform.

------------------------------------------------------------

## 7. CONCLUSION

The Relay AI Workflow Orchestrator prototype was tested across its major implemented components.

The tests demonstrated successful workflow execution, AI-based classification using the local adapter, conditional routing, human approval and rejection, HTTP integrations, basic retry handling, idempotency replay, worker restart recovery, and dashboard accessibility.

The latest automated test execution completed successfully with three passing tests.

The observed results demonstrate that the core workflow orchestration functionality is operational and provide a foundation for further improvements and submission.

END OF REPORT