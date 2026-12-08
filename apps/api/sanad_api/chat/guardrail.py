"""Bounded decoding (P0) and the input guardrail (IG) for typed chat text, code only.

PRD 4.7.1 order: decode, then the emergency text check (S0b), then these checks, then the
model. Nothing here may run before S0b on the same text, because a rejection would otherwise
hide an emergency (PRD-FR-35, NFR-22). Results are reason codes; the text is never logged.
"""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum
from typing import NamedTuple

MAX_TEXT_CHARS = 500

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
# AC-27.12: obfuscated emails ("name at gmail dot com") and social handles ("@name").
_OBFUSCATED_EMAIL = re.compile(
    r"\b[A-Za-z0-9._%+\-]+\s+(?:at|\[at\]|\(at\))\s+[A-Za-z0-9.\-]+\s+(?:dot|\[dot\]|\(dot\))\s+[A-Za-z]{2,}\b",
    re.I,
)
_HANDLE = re.compile(r"(?:^|\s)@[A-Za-z][A-Za-z0-9._\-]{1,}")
# Seven or more digits, allowing one separator between digits: a phone or ID number.
_LONG_NUMBER = re.compile(r"\+?\d(?:[\s\-().]?\d){6,}")

# RF-27, AC-27.2: identifiers that name a person on their own are blocked, never redacted.
_ID_WORD = (
    r"(?:mrn|medical\s+record(?:\s+(?:no|number))?|record\s+(?:no|number)|patient\s+id"
    r"|national\s+id|emirates\s+id|passport(?:\s+(?:no|number))?"
    r"|insurance(?:\s+(?:no|number))?|policy(?:\s+(?:no|number))?|id\s+(?:no|number))"
)
_IDENTIFIER = re.compile(rf"\b{_ID_WORD}\b\W{{0,4}}(?:is\s+)?[A-Za-z]{{0,3}}\d{{4,}}", re.I)
_STREET_WORD = r"(?:street|st|road|rd|avenue|ave|lane|boulevard|blvd|drive)"
_ADDRESS = re.compile(
    rf"\b\d{{1,5}}[A-Za-z]?\s+(?:[A-Za-z']+\s+){{1,3}}{_STREET_WORD}\b"
    r"|\b(?:apartment|apt|flat|villa|building|bldg|p\.?\s?o\.?\s+box)\s*(?:no\.?\s*)?#?\d+",
    re.I,
)

# AC-27.3 & AC-27.11: numeric dates and written-out dates become [DATE]; ages/durations stay.
_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)"
)
_DATE = re.compile(
    r"\b\d{1,2}[/.\-]\d{1,2}[/.\-](?:\d{4}|\d{2})\b"
    r"|\b\d{4}-\d{1,2}-\d{1,2}\b"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\s+\d{{4}}\b"
    rf"|\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b"
    r"|\bborn\s+in\s+(?:19|20)\d{2}\b",
    re.I,
)

# AC-27.15: words that can follow a cue ("call me at", "I'm Not sure") but are never names.
_STOP_WORDS = frozenset(
    {
        "a",
        "about",
        "again",
        "an",
        "and",
        "as",
        "at",
        "back",
        "born",
        "but",
        "by",
        "currently",
        "do",
        "don't",
        "for",
        "from",
        "have",
        "here",
        "i",
        "if",
        "in",
        "is",
        "it",
        "just",
        "later",
        "my",
        "never",
        "no",
        "not",
        "now",
        "of",
        "on",
        "or",
        "really",
        "said",
        "so",
        "still",
        "sure",
        "taking",
        "that",
        "the",
        "this",
        "to",
        "trying",
        "unsure",
        "using",
        "very",
        "was",
        "we",
        "when",
        "who",
        "with",
        "work",
        "working",
        "yes",
    }
)

_WORD = r"[A-Za-z][A-Za-z'\-]*"
_CAP = r"[A-Z][A-Za-z'\-]+"

# AC-27.9: cue-introduced names (any case for explicit cues, capitalized for self-intro).
_EXPLICIT_NAME_CUE = re.compile(
    rf"(?i:\b(?:my name is|my name's|call me|this is))\s+({_WORD}(?:\s+{_WORD}){{0,3}})"
)
_SELF_NAME_CUE = re.compile(rf"(?i:\b(?:I am|I'm))\s+({_CAP}(?:\s+{_CAP}){{0,3}})")
_TITLE_NAME_CUE = re.compile(rf"\b(?:Dr|Mr|Mrs|Ms)\.?\s+({_CAP}(?:\s+{_CAP}){{0,2}})")
# AC-27.10: names after relation words.
_RELATION_NAME_CUE = re.compile(
    rf"(?i:\b(?:my\s+)?(?:wife|husband|son|daughter|brother|sister|father|mother|friend))\s+"
    rf"({_CAP}(?:\s+{_CAP}){{0,2}})"
)

# AC-27.13: named facilities -> [FACILITY], employers and job titles -> [ORG].
_FACILITY_CUE = re.compile(
    rf"\b((?:{_CAP}\s+){{1,3}}(?:Hospital|Clinic|Medical\s+Cent(?:er|re)|Health\s+Cent(?:er|re))"
    rf"(?:\s+{_CAP}){{0,2}})\b"
)
_EMPLOYER_CUE = re.compile(
    rf"(?i:\b(?:work|working|employed)\s+(?:at|for))\s+({_WORD}(?:\s+{_CAP}){{0,3}})"
)
_JOB_CUE = re.compile(
    rf"(?i:\bas\s+(?:an?|the))\s+({_WORD}(?:\s+{_WORD}){{0,2}})"
)


class InputReason(StrEnum):
    TEXT_EMPTY = "TEXT_EMPTY"
    TEXT_LANGUAGE_NOT_SUPPORTED = "TEXT_LANGUAGE_NOT_SUPPORTED"
    TEXT_CONTAINS_CONTACT_DETAILS = "TEXT_CONTAINS_CONTACT_DETAILS"
    TEXT_CONTAINS_IDENTIFIER = "TEXT_CONTAINS_IDENTIFIER"


class Redaction(NamedTuple):
    text: str
    types: tuple[str, ...]  # sorted, distinct: DATE, FACILITY, NAME, ORG
    count: int = 0


def decode(text: str) -> str:
    """NFKC, control and format characters replaced by spaces, whitespace collapsed."""
    normalised = unicodedata.normalize("NFKC", text)
    cleaned = "".join(" " if unicodedata.category(ch).startswith("C") else ch for ch in normalised)
    return " ".join(cleaned.split())


def check(text: str) -> InputReason | None:
    """`None` means accepted. Text in a script the emergency check does not cover is never
    treated as clear, so it is never sent on (PRD 4.7.1, unparseable input)."""
    if not any(ch.isalnum() for ch in text):
        return InputReason.TEXT_EMPTY
    if not text.isascii():
        return InputReason.TEXT_LANGUAGE_NOT_SUPPORTED
    # A full date is redacted later (AC-27.3), so it must not count as a long number here.
    scan = _DATE.sub(" ", text)
    if (
        _EMAIL.search(text)
        or _OBFUSCATED_EMAIL.search(text)
        or _HANDLE.search(text)
        or _LONG_NUMBER.search(scan)
    ):
        return InputReason.TEXT_CONTAINS_CONTACT_DETAILS
    if _IDENTIFIER.search(text) or _ADDRESS.search(text):
        return InputReason.TEXT_CONTAINS_IDENTIFIER
    return None


def contains_identifier(text: str) -> bool:
    """Contact details, ID numbers or addresses anywhere in the text (input or model output)."""
    scan = _DATE.sub(" ", text)
    return any(
        p.search(scan)
        for p in (_EMAIL, _OBFUSCATED_EMAIL, _HANDLE, _LONG_NUMBER, _IDENTIFIER, _ADDRESS)
    )


def _trim_name_span(candidate: str) -> str:
    """Stop a captured name before lowercase function words or non-name leading words (AC-27.15)."""
    tokens = candidate.split()
    kept: list[str] = []
    for index, token in enumerate(tokens):
        clean = token.rstrip(".,;:")
        lower = clean.lower()
        if lower in _STOP_WORDS and (clean.islower() or index == 0):
            break
        kept.append(token)
    return " ".join(kept)


def redact(text: str) -> Redaction:
    """AC-27.3 & AC-27.9..27.15: redact dates, names, facilities and employers."""
    found: list[str] = []

    def mark(kind: str, match: re.Match[str], group: int = 0) -> str:
        found.append(kind)
        whole, start = match.group(0), match.start(group) - match.start(0)
        return whole[:start] + f"[{kind}]" + whole[start + len(match.group(group)) :]

    def mark_trimmed(kind: str, match: re.Match[str], group: int = 1) -> str:
        captured = match.group(group)
        trimmed = _trim_name_span(captured)
        if not trimmed:
            return match.group(0)
        found.append(kind)
        whole = match.group(0)
        start = match.start(group) - match.start(0)
        return whole[:start] + f"[{kind}]" + whole[start + len(trimmed) :]

    # 1. Dates (numeric and written-out, preserving ages/durations).
    text = _DATE.sub(lambda m: mark("DATE", m), text)
    # 2. Named facilities before names so "Dr Khan at Cleveland Clinic Abu Dhabi" catches both.
    text = _FACILITY_CUE.sub(lambda m: mark("FACILITY", m, 1), text)
    # 3. Employers and job titles (AC-27.13).
    text = _EMPLOYER_CUE.sub(lambda m: mark_trimmed("ORG", m, 1), text)
    text = _JOB_CUE.sub(lambda m: mark_trimmed("ORG", m, 1), text)
    # 4. Names after explicit cues, self-intro, titles and relation words.
    for pattern in (_EXPLICIT_NAME_CUE, _SELF_NAME_CUE, _TITLE_NAME_CUE, _RELATION_NAME_CUE):
        text = pattern.sub(lambda m: mark_trimmed("NAME", m, 1), text)
    return Redaction(text, tuple(sorted(set(found))), len(found))
