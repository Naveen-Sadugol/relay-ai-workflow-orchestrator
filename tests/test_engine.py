import json
from app.engine import resolve, validate_definition

def test_template_resolution():
    ctx={"trigger":{"body":{"name":"Maya"}},"nodes":{}}
    assert resolve("Hello {{trigger.body.name}}",ctx)=="Hello Maya"

def test_schema_validation():
    from app.engine import ai_classify
    from jsonschema import ValidationError
    schema={"type":"object","required":["category"],"properties":{"category":{"type":"string"}}}
    out,_=ai_classify("please refund my order",schema)
    assert out["category"]=="refund_request"

def test_publish_validation_rejects_unknown_type():
    catalog={"triggers":[{"type":"manual"}],"nodes":[{"type":"notify","params":{"message":{"required":True}}}]}
    d={"id":"x","name":"x","trigger":{"type":"manual"},"entry":"n","limits":{"max_steps":2},
       "nodes":[{"id":"n","type":"teleport","params":{},"next":None}]}
    try: validate_definition(d,catalog)
    except ValueError as e: assert "unknown type" in str(e)
    else: assert False
