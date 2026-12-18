"""Sentence boundary detection for streaming replies (PySide6-free).

``SentenceBuffer`` turns provider text deltas into complete sentences without
cutting mid-sentence. Rules cover Japanese / English / Nepali punctuation and
stay conservative for ambiguous cases (decimals, abbreviations, initials).

The buffer is only ever fed on one thread (the Assistant worker); callers
must not share an instance across threads.
"""

from __future__ import annotations

from typing import Iterable

__all__ = ["SentenceBuffer", "split_sentences"]

# Terminators safe to split on immediately, even at the end of a delta.
_IMMEDIATE_TERMINATORS = "。！？!?…।॥"
# ASCII full stop needs look-ahead (decimals, abbreviations, initials).
_DOT = "."
# Closing quotes/brackets that stay attached to the sentence before them.
_CLOSERS = "」』】）》〕］）\"'”’"
# Preferred fallback break points for over-long unpunctuated runs.
_SOFT_BREAKS = " \t\r\n,、，;；:："

_ABBREVIATIONS = frozenset(
    {
        "mr",
        "mrs",
        "ms",
        "dr",
        "prof",
        "sr",
        "jr",
        "st",
        "vs",
        "etc",
        "eg",
        "ie",
        "e.g",
        "i.e",
        "u.s",
        "u.k",
        "a.m",
        "p.m",
        "no",
        "fig",
        "inc",
        "ltd",
        "co",
        "jan",
        "feb",
        "mar",
        "apr",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "nov",
        "dec",
    }
)


def _is_abbreviation(text: str, start: int, dot_index: int) -> bool:
    """True when the ``.`` at ``dot_index`` ends an abbreviation or initial."""
    i = dot_index
    while i > start and (text[i - 1].isalnum() or text[i - 1] == _DOT):
        i -= 1
    token = text[i:dot_index].strip().lower()
    if not token:
        return False
    if token in _ABBREVIATIONS:
        return True
    # Single-letter initials such as "J. Smith" (but not the pronoun "I.").
    letters = token.replace(_DOT, "")
    if len(letters) == 1 and letters.isalpha() and letters != "i":
        return True
    return False


def _extract(buffer: str, *, final: bool, max_chars: int) -> tuple[list[str], str]:
    """Split complete sentences out of ``buffer``; return (sentences, rest)."""
    sentences: list[str] = []
    start = 0
    i = 0
    n = len(buffer)
    while i < n:
        ch = buffer[i]
        if ch == "\n":
            segment = buffer[start:i].strip()
            if segment:
                sentences.append(segment)
            start = i + 1
            i += 1
            continue

        boundary = False
        next_i = i
        end = i + 1

        if ch in _IMMEDIATE_TERMINATORS:
            while end < n and buffer[end] in _IMMEDIATE_TERMINATORS:
                end += 1
            while end < n and buffer[end] in _CLOSERS:
                end += 1
            boundary = True
            next_i = end
        elif ch == _DOT:
            j = i + 1
            while j < n and buffer[j] in _CLOSERS:
                j += 1
            if j < n:
                if not buffer[j].isspace():
                    i += 1
                    continue
                if _is_abbreviation(buffer, start, i):
                    i += 1
                    continue
                boundary = True
                end = j
                next_i = j
            elif final:
                # At end of stream a trailing "." is a sentence boundary unless
                # it completes a known abbreviation/initial.
                if _is_abbreviation(buffer, start, i):
                    i += 1
                    continue
                boundary = True
                end = j
                next_i = j
            else:
                # Wait for the next delta: it may be "5" (decimal) or " Smith".
                i += 1
                continue

        if boundary:
            segment = buffer[start:end].strip()
            if segment:
                sentences.append(segment)
            start = next_i
            i = next_i
        else:
            i += 1

    remainder = buffer[start:]
    # Fallback for long runs without sentence punctuation: never let a single
    # sentence grow unbounded; split on the last soft break when reasonable.
    while len(remainder.strip()) > max_chars:
        window = remainder[: max_chars + 1]
        cut = -1
        for idx in range(len(window) - 1, 0, -1):
            if window[idx] in _SOFT_BREAKS:
                cut = idx + 1
                break
        if cut <= 0 or cut < max_chars // 4:
            cut = max_chars
        segment = remainder[:cut].strip()
        if segment:
            sentences.append(segment)
        remainder = remainder[cut:].lstrip()
    if final:
        tail = remainder.strip()
        if tail:
            sentences.append(tail)
        return sentences, ""
    return sentences, remainder


def split_sentences(text: str) -> list[str]:
    """Split a finite text into sentences (English/Japanese/Nepali aware)."""
    if not text:
        return []
    sentences, _rest = _extract(text, final=True, max_chars=10**9)
    return sentences


class SentenceBuffer:
    """Incrementally split streamed text deltas into complete sentences."""

    def __init__(self, max_chars: int = 220) -> None:
        self._max_chars = max(24, int(max_chars))
        self._buffer = ""

    @property
    def pending(self) -> str:
        return self._buffer

    def push(self, delta: str) -> list[str]:
        """Append a delta and return any sentences completed by it."""
        if delta:
            self._buffer += delta
        sentences, rest = _extract(self._buffer, final=False, max_chars=self._max_chars)
        self._buffer = rest
        return sentences

    def push_many(self, deltas: Iterable[str]) -> list[str]:
        result: list[str] = []
        for delta in deltas:
            result.extend(self.push(delta))
        return result

    def flush(self) -> str | None:
        """Finish the stream: return the trailing partial sentence, if any."""
        sentences, _rest = _extract(self._buffer, final=True, max_chars=self._max_chars)
        self._buffer = ""
        if not sentences:
            return None
        if len(sentences) == 1:
            return sentences[0]
        # Defensive: final extraction normally yields at most one tail.
        return " ".join(sentences)
