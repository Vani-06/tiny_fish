"""Generic 'event cards from a markdown listing' parser: link + the text around it until the next card link."""
from __future__ import annotations

import re
from typing import Callable

RE_LINK = re.compile(r"\[([^\]]{0,300})\]\((https?://[^)\s]+)\)")


def cards_from_markdown(md: str, url_ok: Callable[[str], bool], max_ctx: int = 600) -> list[dict]:
    links = [(m.start(), m.end(), m.group(1), m.group(2)) for m in RE_LINK.finditer(md) if url_ok(m.group(2))]
    cards: dict[str, dict] = {}
    for i, (s, e, text, url) in enumerate(links):
        nxt = links[i + 1][0] if i + 1 < len(links) else len(md)
        # include a little context before the link too (cards often put the title after an image link)
        ctx = md[max(0, s - 150):min(nxt, e + max_ctx)]
        clean_text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text).strip(" #*_\n")
        key = url.split("?")[0].rstrip("/")
        c = cards.setdefault(key, {"url": url.split("?")[0], "title": "", "ctx": ""})
        if clean_text and len(clean_text) > len(c["title"]) and not clean_text.lower().startswith(("http", "register", "apply", "view")):
            c["title"] = clean_text
        c["ctx"] += "\n" + ctx
    return list(cards.values())
