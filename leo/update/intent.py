"""Deterministic routing for natural-language update requests.

"update yourself" must reach the same guarded pipeline as ``/update apply``
(one approval card, stage progress, receipt) instead of the model improvising
with shell tools. Detection is deliberately narrow: the request must name LEO
itself (yourself / LEO / the app) or ask for the latest version, so ordinary
work like "update the document" never triggers an install.
"""

from __future__ import annotations

import re

_APPLY = (
    re.compile(r"\b(?:update|upgrade)\s+(?:yourself|leo|the\s+app)\b", re.I),
    re.compile(r"\b(?:install|get)\s+the\s+latest\s+(?:leo\s+)?(?:update|version|release)\b", re.I),
    re.compile(r"\bupdate\s+to\s+the\s+latest\s+(?:version|release)\b", re.I),
)
_CHECK = (
    re.compile(r"\bcheck\s+for\s+(?:leo\s+)?updates?\b", re.I),
    re.compile(r"\bany\s+(?:leo\s+)?updates?\s+(?:available|yet)\b", re.I),
    re.compile(r"\bis\s+there\s+a\s+(?:new|newer)\s+(?:leo\s+)?(?:version|update|release)\b", re.I),
)
# A negated request is an instruction not to update, never an install order.
_NEGATION = re.compile(
    r"\b(?:don'?t|do\s+not|never)(?:\s+ever)?\s+(?:\w+ly\s+)?"
    r"(?:update|upgrade|install|check|get)\b",
    re.I,
)
# Questions about updating are conversation, not an install order.
_QUESTION = re.compile(r"^\s*(?:how|why|what|when|can|could|should|do|does|is)\b.*\?\s*$", re.I | re.S)


def update_intent(text: str) -> str | None:
    """Return ``apply``/``check`` for a clear update request, else None."""
    cleaned = " ".join(str(text or "").replace("\u2019", "'").split())
    if not cleaned or cleaned.startswith("/"):
        return None
    if _NEGATION.search(cleaned):
        return None
    if _QUESTION.match(cleaned) and not any(p.search(cleaned) for p in _CHECK):
        return None
    if any(pattern.search(cleaned) for pattern in _CHECK):
        return "check"
    if any(pattern.search(cleaned) for pattern in _APPLY):
        return "apply"
    return None


def routed_command(text: str) -> str | None:
    """The slash command a natural-language update request routes to."""
    intent = update_intent(text)
    return f"/update {intent}" if intent else None
