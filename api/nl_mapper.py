from __future__ import annotations
import re

def terms(query: str) -> list[str]:
    ignored = {
        "where",
        "is",
        "are",
        "the",
        "a",
        "an",
        "of",
        "for",
        "in",
        "what",
        "who",
        "calls",
        "call",
        "called",
        "caller",
        "created",
        "create",
        "function",
    }
    return [word for word in re.findall(r"[A-Za-z_$][\w$.-]*", query.lower()) if word not in ignored]
