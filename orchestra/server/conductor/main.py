"""지휘 서버. 실행: uvicorn conductor.main:app --host 0.0.0.0 --port 8765"""
import asyncio
import os

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI, Header, HTTPException  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import pipelines, store  # noqa: E402
from .adapters import MEMBERS, ask  # noqa: E402

app = FastAPI(title="AI Orchestra Conductor")
TOKEN = os.getenv("CONDUCTOR_TOKEN", "")


def auth(authorization: str = Header(default="")):
    if TOKEN and authorization != f"Bearer {TOKEN}":
        raise HTTPException(401, "bad token")


class TaskIn(BaseModel):
    prompt: str
    kind: str = "auto"  # auto | quick | private | trio | batch | cross | browser


class AskIn(BaseModel):
    member: str
    prompt: str


@app.get("/health")
async def health():
    return {"ok": True, "members": MEMBERS}


@app.post("/tasks", dependencies=[Depends(auth)])
async def create_task(t: TaskIn):
    tid = store.create(t.kind, t.prompt)
    asyncio.create_task(pipelines.run(tid, t.kind, t.prompt))
    return {"id": tid}


@app.get("/tasks", dependencies=[Depends(auth)])
async def list_tasks():
    return store.recent()


@app.get("/tasks/{tid}", dependencies=[Depends(auth)])
async def get_task(tid: str):
    t = store.get(tid)
    if not t:
        raise HTTPException(404)
    return t


@app.post("/ask", dependencies=[Depends(auth)])
async def ask_one(a: AskIn):
    if a.member not in MEMBERS:
        raise HTTPException(400, f"member must be one of {MEMBERS}")
    return {"member": a.member, "answer": await ask(a.member, a.prompt)}
