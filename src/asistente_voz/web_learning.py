"""Consulta y actualización de referencias públicas de Wikipedia en español."""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta


def search_references(topic: str) -> list[dict[str, str]]:
    """Obtiene extractos públicos con sus enlaces, sin ejecutar contenido web."""
    params = urllib.parse.urlencode({
        "action": "query", "generator": "search", "gsrsearch": topic[:200],
        "gsrlimit": 3, "prop": "extracts|info", "exintro": 1,
        "explaintext": 1, "exchars": 1200, "inprop": "url", "format": "json",
    })
    request = urllib.request.Request(
        "https://es.wikipedia.org/w/api.php?" + params,
        headers={"User-Agent": "JarvisDesktop/1.0 (personal voice assistant)"},
    )
    with urllib.request.urlopen(request, timeout=12) as response:
        payload = json.loads(response.read(1_000_000).decode("utf-8"))
    pages = payload.get("query", {}).get("pages", {})
    if not isinstance(pages, dict):
        return []
    results = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 999)):
        title, extract, url = page.get("title"), page.get("extract"), page.get("fullurl")
        if isinstance(title, str) and isinstance(extract, str) and extract.strip() and isinstance(url, str) and url.startswith("https://es.wikipedia.org/"):
            results.append({"title": title[:200], "text": extract.strip()[:1200], "url": url})
    return results[:3]


def is_stale(updated_at: str) -> bool:
    try:
        return datetime.now() - datetime.fromisoformat(updated_at) > timedelta(days=7)
    except (TypeError, ValueError):
        return True
