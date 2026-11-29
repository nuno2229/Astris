"""Logos and icons (v0.2.0): pictures you upload for an account or payee, and well-known shops' logos fetched
from the shop's own website when a household owner turned on "Merchant logos" (Uses internet).

Every picture is decoded and re-drawn as a small PNG here, so whatever was uploaded or fetched (SVG, scripts in
metadata, a huge image) never reaches the browser as-is."""
import io
import logging
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from fastapi import HTTPException, status

log = logging.getLogger("astris.logos")
MAX_UPLOAD = 2 * 1024 * 1024
SIZE = 128


def normalise(raw: bytes) -> bytes:
    """Any common image -> square-ish PNG at most 128 px. Raises ValueError if it isn't a picture."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 20_000_000
    try:
        im = Image.open(io.BytesIO(raw))
        if getattr(im, "n_frames", 1) > 1:
            im.seek(0)
        if im.format == "ICO":    # pick the largest size in a favicon
            sizes = sorted(im.info.get("sizes") or [], key=lambda s: s[0] * s[1])
            if sizes:
                im.size = sizes[-1]
        im.load()
    except Exception as e:
        raise ValueError("not a picture") from e
    im = im.convert("RGBA")
    im.thumbnail((SIZE, SIZE))
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()


def from_upload(raw: bytes) -> bytes:
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "That picture is too large (2 MB at most)")
    try:
        return normalise(raw)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That file isn't a picture we can read (PNG, JPEG, WebP or GIF)")


class _Icons(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[tuple[int, str]] = []

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        rel, href = a.get("rel", "").lower(), a.get("href", "")
        if not href or "icon" not in rel or href.lower().endswith(".svg") or href.startswith("data:"):
            return
        m = re.search(r"(\d+)x\d+", a.get("sizes", ""))
        score = int(m.group(1)) if m else (180 if "apple-touch" in rel else 32)
        self.found.append((score, href))


def _get(url: str, max_bytes: int) -> tuple[int, bytes]:
    """GET that never follows redirects (the brand list uses each shop's canonical host)."""
    from app.netcheck import pinned_request
    return pinned_request(url, timeout=5, max_bytes=max_bytes, public_only=True,
                          headers={"User-Agent": "Astris (self-hosted; merchant logo)", "Accept": "*/*"})


def fetch_brand_logo(domain: str) -> bytes | None:
    """The shop's own icon: icons named in its home page (largest first), then /apple-touch-icon.png, then
    /favicon.ico. Only https, only that exact host, only public addresses. None if nothing usable."""
    base = f"https://{domain}"
    candidates: list[str] = []
    try:
        code, html = _get(base + "/", 512 * 1024)
        if code == 200:
            p = _Icons()
            p.feed(html.decode("utf-8", "replace"))
            for _score, href in sorted(p.found, reverse=True):
                u = urljoin(base + "/", href)
                if urlsplit(u).scheme == "https" and urlsplit(u).hostname == domain:
                    candidates.append(u)
    except Exception as e:
        log.info("logo page for %s: %s", domain, type(e).__name__)
    candidates += [base + "/apple-touch-icon.png", base + "/favicon.ico"]
    for u in dict.fromkeys(candidates):
        try:
            code, body = _get(u, 512 * 1024)
            if code == 200 and body:
                return normalise(body)
        except Exception as e:
            log.info("logo %s: %s", u, type(e).__name__)
    return None
