"""Case- and whitespace-insensitive lookup key helper."""

from __future__ import annotations


def normalize_key(value: str) -> str:
    """Case- and space-insensitive lookup key, preserving nothing for display."""
    return " ".join(value.casefold().split())
