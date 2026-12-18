"""Unit tests for the Stage 4 sentence buffer (no network, no audio)."""

from __future__ import annotations

from app.ai.streaming import SentenceBuffer, split_sentences


def test_split_japanese_punctuation_keeps_closing_quotes_attached():
    assert split_sentences("こんにちは。元気ですか？はい！") == [
        "こんにちは。",
        "元気ですか？",
        "はい！",
    ]
    assert split_sentences("「本当？」と言った。次。") == [
        "「本当？」",
        "と言った。",
        "次。",
    ]
    assert split_sentences("「終わり。」次へ") == ["「終わり。」", "次へ"]


def test_split_english_sentences_basic_and_repeated_punctuation():
    assert split_sentences("Hello, world. How are you? I am fine!") == [
        "Hello, world.",
        "How are you?",
        "I am fine!",
    ]
    assert split_sentences("Wait… what?! Really!?!") == ["Wait…", "what?!", "Really!?!"]


def test_split_does_not_split_decimals_or_abbreviations():
    assert split_sentences("Pi is 3.14 today. Version 2.0 is out.") == [
        "Pi is 3.14 today.",
        "Version 2.0 is out.",
    ]
    assert split_sentences("Mr. Smith went home. Dr. Jones stayed.") == [
        "Mr. Smith went home.",
        "Dr. Jones stayed.",
    ]
    assert split_sentences("The U.S. economy grew. Next sentence.") == [
        "The U.S. economy grew.",
        "Next sentence.",
    ]
    assert split_sentences("J. Smith arrived. He sat.") == [
        "J. Smith arrived.",
        "He sat.",
    ]
    assert split_sentences("See e.g. this link. Done.") == [
        "See e.g. this link.",
        "Done.",
    ]


def test_split_nepali_danda_and_newlines():
    assert split_sentences("नमस्ते। कस्तो छ? ठीक छ॥") == [
        "नमस्ते।",
        "कस्तो छ?",
        "ठीक छ॥",
    ]
    assert split_sentences("line one\nline two\n\nline three") == [
        "line one",
        "line two",
        "line three",
    ]


def test_buffer_splits_incrementally_and_waits_on_ambiguous_ascii_dot():
    buf = SentenceBuffer()
    assert buf.push("Hello") == []
    assert buf.push(" there. How") == ["Hello there."]
    assert buf.pending == " How"
    assert buf.push(" are you?") == ["How are you?"]
    assert buf.flush() is None

    # ASCII "." at the very end of a delta waits for look-ahead.
    buf = SentenceBuffer()
    assert buf.push("Done.") == []
    assert buf.push(" Next") == ["Done."]
    assert buf.flush() == "Next"


def test_buffer_splits_japanese_immediately_at_end_of_delta():
    buf = SentenceBuffer()
    assert buf.push("こんにちは。") == ["こんにちは。"]
    assert buf.push("元気") == []
    assert buf.push("ですか？") == ["元気ですか？"]
    assert buf.flush() is None


def test_buffer_flushes_trailing_text_without_punctuation():
    buf = SentenceBuffer()
    assert buf.push("no punctuation here") == []
    assert buf.flush() == "no punctuation here"
    assert buf.flush() is None


def test_buffer_max_chars_splits_long_unpunctuated_text():
    text = " ".join(f"word{i}" for i in range(12))  # long, no sentence punctuation
    buf = SentenceBuffer(max_chars=30)
    pieces = buf.push(text)
    tail = buf.flush()
    if tail:
        pieces.append(tail)
    assert len(pieces) >= 2
    assert all(len(piece) <= 30 for piece in pieces)
    assert " ".join(pieces) == text

    # No spaces at all (e.g. long CJK run): hard split at max_chars.
    buf = SentenceBuffer(max_chars=24)
    dense = "あ" * 60
    pieces = buf.push(dense)
    tail = buf.flush()
    if tail:
        pieces.append(tail)
    assert "".join(pieces) == dense
    assert all(len(piece) <= 24 for piece in pieces)
