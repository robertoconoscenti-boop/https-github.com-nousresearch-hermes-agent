"""Tests for harmony reasoning-leak scrubbing (agent/harmony_scrub.py).

Covers the complete-string stripper (strip_harmony_leak) and the streaming gate
(via StreamingThinkScrubber), including the over-strip regressions an adversarial
review found in the first cut of this fix, and that benign prose is untouched.
"""

import pytest

from agent.harmony_scrub import strip_harmony_leak
from agent.think_scrubber import StreamingThinkScrubber


def _stream(deltas):
    """Feed deltas through a fresh scrubber and return the assembled output."""
    s = StreamingThinkScrubber()
    out = [s.feed(d) for d in deltas]
    out.append(s.flush())
    return "".join(out)


# ── strip_harmony_leak: real leak shapes are stripped ───────────────────────
@pytest.mark.parametrize("inp,exp", [
    # degraded shape (a): bare channel word + reasoning + lone <channel|> + answer
    ("thought\nThe user wants X. My plan is Y.<channel|>Here is the answer.",
     "Here is the answer."),
    ("analysis\nreasoning here<channel|>final<|message|>The reply.", "The reply."),
    # canonical shape (b): full control tokens, answer in the final channel
    ("<|channel|>analysis<|message|>plan plan<|channel|>final<|message|>The answer.",
     "The answer."),
    ("<|start|>assistant<|channel|>analysis<|message|>think<|end|>"
     "<|start|>assistant<|channel|>final<|message|>Done.<|return|>", "Done."),
    # commentary channel is handled too
    ("<|channel|>commentary<|message|>hmm<|channel|>final<|message|>Yes.", "Yes."),
    # multiple analysis blocks → keep only after the LAST final marker
    ("<|channel|>analysis<|message|>a<|channel|>final<|message|>x"
     "<|channel|>final<|message|>real", "real"),
])
def test_strip_harmony_leak_strips_real_leaks(inp, exp):
    assert strip_harmony_leak(inp) == exp


# ── over-strip regressions (what the review caught) ─────────────────────────
def test_final_word_of_answer_is_preserved():
    # Degraded separator must NOT consume a following "Final"/"Finally".
    assert strip_harmony_leak("analysis\nx<channel|>Final answer: 42") == "Final answer: 42"
    assert strip_harmony_leak("thought\ny<channel|>Finally, done.") == "Finally, done."


def test_canonical_is_not_glued_together():
    # The token-only strip must not leave reasoning glued to the answer.
    out = strip_harmony_leak("<|channel|>analysis<|message|>plan plan<|channel|>final<|message|>Answer.")
    assert out == "Answer."
    assert "plan" not in out


# ── benign prose is never touched ───────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "The computer, eh? Let me help with that.",
    "Analysis of Q2 revenue: we grew 12%.",          # word followed by prose
    "Thought experiments are a useful tool.",         # word followed by prose
    "Analysis:\nRevenue grew 12% this quarter.",      # standalone word but no channel token
    "In harmony format, the <|channel|> token separates channels.",  # quotes a token mid-msg
    "Here is how <|channel|>final<|message|> works in the spec.",     # quotes final marker mid-msg
    # Combined-condition false positive (both a heading AND a quoted token) — the
    # heading uses a COLON, so it must not be treated as a bare channel-name head.
    "Analysis:\nThe harmony format uses a <|channel|> token to separate sections. Done.",
    "Analysis:\nModels emit <|channel|>final<|message|> before the answer. Note that.",
    "thought:\nremember the <|channel|> control token exists.",
    "",
])
def test_strip_harmony_leak_leaves_benign_prose(text):
    assert strip_harmony_leak(text) == text


# ── streaming: leaks suppressed even split across deltas ─────────────────────
def test_stream_bare_word_leak_suppressed():
    assert _stream(["thou", "ght\nplan plan ", "more<chan", "nel|>", "Hi ", "there."]) == "Hi there."


def test_stream_canonical_leak_split_tokens():
    assert _stream(["<|chan", "nel|>analysis<|mess", "age|>plan<|channel|>fi",
                    "nal<|message|>Real ", "answer."]) == "Real answer."


def test_stream_final_word_preserved():
    assert _stream(["analysis\n", "x<channel|>", "Final answer: 42"]) == "Final answer: 42"


# ── streaming: benign output is byte-for-byte unchanged ─────────────────────
@pytest.mark.parametrize("deltas,exp", [
    (["Analysis of ", "Q2 revenue: ", "we grew 12%."], "Analysis of Q2 revenue: we grew 12%."),
    (["Thought ", "experiments ", "are fun."], "Thought experiments are fun."),
    (["Just ", "a normal ", "reply."], "Just a normal reply."),
    (["The answer ", "is 42."], "The answer is 42."),
])
def test_stream_benign_unchanged(deltas, exp):
    assert _stream(deltas) == exp


def test_stream_still_strips_think_tags():
    # The pre-existing tag machine must keep working behind the harmony gate.
    assert _stream(["<think>secret ", "reasoning</think>", "Visible ", "answer."]) == "Visible answer."
    assert _stream(["prose <think>x</think> more"]) == "prose  more"


def test_stream_benign_analysis_colon_not_suppressed():
    # "Analysis:\n…" is a benign heading (colon, not the leak's bare-word+newline
    # shape) — it streams straight through, even when it later quotes a token.
    assert _stream(["Analysis:\n", "Revenue grew ", "12%."]) == "Analysis:\nRevenue grew 12%."
    assert _stream(["Analysis:\n", "The <|channel|> ", "token sep."]) == "Analysis:\nThe <|channel|> token sep."
