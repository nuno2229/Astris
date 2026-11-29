"""Cookidoo (Thermomix) week plan via the unofficial `cookidoo-api` library (E20-01). Opt-in per household; the owner
signs in with their Cookidoo email and password (kept encrypted with ASTRIS_KEY, never sent back to the app) and has to
acknowledge that this is an unofficial API that may stop working or be against Cookidoo's terms. Read-only: we read the
week plan and each planned recipe's ingredients; nothing is written to Cookidoo."""
import asyncio
from datetime import date, timedelta

ERR = "Couldn't read your Cookidoo week. Check the email, password and country in Settings."


def available() -> bool:
    try:
        import cookidoo_api  # noqa: F401
        return True
    except ImportError:
        return False


async def _week(email: str, password: str, country: str, language: str, days: int) -> list[dict]:
    import aiohttp
    from cookidoo_api import Cookidoo, CookidooConfig, get_localization_options
    opts = await get_localization_options(country=country, language=language) or await get_localization_options(country=country)
    if not opts:
        raise RuntimeError("Cookidoo isn't available for that country")
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True), timeout=aiohttp.ClientTimeout(total=30)) as s:
        api = Cookidoo(s, CookidooConfig(localization=opts[0], email=email, password=password))
        await api.login()
        start, end = date.today(), date.today() + timedelta(days=days)
        weeks, d = [], start
        while d <= end:
            weeks.append(d)
            d += timedelta(days=7)
        out, seen = [], {}
        for w in weeks[:3]:
            monday = w - timedelta(days=w.weekday())
            for k, day in enumerate(await api.get_recipes_in_calendar_week(w)):
                try:
                    on = date.fromisoformat(str(day.id)[:10])          # the API names days by their date
                except ValueError:
                    on = monday + timedelta(days=k)
                if not (start <= on <= end):
                    continue
                for r in day.recipes[:10]:
                    if r.id not in seen:
                        try:
                            det = await api.get_recipe_details(r.id)
                            seen[r.id] = [{"name": (i.name or "")[:80], "display": (i.description or i.name or "")[:160]}
                                          for i in det.ingredients[:60] if (i.name or "").strip()]
                        except Exception:
                            seen[r.id] = []
                    if not any(m["date"] == on and m["title"] == (r.name or "Recipe")[:120] for m in out):
                        out.append({"date": on, "kind": "dinner", "title": (r.name or "Recipe")[:120], "ingredients": seen[r.id]})
        return sorted(out, key=lambda m: m["date"])


def fetch_week(email: str, password: str, country: str, language: str, days: int = 7) -> list[dict]:
    """Blocking wrapper (call from a thread). Any failure becomes one plain message: no detail leaks about the account."""
    if not available():
        raise RuntimeError("Cookidoo support isn't installed on this server (the Docker image includes it).")
    try:
        return asyncio.run(asyncio.wait_for(_week(email, password, country, language, days), timeout=60))
    except RuntimeError as e:
        if "country" in str(e):
            raise
        raise RuntimeError(ERR)
    except Exception:
        raise RuntimeError(ERR)
