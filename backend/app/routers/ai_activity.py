"""History > AI: what the AI assistant was asked, what it replied and what the app did with the answer (v0.3.0)."""
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text

from app.deps import DB, User, not_found

router = APIRouter(prefix="/api", tags=["ai-log"])
Kind = Literal["categorise", "receipt", "insights", "copilot", "prices"]


class AiLogRow(BaseModel):
    id: UUID
    kind: str
    summary: str
    model: str | None
    ok: bool
    ms: int | None
    created_at: datetime
    household_id: UUID | None


class AiLogDetail(AiLogRow):
    instructions: str | None
    asked: str | None
    replied: str | None
    result: Any = None


@router.get("/me/ai-log", response_model=list[AiLogRow])
def ai_log(user: User, db: DB, kind: Kind | None = None, before: datetime | None = None,
           limit: int = Query(50, ge=1, le=200)):
    rows = db.execute(text("""
        SELECT id, kind, summary, model, ok, ms, created_at, household_id FROM ai_log
         WHERE (CAST(:k AS text) IS NULL OR kind = :k) AND (CAST(:b AS timestamptz) IS NULL OR created_at < :b)
         ORDER BY created_at DESC LIMIT :l"""), {"k": kind, "b": before, "l": limit}).mappings().all()
    return [AiLogRow(**r) for r in rows]


@router.get("/me/ai-log/{lid}", response_model=AiLogDetail)
def ai_log_entry(lid: UUID, user: User, db: DB):
    r = db.execute(text("SELECT * FROM ai_log WHERE id = :i"), {"i": lid}).mappings().first()
    if not r:
        raise not_found()
    return AiLogDetail(**{k: v for k, v in r.items() if k in AiLogDetail.model_fields})


@router.delete("/me/ai-log", status_code=204)
def clear_ai_log(user: User, db: DB):
    db.execute(text("DELETE FROM ai_log WHERE user_id = app_uid()"))
