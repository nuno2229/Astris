"""Logos (v0.2.0): built-in badges for well-known shops, real logos when a household owner allows it (Uses
internet), and your own pictures for payees. Account logos live in accounts.py."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import text

from app import audit
from app.brands import BRANDS
from app.deps import DB, User, not_found
from app.routers.settings import _require_owner

router = APIRouter(prefix="/api", tags=["logos"])
RETRY_MISSING_DAYS = 7
_HEADERS = {"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"}


class LogosState(BaseModel):
    enabled: bool                       # any of your households fetches real logos
    brands: dict[str, dict]             # slug -> {name, color}: the offline badges


def _enabled(db: DB) -> bool:
    return bool(db.execute(text("""SELECT 1 FROM household_settings
                                    WHERE household_id IN (SELECT app_my_household_ids()) AND merchant_logos LIMIT 1""")).first())


@router.get("/merchant-logos", response_model=LogosState)
def logos_state(user: User, db: DB):
    return LogosState(enabled=_enabled(db), brands={k: {"name": v[0], "color": v[2]} for k, v in BRANDS.items()})


@router.get("/merchant-logos/{brand}")
async def merchant_logo(brand: str, user: User, db: DB):
    """A well-known shop's logo. Fetched once from the shop's own website (then kept on your server), and only if
    one of your households turned on merchant logos."""
    if brand not in BRANDS:
        raise not_found("Unknown shop")
    row = db.execute(text("""SELECT image, content_type, fetched_at > now() - make_interval(days => :d) AS fresh
                               FROM merchant_logos WHERE brand = :b"""), {"b": brand, "d": RETRY_MISSING_DAYS}).first()
    if row and row.image:
        return Response(bytes(row.image), media_type=row.content_type or "image/png", headers=_HEADERS)
    if (row and row.fresh) or not _enabled(db):
        raise not_found("No logo")
    from app.logos import fetch_brand_logo
    png = await run_in_threadpool(fetch_brand_logo, BRANDS[brand][1])
    db.execute(text("""INSERT INTO merchant_logos (brand, image, content_type) VALUES (:b, :i, :ct)
                       ON CONFLICT (brand) DO UPDATE SET image = EXCLUDED.image, content_type = EXCLUDED.content_type,
                           fetched_at = now()"""), {"b": brand, "i": png, "ct": "image/png" if png else None})
    if not png:
        raise not_found("No logo")
    return Response(png, media_type="image/png", headers=_HEADERS)


class MerchantLogosIn(BaseModel):
    enabled: bool


@router.put("/households/{hid}/settings/merchant-logos", response_model=MerchantLogosIn)
def set_merchant_logos(hid: UUID, body: MerchantLogosIn, user: User, db: DB):
    """Owner only, off by default: Astris asks well-known shops' websites for their logo (Uses internet)."""
    _require_owner(db, hid)
    db.execute(text("""INSERT INTO household_settings (household_id, merchant_logos, updated_by) VALUES (:h, :e, :u)
                       ON CONFLICT (household_id) DO UPDATE SET merchant_logos = EXCLUDED.merchant_logos,
                           updated_by = EXCLUDED.updated_by, updated_at = now()"""),
               {"h": hid, "e": body.enabled, "u": user.id})
    audit.log(db, user.id, "settings.merchant_logos", "household",
              f"Merchant logos from the internet {'on' if body.enabled else 'off'}", household_id=hid,
              after={"enabled": body.enabled})
    return body


@router.get("/households/{hid}/settings/merchant-logos", response_model=MerchantLogosIn)
def get_merchant_logos(hid: UUID, user: User, db: DB):
    from app.routers.households import my_role
    my_role(db, hid)
    v = db.execute(text("SELECT merchant_logos FROM household_settings WHERE household_id = :h"), {"h": hid}).scalar()
    return MerchantLogosIn(enabled=bool(v))


# ---------- your own picture for a payee ----------

@router.put("/payees/{key}/logo", status_code=204)
async def set_payee_logo(key: str, user: User, db: DB, file: Annotated[UploadFile, File()]):
    from app.logos import MAX_UPLOAD, from_upload
    key = key.strip().lower()[:100]
    if not key or not db.execute(text("""SELECT 1 FROM transactions t JOIN accounts a ON a.id = t.account_id
                                          WHERE a.owner_user_id = :u AND t.merchant_key = :k LIMIT 1"""),
                                 {"u": user.id, "k": key}).first():
        raise not_found("Payee not found")
    png = await run_in_threadpool(from_upload, await file.read(MAX_UPLOAD + 1))
    db.execute(text("""INSERT INTO payees (user_id, merchant_key, logo, logo_type) VALUES (:u, :k, :l, 'image/png')
                       ON CONFLICT (user_id, merchant_key) DO UPDATE SET logo = EXCLUDED.logo, logo_type = EXCLUDED.logo_type,
                           updated_at = now()"""), {"u": user.id, "k": key, "l": png})


@router.delete("/payees/{key}/logo", status_code=204)
def remove_payee_logo(key: str, user: User, db: DB):
    db.execute(text("UPDATE payees SET logo = NULL, logo_type = NULL WHERE user_id = :u AND merchant_key = :k"),
               {"u": user.id, "k": key})


@router.get("/payees/{key}/logo")
def payee_logo(key: str, user: User, db: DB):
    r = db.execute(text("SELECT logo, logo_type FROM payees WHERE user_id = :u AND merchant_key = :k AND logo IS NOT NULL"),
                   {"u": user.id, "k": key}).first()
    if r is None:
        raise not_found("No logo")
    return Response(bytes(r.logo), media_type=r.logo_type or "image/png",
                    headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})
