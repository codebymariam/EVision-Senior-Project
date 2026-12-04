"""Counted nouns in user-facing text: "1 arrival", "4 arrivals" — the screens used to say "4 arrival(s)"."""
from __future__ import annotations


def n_of(n, noun: str, plural: str | None = None) -> str:
    """``n_of(4, "arrival")`` → "4 arrivals"; ``n_of(1, "arrival")`` → "1 arrival"."""
    return f"{n} {noun if n == 1 else (plural or noun + 's')}"


def by_n(n, singular: str, plural: str) -> str:
    """The word that agrees with a count: ``by_n(1, "is", "are")`` → "is"."""
    return singular if n == 1 else plural
