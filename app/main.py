import logging
import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from . import agent, db, gemini, policy, workflow
from .tools import Strict
from .metrics import measured


class Message(Strict):
    text: str = Field(min_length=1, max_length=600)
    chaos: bool = False
    use_gemini: bool = False


class Confirm(Strict):
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]{24,80}$")


@asynccontextmanager
async def lifespan(app):
    db.initialize()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
DESK_ORIGIN = "https://opsledger-desk.onrender.com"
app.add_middleware(
    CORSMiddleware,
    allow_origins=[DESK_ORIGIN],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Session"],
)
app.mount("/static", StaticFiles(directory=policy.ROOT / "static"), name="static")


@app.middleware("http")
async def headers(request, call_next):
    if request.method == "POST":
        if (
            request.headers.get("sec-fetch-site") == "cross-site"
            and request.headers.get("origin") != DESK_ORIGIN
        ):
            return JSONResponse({"detail": "Untrusted request origin."}, 403)
        if int(request.headers.get("content-length", "0")) > 4096:
            return JSONResponse({"detail": "Request too large."}, 413)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(workflow.StaleApproval)
async def expired(request, exc):
    return JSONResponse(
        {"detail": "Approval expired. Please request a new quote."}, 409
    )


@app.exception_handler(workflow.SessionExpired)
async def unavailable(request, exc):
    return JSONResponse(
        {"detail": "Demo expired. Refresh to start a fresh ledger."}, 401
    )


@app.exception_handler(sqlite3.Error)
@app.exception_handler(RuntimeError)
async def failed(request, exc):
    logging.exception("Request failed")
    return JSONResponse(
        {"detail": "The transaction rolled back. Check the ledger before retrying."},
        503,
    )


@app.get("/")
def index():
    return FileResponse(policy.ROOT / "static" / "index.html")


@app.get("/health")
def health():
    with db.connect() as con:
        con.execute("SELECT 1 FROM desks LIMIT 1")
    return {"ready": True}


@app.post("/api/session")
def start():
    return {"sid": db.create_desk()}


@app.get("/api/ledger")
def ledger(x_session: str = Header()):
    with db.connect() as con:
        workflow.session(con, x_session)
        return {
            "orders": db.ledger(con, x_session),
            "handoffs": [
                dict(row)
                for row in con.execute(
                    "SELECT ref,reason,order_id FROM handoffs WHERE sid=?", (x_session,)
                )
            ],
            "date": db.TODAY,
            "gemini": gemini.enabled(),
            "policies": list(policy.SECTIONS.values()),
        }


@app.post("/api/chat")
def chat(message: Message, x_session: str = Header()):
    if not message.text.strip():
        raise HTTPException(422, "Enter a question.")
    return measured(
        agent.turn,
        x_session,
        message.text.strip(),
        message.chaos,
        use_gemini=message.use_gemini,
    )


@app.post("/api/confirm")
def confirm(approval: Confirm, x_session: str = Header()):
    return measured(workflow.approve, x_session, approval.key)


@app.post("/api/clear")
def clear(x_session: str = Header()):
    with db.connect(True) as con:
        workflow.session(con, x_session)
        con.execute(
            "UPDATE desks SET intent=NULL,current_id=NULL,topic=NULL,pending=NULL WHERE sid=?",
            (x_session,),
        )
    return {"cleared": True}
