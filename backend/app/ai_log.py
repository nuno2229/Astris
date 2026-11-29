"""AI activity log (v0.3.0): every request the app sends to the household's AI assistant, and what came back, so
people can see what the AI was asked and what it did (History > AI). Rows belong to the user the work was done
for (RLS), are truncated so a big statement can't bloat the database, and are kept for 90 days."""
import contextvars
import json
import time
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

MAX_TEXT = 16_000
_capture: contextvars.ContextVar[list | None] = contextvars.ContextVar("ai_capture", default=None)


def chat(url: str, body: dict, timeout: float, max_bytes: int) -> tuple[int, bytes]:
    """POST an OpenAI-style chat request through the pinned client and note it for the log (if one is capturing)."""
    from app.netcheck import pinned_request
    started = time.monotonic()
    code, raw = 0, b""
    try:
        code, raw = pinned_request(url, "POST", json.dumps(body).encode(), timeout=timeout, max_bytes=max_bytes,
                                   headers={"Content-Type": "application/json"})
        return code, raw
    except Exception as e:
        raw = f"(no reply: {type(e).__name__})".encode()
        raise
    finally:
        cap = _capture.get()
        if cap is not None:
            cap.append({"model": body.get("model"), "messages": body.get("messages", []), "status": code,
                        "reply": _reply_text(raw), "ms": int((time.monotonic() - started) * 1000)})


def _reply_text(raw: bytes) -> str:
    try:
        return json.loads(raw)["choices"][0]["message"]["content"]
    except Exception:
        return raw[:2000].decode("utf-8", "replace")


@contextmanager
def capturing():
    cap: list = []
    tok = _capture.set(cap)
    try:
        yield cap
    finally:
        _capture.reset(tok)


def _cut(s: str) -> str:
    return s if len(s) <= MAX_TEXT else s[:MAX_TEXT] + f"\n… ({len(s) - MAX_TEXT} more characters not kept)"


def save(db: Session, kind: str, summary: str, calls: list, household_id: UUID | None = None,
         result: dict | None = None, user_id: UUID | None = None) -> None:
    """Write one log row per AI call. `result` is what the app did with the answer (e.g. categories applied)."""
    for c in calls:
        msgs = c.get("messages") or []
        asked = next((m.get("content", "") for m in msgs if m.get("role") == "user"), "")
        system = next((m.get("content", "") for m in msgs if m.get("role") == "system"), "")
        db.execute(text("""
            INSERT INTO ai_log (user_id, household_id, kind, summary, model, instructions, asked, replied, result, ok, ms)
            VALUES (COALESCE(:u, app_uid()), :h, :k, :s, :m, :sys, :a, :r, CAST(:res AS jsonb), :ok, :ms)"""),
            {"u": user_id, "h": household_id, "k": kind, "s": summary[:200], "m": (c.get("model") or "")[:80],
             "sys": _cut(system), "a": _cut(asked), "r": _cut(c.get("reply") or ""),
             "res": json.dumps(result, default=str) if result is not None else None,
             "ok": c.get("status") == 200, "ms": c.get("ms")})
