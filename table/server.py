"""The table's web server: the HTTP API of `table/api.md`, and the page in `table/web/`.

    app = create_app(Trained(), Store())

`play.py` starts it. Sessions live in memory, one lock each, so several people can play at
once. Every finished hand goes to the store.

The number of sessions in memory has a limit, for a table that people reach by a link.
When a new session would pass it, the sessions that nobody used for a long time are
dropped, and if that frees no place the new session is refused.
"""

import os
import secrets
import threading
import time

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from table.session import Refused, Session, public_record, summary

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


class PageFiles(StaticFiles):
    """The files of the page, sent so that a browser asks on every visit whether they changed.

    Without the header a browser may keep using its own copy of a file for a while after
    the file changed, and an old script beside a new page does not work.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


class NewSession(BaseModel):
    name: str


class PersonAction(BaseModel):
    session: str
    action: str
    amount: int | None = None


class NextHand(BaseModel):
    session: str


def create_app(trained, store, explain=True, web=WEB, most_sessions=200, idle_hours=12):
    """The app. `trained.new_bot()` gives each session its own bot, and `store` saves the hands.

    At most `most_sessions` sessions are kept. A session that had no request for
    `idle_hours` gives its place to a new one when there is no other place left.
    """
    app = FastAPI(title="poker-bot table")
    sessions = {}
    used = {}  # session id -> time.monotonic() of its last request
    sessions_lock = threading.Lock()

    def find(session_id):
        with sessions_lock:
            session = sessions.get(session_id)
            if session is not None:
                used[session_id] = time.monotonic()
        if session is None:
            raise HTTPException(404, "there is no such session")
        return session

    def make_room():
        """Refuse a new session when the table is full even without the idle sessions."""
        with sessions_lock:
            if len(sessions) < most_sessions:
                return
            long_ago = time.monotonic() - idle_hours * 3600
            for session_id in [s for s, when in used.items() if when <= long_ago]:
                del sessions[session_id], used[session_id]
            if len(sessions) >= most_sessions:
                raise HTTPException(503, "the table is full: too many sessions are open, try again later")

    @app.exception_handler(Refused)
    def refused(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(RequestValidationError)
    def malformed(request, exc):
        problems = []
        for error in exc.errors():
            where = ".".join(str(part) for part in error["loc"][1:])
            problems.append(f"{where}: {error['msg']}" if where else error["msg"])
        return JSONResponse({"detail": "; ".join(problems)}, status_code=400)

    @app.post("/api/session")
    def new_session(body: NewSession):
        name = body.name.strip()
        if not 1 <= len(name) <= 40:
            raise Refused("a name is 1 to 40 characters")
        make_room()
        session_id = secrets.token_urlsafe(16)
        session = Session(name, session_id, trained.new_bot(), store, explain)
        with session.lock:
            state = session.state()
        with sessions_lock:
            sessions[session_id] = session
            used[session_id] = time.monotonic()
        return {"session": session_id, "state": state}

    @app.post("/api/action")
    def action(body: PersonAction):
        session = find(body.session)
        with session.lock:
            session.person_acts(body.action, body.amount)
            return session.state()

    @app.post("/api/next")
    def next_hand(body: NextHand):
        session = find(body.session)
        with session.lock:
            session.next_hand()
            return session.state()

    @app.get("/api/state")
    def state(session: str):
        found = find(session)
        with found.lock:
            return found.state(with_events=False)

    @app.get("/api/hands")
    def hands(session: str):
        find(session)
        return {"hands": [summary(record) for record in store.hands(session)]}

    @app.get("/api/hands/{hand}")
    def hand(hand: int, session: str):
        find(session)
        record = store.hand(session, hand)
        if record is None:
            raise HTTPException(404, f"hand {hand} of this session is not over or was never dealt")
        return public_record(record, explain)

    # Last, so that it only gets what the API does not.
    app.mount("/", PageFiles(directory=web, html=True, check_dir=False), name="web")
    return app
