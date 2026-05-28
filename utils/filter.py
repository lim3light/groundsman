#   1. Normalize text (leetspeak, repeated chars, separators) to catch evasion.
#   2. Check normalized text against a baseline word list (slurs, slur variations).
#   3. Check original text for links via regex.
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List
import unicodedata
from unidecode import unidecode


_LEET_MAP: dict[str, str] = {
    "0": "o",
    "1": "i",
    "3": "e",
    "4": "a",
    "5": "s",
    "7": "t",
    "@": "a",
    "$": "s",
    "!": "i",
    "+": "t",
    "|": "i",
}

_LEET_TABLE = str.maketrans(_LEET_MAP)

# Matches URLs (http/https/bare domain patterns like discord.gg/...)
_LINK_RE = re.compile(
    r"(https?://\S+|hxxps?://\S+|discord\.gg/\S+|www\.\S+\.\S+)",
    re.IGNORECASE,
)

def _normalize_unicode(text: str) -> str:
    # text = unicodedata.normalize("NFKC", text)
    text = unidecode(text)
    return text


_NON_ALPHA_RE = re.compile(r"[^a-z0-9\s]")

_REPEATED_CHARS_RE = re.compile(r"(.)\1{2,}")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.lower()
    text = text.translate(_LEET_TABLE)

    # collapse repeated chars
    text = re.sub(r"(.)\1+", r"\1", text)

    # remove separators entirely
    text = re.sub(r"[^a-z0-9]", "", text)

    return text



_BASELINE_TERMS: List[str] = [
    # Racial slurs (stems)
    "nigg",
    "chink",
    "spick",
    "spic",
    "kike",
    "gook",
    "wetback",
    "zipperhead",
    "raghead",
    "towelhead",
    "sandnigger",
    "cracker",   # context-dependent but flagged for mod review
    "beaner",
    "coon",
    "jigaboo",
    "porch monkey",
    "jungle bunny",
    "darkie",
    "sambo",
    "pickaninny",
    # Gender / sexuality slurs
    "faggot",
    "fagg",
    "dyke",
    "tranny",
    "shemale",
    "ladyboy",
    # General hate
    "heil",
    "nazi",
]



@dataclass
class FilterResult:
    flagged: bool
    matched_terms: List[str] = field(default_factory=list)   # what triggered
    flagged_answers: List[str] = field(default_factory=list) # original answer text
    has_links: bool = False



def check_answers(
    answers: List[str],
    extra_terms: List[str] | None = None,
) -> FilterResult:
    """
      """
    terms = _BASELINE_TERMS + (extra_terms or [])

    matched_terms: List[str] = []
    flagged_answers: List[str] = []
    has_links = False

    for answer in answers:  

        normalized_answer = _normalize_unicode(answer)

        answer_flagged = False

        # Link check on original text
        if _LINK_RE.search(normalized_answer):
            has_links = True
            answer_flagged = True
            if "link/URL" not in matched_terms:
                matched_terms.append("link/URL")

        # Slur check on normalized text
        normalized = _normalize(normalized_answer)
        for term in terms:
            if term in normalized:
                answer_flagged = True
                if term not in matched_terms:
                    matched_terms.append(term)

        if answer_flagged:
            flagged_answers.append(answer)

    return FilterResult(
        flagged=bool(matched_terms),
        matched_terms=matched_terms,
        flagged_answers=flagged_answers,
        has_links=has_links,
    )