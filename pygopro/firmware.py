"""Official firmware catalogue (public, the same one Quik uses)."""

from __future__ import annotations

import html
import re

import aiohttp

from .exceptions import GoProConnectionError
from .models import FirmwareRelease

CATALOG_URL = "https://api.gopro.com/firmware/v2/catalog"


async def fetch_catalog(session: aiohttp.ClientSession | None = None) -> list[FirmwareRelease]:
    own = session is None
    session = session or aiohttp.ClientSession()
    try:
        async with session.get(CATALOG_URL, timeout=aiohttp.ClientTimeout(total=60)) as resp:
            resp.raise_for_status()
            data = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise GoProConnectionError(f"firmware catalogue: {err!r}") from err
    finally:
        if own:
            await session.close()
    out = []
    for c in data.get("cameras") or []:
        out.append(
            FirmwareRelease(
                model_number=int(c.get("model") or 0),
                model_string=str(c.get("model_string") or ""),
                name=str(c.get("name") or ""),
                version=str(c.get("version") or ""),
                url=str(c.get("url") or ""),
                release_date=str(c.get("release_date") or ""),
                sha1=str(c.get("sha1") or ""),
                release_html=str(c.get("release_html") or ""),
            )
        )
    return out


async def latest_for(model_number: int, session: aiohttp.ClientSession | None = None) -> FirmwareRelease | None:
    for rel in await fetch_catalog(session):
        if rel.model_number == model_number:
            return rel
    return None


def html_to_text(text: str) -> str:
    """Very small HTML -> text for release notes."""
    text = re.sub(r"(?is)<(script|style|head).*?</\1>", "", text)
    text = re.sub(r"(?i)<li[^>]*>", "\n- ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</h\d>|</div>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)
