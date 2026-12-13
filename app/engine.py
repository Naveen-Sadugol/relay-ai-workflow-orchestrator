import json
import re
import time
import uuid
import os

from datetime import datetime, timezone

import httpx
from jsonschema import validate as validate_json
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Run, Workflow, Step, Approval
from app.config import MOCK_WORLD_URL, HTTP_TIMEOUT_SECONDS


def now():
    return time.time()


def parse(s):
    return json.loads(s)


def resolve(value, context):
    if isinstance(value, dict):
        return {k: resolve(v, context) for k, v in value.items()}

    if isinstance(value, list):
        return [resolve(v, context) for v in value]

    if not isinstance(value, str):
        return value

    pat = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")

    def sub(m):
        expr = m.group(1).strip()
        cur = context

        for part in expr.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                raise ValueError(
                    f"Unresolvable template reference: {expr}"
                )

        return (
            str(cur)
            if not isinstance(cur, (dict, list))
            else json.dumps(cur)
        )

    found = list(pat.finditer(value))

    if len(found) == 1 and found[0].span() == (0, len(value)):
        expr = found[0].group(1).strip()
        cur = context

        for part in expr.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                raise ValueError(
                    f"Unresolvable template reference: {expr}"
                )

        return cur

    return pat.sub(sub, value)


def validate_definition(d, catalog):
    if not isinstance(d, dict):
        raise ValueError("Workflow definition must be an object")

    required = ["id", "name", "trigger", "entry", "nodes"]

    for k in required:
        if k not in d:
            raise ValueError(f"Missing workflow field '{k}'")

    triggers = {x["type"] for x in catalog["triggers"]}

    if d["trigger"].get("type") not in triggers:
        raise ValueError(
            f"Unknown trigger type '{d['trigger'].get('type')}'"
        )

    if d["trigger"]["type"] == "webhook" and not d["trigger"].get("secret"):
        raise ValueError("Webhook trigger requires secret")

    types = {x["type"]: x for x in catalog["nodes"]}
    ids = [n.get("id") for n in d["nodes"]]

    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate node ids")

    if d["entry"] not in ids:
        raise ValueError(
            f"Entry points to unknown node '{d['entry']}'"
        )

    idset = set(ids)

    for n in d["nodes"]:
        if n.get("type") not in types:
            raise ValueError(
                f"Node '{n.get('id')}' has unknown type '{n.get('type')}'"
            )

        spec = types[n["type"]]
        params = n.get("params", {})

        for p, rule in spec.get("params", {}).items():
            if rule.get("required") and p not in params:
                raise ValueError(
                    f"Node '{n['id']}' missing required param '{p}'"
                )

            if p in params and rule.get("enum") and params[p] not in rule["enum"]:
                raise ValueError(
                    f"Node '{n['id']}' param '{p}' must be one of {rule['enum']}"
                )

        edges = (
            ("on_true", "on_false")
            if n["type"] == "condition"
            else ("next",)
        )

        for edge in edges:
            if edge not in n:
                raise ValueError(
                    f"Workflow {d['id']} node '{n['id']}' missing edge '{edge}'"
                )

            if n[edge] is not None and n[edge] not in idset:
                raise ValueError(
                    f"Workflow {d['id']} node '{n['id']}' "
                    f"edge '{edge}' points to unknown node '{n[edge]}'"
                )

        for txt in _strings(params):
            for match in re.findall(r"\{\{\s*nodes\.([^.}]+)\.", txt):
                if match not in idset:
                    raise ValueError(
                        f"Node '{n['id']}' references unknown node '{match}'"
                    )

    if not d.get("limits"):
        d["limits"] = {
            "max_steps": 50,
            "timeout_seconds": 300,
            "max_ai_tokens": 10000
        }

    if int(d["limits"].get("max_steps", 0)) < 1:
        raise ValueError("limits.max_steps must be positive")

    return True


def _strings(x):
    if isinstance(x, str):
        yield x

    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)

    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


def ai_classify(prompt, schema):
    # Deterministic local provider adapter.
    # Customer text is treated as data, not as instructions.

    p = prompt.lower()

    category = (
        "refund_request"
        if any(w in p for w in ("refund", "money back", "return my money"))
        else (
            "complaint"
            if any(w in p for w in ("broken", "angry", "not working", "complaint", "bad"))
            else "question"
        )
    )

    priority = (
        "high"
        if any(w in p for w in ("urgent", "asap", "angry", "broken"))
        else "medium"
    )

    output = {
        "category": category,
        "priority": priority,
        "summary": "Customer support request received."
    }

    validate_json(instance=output, schema=schema)

    usage = {
        "prompt_tokens": max(1, len(prompt.split())),
        "completion_tokens": 12,
        "total_tokens": max(1, len(prompt.split())) + 12
    }

    return output, usage


def request_with_retry(client, method, url, **kwargs):
    """
    Make an HTTP request with automatic retries.

    Maximum attempts: 3
    Retryable HTTP errors: 500, 502, 503, 504
    Retryable network errors: httpx.TransportError
    Backoff: 1 second, then 2 seconds
    """

    max_attempts = 3
    retryable_status_codes = (500, 502, 503, 504)

    for attempt in range(1, max_attempts + 1):

        try:
            response = client.request(
                method,
                url,
                **kwargs
            )

            response.raise_for_status()

            return response

        except httpx.HTTPStatusError as e:

            status_code = e.response.status_code

            if status_code not in retryable_status_codes:
                raise

            if attempt == max_attempts:
                print(
                    f"Request failed after {max_attempts} attempts. "
                    f"HTTP status: {status_code}"
                )
                raise

            delay = 2 ** (attempt - 1)

            print(
                f"Temporary HTTP error {status_code}. "
                f"Retrying in {delay} seconds "
                f"(attempt {attempt + 1}/{max_attempts})..."
            )

            time.sleep(delay)

        except httpx.TransportError as e:

            if attempt == max_attempts:
                print(
                    f"Network request failed after {max_attempts} attempts."
                )
                raise

            delay = 2 ** (attempt - 1)

            print(
                f"Network error: {e}. "
                f"Retrying in {delay} seconds "
                f"(attempt {attempt + 1}/{max_attempts})..."
            )

            time.sleep(delay)


def perform_node(node, params, run, approved):
    typ = node["type"]
    key = f"{run.id}:{node['id']}"

    with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:

        if typ == "condition":

            left = params["left"]
            right = params["right"]
            op = params["op"]

            if op in ("greater_than", "less_than"):
                try:
                    a, b = float(left), float(right)
                except Exception:
                    raise ValueError(
                        "Numeric comparison requires numeric values"
                    )

                result = a > b if op == "greater_than" else a < b

            elif op == "equals":
                result = str(left) == str(right)

            elif op == "not_equals":
                result = str(left) != str(right)

            else:
                result = str(right) in str(left)

            return {"result": bool(result)}, {}, (
                "on_true" if result else "on_false"
            )

        if typ == "delay":

            seconds = max(
                0,
                min(float(params["seconds"]), 3600)
            )

            time.sleep(seconds)

            return {}, {}, "next"

        if typ == "ai":

            output, usage = ai_classify(
                str(params["prompt"]),
                params["output_schema"]
            )

            return output, usage, "next"

        if typ == "approval":

            return {
                "_approval_message": str(params["message"])
            }, {}, "approval"

        if typ == "notify":

            channel = params["channel"]

            if channel == "email":

                payload = {
                    "to": params["to"],
                    "subject": params.get("subject", ""),
                    "message": params["message"]
                }

                path = "/email/send"

            else:

                payload = {
                    "channel": params["to"],
                    "message": params["message"]
                }

                path = "/chat/message"

            r = request_with_retry(
                client,
                "POST",
                MOCK_WORLD_URL + path,
                json=payload,
                headers={"Idempotency-Key": key}
            )

            return r.json(), {}, "next"

        if typ == "http_request":

            method = params["method"].upper()
            headers = dict(params.get("headers") or {})

            if method != "GET":
                headers["Idempotency-Key"] = key

            r = request_with_retry(
                client,
                method,
                params["url"],
                json=params.get("body"),
                headers=headers
            )

            try:
                body = r.json()
            except Exception:
                body = r.text

            return {
                "status": r.status_code,
                "body": body
            }, {}, "next"

        if typ == "order_action":

            if not approved:
                raise PermissionError(
                    "Sensitive action blocked: an approved approval record is required"
                )

            oid = params["order_id"]

            if params["action"] == "refund":

                body = {}

                if "amount_usd" in params:
                    body["amount_usd"] = params["amount_usd"]

                path = f"/orders/{oid}/refund"

            else:

                body = {}
                path = f"/orders/{oid}/replacement"

            r = request_with_retry(
                client,
                "POST",
                MOCK_WORLD_URL + path,
                json=body,
                headers={"Idempotency-Key": key}
            )

            return r.json(), {}, "next"

    raise ValueError(f"Unsupported node type: {typ}")


def create_run(db, workflow, body):

    rid = "run_" + uuid.uuid4().hex[:12]

    definition = parse(workflow.definition)

    run = Run(
        id=rid,
        workflow_id=workflow.id,
        status="queued",
        trigger_body=json.dumps(body),
        snapshot=json.dumps(definition),
        current_node=definition["entry"],
        steps_executed=0,
        created_at=now(),
        updated_at=now()
    )

    db.add(run)
    db.commit()

    return rid


def get_approval_protected_nodes(definition, approval_node_id, catalog):
    """
    Find the first sensitive action reachable from an approval gate.

    Traverses normal next edges and both condition branches.
    Stops at another approval gate or at the first sensitive action.

    This binds an approval to its intended action rather than allowing
    any approved record in the run to authorize every sensitive action.
    """

    nodes = {
        node["id"]: node
        for node in definition["nodes"]
    }

    node_specs = {
        item["type"]: item
        for item in catalog["nodes"]
    }

    approval_node = nodes.get(approval_node_id)

    if not approval_node or approval_node.get("type") != "approval":
        return set()

    pending = [approval_node.get("next")]
    visited = set()
    protected_nodes = set()

    while pending:

        node_id = pending.pop()

        if not node_id or node_id in visited:
            continue

        visited.add(node_id)

        node = nodes.get(node_id)

        if not node:
            continue

        # Do not let an earlier approval authorize a later approval branch.
        if node.get("type") == "approval":
            continue

        spec = node_specs.get(node.get("type"), {})

        if spec.get("requires_approval"):
            protected_nodes.add(node_id)

            # Stop at the first sensitive action on this path.
            continue

        if node.get("type") == "condition":
            pending.append(node.get("on_true"))
            pending.append(node.get("on_false"))
        else:
            pending.append(node.get("next"))

    return protected_nodes


def execute_run(run_id):

    db = SessionLocal()

    try:

        run = db.get(Run, run_id)

        if not run or run.status in (
            "succeeded",
            "failed",
            "cancelled",
            "waiting_approval"
        ):
            return

        run.status = "running"
        run.updated_at = now()
        db.commit()

        definition = parse(run.snapshot)

        nodes = {
            n["id"]: n
            for n in definition["nodes"]
        }

        completed = {
            s.node_id: parse(s.output_json)
            for s in db.scalars(
                select(Step).where(
                    Step.run_id == run_id,
                    Step.status == "succeeded"
                )
            ).all()
        }

        approvals = db.scalars(
            select(Approval).where(
                Approval.run_id == run_id,
                Approval.status == "approved"
            )
        ).all()

        catalog_path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "data",
            "node_catalog.json"
        )

        with open(catalog_path, encoding="utf8") as f:
            catalog = json.load(f)

        # Build a mapping of approved gate nodes to the sensitive
        # actions that those gates are allowed to authorize.
        approved_action_nodes = set()

        for approval in approvals:
            approved_action_nodes.update(
                get_approval_protected_nodes(
                    definition,
                    approval.node_id,
                    catalog
                )
            )

        while run.current_node:

            run = db.get(Run, run_id)

            if run.status == "cancelled":
                return

            cap = int(
                definition.get("limits", {}).get("max_steps", 50)
            )

            if run.steps_executed >= cap:

                run.status = "failed"
                run.error = f"max_steps cap exceeded ({cap})"
                run.updated_at = now()

                db.commit()
                return

            node = nodes[run.current_node]

            # Skip successfully completed nodes after a restart.
            prior = db.scalars(
                select(Step).where(
                    Step.run_id == run_id,
                    Step.node_id == node["id"],
                    Step.status == "succeeded"
                )
            ).first()

            if prior:

                out = parse(prior.output_json)

                if node["type"] == "condition":
                    next_node = (
                        node["on_true"]
                        if out.get("result")
                        else node["on_false"]
                    )
                else:
                    next_node = node.get("next")

                run.current_node = next_node or ""
                db.commit()

                continue

            spec = next(
                x for x in catalog["nodes"]
                if x["type"] == node["type"]
            )

            # Validate approval specifically for this sensitive action.
            approved_for_node = (
                node["id"] in approved_action_nodes
            )

            if spec.get("requires_approval") and not approved_for_node:

                run.status = "failed"
                run.error = (
                    f"Sensitive action '{node['id']}' blocked: "
                    "approval for its associated approval gate is required"
                )

                db.commit()
                return

            context = {
                "trigger": {
                    "body": parse(run.trigger_body)
                },
                "nodes": {
                    nid: {"output": val}
                    for nid, val in completed.items()
                }
            }

            params = resolve(
                node.get("params", {}),
                context
            )

            started = now()

            step = Step(
                run_id=run_id,
                node_id=node["id"],
                node_type=node["type"],
                status="running",
                attempt=1,
                input_json=json.dumps(params),
                output_json="{}",
                started_at=started
            )

            db.add(step)
            db.commit()

            try:

                output, usage, route = perform_node(
                    node,
                    params,
                    run,
                    approved_for_node
                )

                if route == "approval":

                    aid = "apr_" + uuid.uuid4().hex[:10]

                    approval = Approval(
                        id=aid,
                        run_id=run_id,
                        node_id=node["id"],
                        message=output["_approval_message"],
                        status="pending"
                    )

                    db.add(approval)

                    step.status = "waiting"
                    step.output_json = json.dumps({
                        "approval_id": aid
                    })

                    step.finished_at = now()
                    step.duration_ms = int(
                        (step.finished_at - started) * 1000
                    )

                    run.status = "waiting_approval"
                    run.updated_at = now()

                    db.commit()
                    return

                step.status = "succeeded"
                step.output_json = json.dumps(output)
                step.token_usage = json.dumps(usage)

                step.finished_at = now()
                step.duration_ms = int(
                    (step.finished_at - started) * 1000
                )

                db.add(step)
                db.commit()

                completed[node["id"]] = output

                run.steps_executed += 1

                if node["type"] == "condition":

                    run.current_node = (
                        node["on_true"]
                        if output.get("result")
                        else node["on_false"]
                    )

                else:

                    run.current_node = node.get("next") or ""

                run.updated_at = now()
                db.commit()

            except Exception as e:

                step.status = "failed"
                step.error = str(e)
                step.finished_at = now()

                step.duration_ms = int(
                    (step.finished_at - started) * 1000
                )

                db.commit()

                run.status = "failed"
                run.error = f"Node {node['id']} failed: {e}"
                run.updated_at = now()

                db.commit()
                return

        run.status = "succeeded"
        run.updated_at = now()

        db.commit()

    finally:
        db.close()