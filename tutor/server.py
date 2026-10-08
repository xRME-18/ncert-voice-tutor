"""Local web server: serves the tutor page and sets up voice calls.

Run:  uv run python -m tutor.server   then open http://localhost:8765

The browser talks to the voice model directly over WebRTC. This server only
creates each call (so your Codex login never reaches the page) and runs the
lesson tracker on finished turns.
"""

import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from tutor import codex
from tutor.chapters import CHAPTERS
from tutor.embed import embed_one
from tutor.ledger import Ledger
from tutor.prompts import INSTRUCTIONS_TOKEN_BUDGET, build_instructions, count_tokens

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATIC = ROOT / "static"
SESSION_TTL_SECS = 3 * 3600

lessons: dict[str, dict] = {}
instructions: dict[str, str] = {}
sessions: dict[str, dict] = {}


def load_lessons() -> None:
    for cid, chapter in CHAPTERS.items():
        path = DATA / f"{cid}.json"
        if not path.exists():
            raise SystemExit(f"Missing {path}. Run `uv run python -m tutor.build` first.")
        lesson = json.loads(path.read_text())
        text = build_instructions(lesson, chapter.teaching_style)
        tokens = count_tokens(text)
        if tokens > INSTRUCTIONS_TOKEN_BUDGET:
            raise SystemExit(f"{cid}: instructions are {tokens} tokens, over the {INSTRUCTIONS_TOKEN_BUDGET} budget.")
        lessons[cid], instructions[cid] = lesson, text
        print(f"loaded {cid}: {len(lesson['steps'])} steps, {tokens:,} instruction tokens")


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_lessons()
    _, _, expires = codex.load_login()
    print(f"Codex login OK, valid for {(expires - time.time()) / 86400:.1f} more days")
    app.state.http = httpx.AsyncClient()
    yield
    await app.state.http.aclose()


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class SessionRequest(BaseModel):
    chapter_id: str
    student_name: str = ""
    voice: str = "juniper"
    sdp: str


class TurnRequest(BaseModel):
    session_id: str
    role: str
    text: str


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/chapters")
async def chapters():
    return {
        "chapters": [
            {"id": cid, "title": l["title"], "subject": l["subject"], "book": l["book"], "steps": [s["title"] for s in l["steps"]]}
            for cid, l in lessons.items()
        ],
        "voices": list(codex.VOICES),
    }


@app.post("/api/session")
async def start_session(req: SessionRequest):
    if req.chapter_id not in lessons:
        raise HTTPException(404, f"Unknown chapter {req.chapter_id!r}")
    if req.voice not in codex.VOICES:
        raise HTTPException(400, f"Unknown voice {req.voice!r}")
    try:
        answer_sdp = await codex.create_call(app.state.http, req.sdp, instructions[req.chapter_id], req.voice)
    except codex.CodexAuthError as e:
        raise HTTPException(401, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    now = time.time()
    for sid in [s for s, v in sessions.items() if now - v["started"] > SESSION_TTL_SECS]:
        del sessions[sid]
    sid = uuid.uuid4().hex
    ledger = Ledger(lessons[req.chapter_id], req.student_name.strip()[:40])
    sessions[sid] = {"ledger": ledger, "started": now}
    return {"session_id": sid, "sdp": answer_sdp, "notes": ledger.start_notes(), "ledger": ledger.snapshot()}


@app.post("/api/turn")
async def turn(req: TurnRequest):
    session = sessions.get(req.session_id)
    if not session:
        raise HTTPException(404, "Unknown or expired session")
    ledger: Ledger = session["ledger"]
    text = req.text.strip()
    if req.role not in ("user", "assistant") or len(text) < 3:
        return {"notes": [], "ledger": ledger.snapshot()}
    vector = await embed_one(app.state.http, text)
    notes = ledger.on_turn(req.role, vector)
    return {"notes": notes, "ledger": ledger.snapshot()}


def main() -> None:
    port = int(os.environ.get("PORT", "8765"))
    print(f"Open http://localhost:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
