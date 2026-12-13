import json, os, time, uuid
from pathlib import Path
from fastapi import FastAPI, Depends, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.database import Base, engine, get_db
from app.models import Workflow, Run, Step, Approval
from app.engine import validate_definition, create_run, parse
from app.config import PLATFORM_TOKEN

BASE=Path(__file__).resolve().parents[1]
CATALOG=json.loads((BASE/"data/node_catalog.json").read_text(encoding="utf8"))
app=FastAPI(title="Relay – AI Workflow Orchestrator",version="1.0.0")
app.mount("/static", StaticFiles(directory=str(BASE/"frontend")), name="static")
Base.metadata.create_all(engine)

def auth(authorization: str|None=Header(default=None)):
    if authorization != f"Bearer {PLATFORM_TOKEN}":
        raise HTTPException(401,detail={"error":{"message":"Invalid or missing bearer token"}})

@app.on_event("startup")
def seed():
    from app.database import SessionLocal
    db=SessionLocal()
    try:
        seed_data=json.loads((BASE/"data/seed_workflows.json").read_text(encoding="utf8"))["workflows"]
        for d in seed_data:
            if not db.get(Workflow,d["id"]):
                db.add(Workflow(id=d["id"],name=d["name"],status="published",definition=json.dumps(d)))
        db.commit()
    finally: db.close()

@app.get("/",response_class=HTMLResponse)
def dashboard():
    return (BASE/"frontend/index.html").read_text(encoding="utf8")

@app.get("/health")
def health(): return {"status":"ok","service":"relay"}

@app.get("/workflows",dependencies=[Depends(auth)])
def list_workflows(db:Session=Depends(get_db)):
    return [{"id":w.id,"name":w.name,"status":w.status,"definition":parse(w.definition)} for w in db.scalars(select(Workflow)).all()]

@app.post("/workflows",dependencies=[Depends(auth)])
def create_workflow(d:dict,db:Session=Depends(get_db)):
    if not d.get("id"): d["id"]="wf_"+uuid.uuid4().hex[:8]
    if db.get(Workflow,d["id"]): raise HTTPException(409,detail={"error":{"message":"Workflow already exists"}})
    db.add(Workflow(id=d["id"],name=d.get("name","Untitled workflow"),status="draft",definition=json.dumps(d)))
    db.commit()
    return {"id":d["id"],"status":"draft"}

@app.get("/workflows/{wid}",dependencies=[Depends(auth)])
def get_workflow(wid:str,db:Session=Depends(get_db)):
    w=db.get(Workflow,wid)
    if not w: raise HTTPException(404,detail={"error":{"message":"Workflow not found"}})
    return {"id":w.id,"name":w.name,"status":w.status,"definition":parse(w.definition)}

@app.put("/workflows/{wid}",dependencies=[Depends(auth)])
def update_workflow(wid:str,d:dict,db:Session=Depends(get_db)):
    w=db.get(Workflow,wid)
    if not w: raise HTTPException(404,detail={"error":{"message":"Workflow not found"}})
    if w.status=="published": raise HTTPException(409,detail={"error":{"message":"Published workflows are frozen"}})
    d["id"]=wid; w.name=d.get("name",w.name); w.definition=json.dumps(d); db.commit()
    return {"id":wid,"status":w.status}

@app.post("/workflows/{wid}/publish",dependencies=[Depends(auth)])
def publish(wid:str,db:Session=Depends(get_db)):
    w=db.get(Workflow,wid)
    if not w: raise HTTPException(404,detail={"error":{"message":"Workflow not found"}})
    if w.status=="published": return {"id":wid,"status":"published"}
    try: validate_definition(parse(w.definition),CATALOG)
    except Exception as e: raise HTTPException(422,detail={"error":{"message":str(e)}})
    w.status="published"; db.commit()
    return {"id":wid,"status":"published"}

def trigger(w,body,db):
    if w.status!="published": raise HTTPException(409,detail={"error":{"message":"Workflow must be published before triggering"}})
    rid=create_run(db,w,body)
    return {"run_id":rid,"status":"queued"}

@app.post("/workflows/{wid}/trigger",dependencies=[Depends(auth)])
def manual_trigger(wid:str,payload:dict,db:Session=Depends(get_db)):
    w=db.get(Workflow,wid)
    if not w: raise HTTPException(404,detail={"error":{"message":"Workflow not found"}})
    if w.definition and parse(w.definition).get("trigger",{}).get("type") not in ("manual","webhook"):
        raise HTTPException(400,detail={"error":{"message":"Workflow does not support manual trigger"}})
    return trigger(w,payload.get("input",{}),db)

@app.post("/hooks/{wid}")
async def webhook(wid:str,request:Request,x_relay_secret:str|None=Header(default=None),db:Session=Depends(get_db)):
    w=db.get(Workflow,wid)
    if not w: raise HTTPException(404,detail={"error":{"message":"Workflow not found"}})
    d=parse(w.definition)
    if d["trigger"]["type"]!="webhook": raise HTTPException(400,detail={"error":{"message":"Workflow is not configured for webhooks"}})
    if x_relay_secret != d["trigger"].get("secret"): raise HTTPException(401,detail={"error":{"message":"Invalid webhook secret"}})
    return trigger(w,await request.json(),db)

@app.get("/runs",dependencies=[Depends(auth)])
def list_runs(db:Session=Depends(get_db)):
    return [run_view(r,db) for r in db.scalars(select(Run).order_by(Run.created_at.desc()).limit(100)).all()]

def run_view(r,db):
    steps=db.scalars(select(Step).where(Step.run_id==r.id).order_by(Step.id)).all()
    return {"run_id":r.id,"workflow_id":r.workflow_id,"status":r.status,"error":r.error,"steps_executed":r.steps_executed,
      "steps":[{"node_id":s.node_id,"type":s.node_type,"status":s.status,"attempt":s.attempt,
      "input":parse(s.input_json),"output":parse(s.output_json),"error":s.error,
      "started_at":s.started_at,"finished_at":s.finished_at,"duration_ms":s.duration_ms,
      "token_usage":parse(s.token_usage)} for s in steps]}

@app.get("/runs/{rid}",dependencies=[Depends(auth)])
def get_run(rid:str,db:Session=Depends(get_db)):
    r=db.get(Run,rid)
    if not r: raise HTTPException(404,detail={"error":{"message":"Run not found"}})
    return run_view(r,db)

@app.post("/runs/{rid}/cancel",dependencies=[Depends(auth)])
def cancel_run(rid:str,db:Session=Depends(get_db)):
    r=db.get(Run,rid)
    if not r: raise HTTPException(404,detail={"error":{"message":"Run not found"}})
    if r.status in ("succeeded","failed","cancelled"): raise HTTPException(409,detail={"error":{"message":"Run is already terminal"}})
    r.status="cancelled"; r.error="Cancelled by operator"; db.commit()
    return {"run_id":rid,"status":"cancelled"}

@app.get("/approvals",dependencies=[Depends(auth)])
def approvals(status:str|None=None,db:Session=Depends(get_db)):
    q=select(Approval)
    if status: q=q.where(Approval.status==status)
    return [{"id":a.id,"run_id":a.run_id,"node_id":a.node_id,"message":a.message,"status":a.status,
             "decided_by":a.decided_by,"decided_at":a.decided_at} for a in db.scalars(q).all()]

def decide(aid,approved,db):
    a=db.get(Approval,aid)
    if not a: raise HTTPException(404,detail={"error":{"message":"Approval not found"}})
    if a.status!="pending": raise HTTPException(409,detail={"error":{"message":"Approval already decided"}})
    a.status="approved" if approved else "rejected"; a.decided_by="demo-approver"; a.decided_at=time.time()
    r=db.get(Run,a.run_id)
    if approved:
        # Mark approval node as completed and resume at its next edge.
        snap=parse(r.snapshot); node=next(n for n in snap["nodes"] if n["id"]==a.node_id)
        step=db.scalars(select(Step).where(Step.run_id==r.id,Step.node_id==a.node_id)).first()
        if step:
            step.status="succeeded"; step.output_json=json.dumps({"decision":"approved","decided_by":a.decided_by})
        r.steps_executed+=1; r.current_node=node.get("next") or ""; r.status="queued"
    else:
        r.status="cancelled"; r.error="Approval rejected"
    db.commit()
    return {"approval_id":aid,"status":a.status,"run_id":r.id,"run_status":r.status}

@app.post("/approvals/{aid}/approve",dependencies=[Depends(auth)])
def approve(aid:str,db:Session=Depends(get_db)): return decide(aid,True,db)
@app.post("/approvals/{aid}/reject",dependencies=[Depends(auth)])
def reject(aid:str,db:Session=Depends(get_db)): return decide(aid,False,db)
