"""Regression tests for iterative context-summary continuity."""

from unittest.mock import MagicMock, patch

from agent.context_compressor import (
    COMPRESSED_SUMMARY_METADATA_KEY,
    ContextCompressor,
    SUMMARY_PREFIX,
    _RESTART_HANDOFF_PROBE_EXTRA_MESSAGES,
    _SUMMARY_END_MARKER,
)


def _compressor(protect_first_n: int = 1) -> ContextCompressor:
    with patch("agent.context_compressor.get_model_context_length", return_value=100000):
        return ContextCompressor(
            model="test/model",
            threshold_percent=0.85,
            protect_first_n=protect_first_n,
            protect_last_n=1,
            quiet_mode=True,
        )


def _response(content: str):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = content
    return mock_response


def _messages_with_handoff(summary_body: str):
    return [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": f"{SUMMARY_PREFIX}\n{summary_body}"},
        {"role": "assistant", "content": "handoff acknowledged after resume"},
        {"role": "user", "content": "new user turn after resume"},
        {"role": "assistant", "content": "new assistant work after resume"},
        {"role": "user", "content": "more new work after resume"},
        {"role": "assistant", "content": "latest tail response"},
        {"role": "user", "content": "final active request stays in protected tail"},
    ]


def _messages_with_default_handoff(summary_body: str):
    return [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "original task before first compaction"},
        {"role": "assistant", "content": "original answer before first compaction"},
        {"role": "user", "content": "original follow-up before first compaction"},
        {"role": "assistant", "content": f"{SUMMARY_PREFIX}\n{summary_body}"},
        {"role": "user", "content": "new user turn after restart"},
        {"role": "assistant", "content": "new assistant work after restart"},
        {"role": "user", "content": "more new work after restart"},
        {"role": "assistant", "content": "latest tail response"},
        {"role": "user", "content": "final active request stays in protected tail"},
    ]


def _messages_with_summary_at_index(summary_index: int):
    msgs = [{"role": "system", "content": "system prompt"}]
    for idx in range(1, summary_index):
        role = "user" if idx % 2 else "assistant"
        msgs.append({"role": role, "content": f"probe filler {idx}"})
    role = "user" if summary_index % 2 else "assistant"
    msgs.append({"role": role, "content": f"{SUMMARY_PREFIX}\nboundary summary"})
    msgs.extend([
        {"role": "assistant", "content": "new answer"},
        {"role": "user", "content": "tail request"},
    ])
    return msgs


def test_existing_previous_summary_is_not_serialized_again_as_new_turn():
    """Same-process iterative compression should not feed the old handoff twice."""
    compressor = _compressor()
    old_summary = "OLD-SUMMARY-BODY unique continuity facts"
    compressor._previous_summary = old_summary

    with patch("agent.context_compressor.call_llm", return_value=_response("updated summary")) as mock_call:
        compressor.compress(_messages_with_handoff(old_summary))

    prompt = mock_call.call_args.kwargs["messages"][0]["content"]
    assert "PREVIOUS SUMMARY:" in prompt
    assert "NEW TURNS TO INCORPORATE:" in prompt
    assert prompt.count(old_summary) == 1
    assert f"[USER]: {SUMMARY_PREFIX}" not in prompt


def test_resume_rehydrates_previous_summary_from_handoff_message():
    """After restart/resume, the persisted handoff should regain summary identity."""
    compressor = _compressor()
    old_summary = "RESUMED-SUMMARY-BODY durable continuity facts"
    assert compressor._previous_summary is None

    with patch("agent.context_compressor.call_llm", return_value=_response("updated summary")) as mock_call:
        compressor.compress(_messages_with_handoff(old_summary))

    prompt = mock_call.call_args.kwargs["messages"][0]["content"]
    assert "PREVIOUS SUMMARY:" in prompt
    assert "NEW TURNS TO INCORPORATE:" in prompt
    assert "TURNS TO SUMMARIZE:" not in prompt
    assert prompt.count(old_summary) == 1
    assert f"[USER]: {SUMMARY_PREFIX}" not in prompt


def test_handoff_in_protected_head_populates_previous_summary_before_update():
    """A resumed protected-head handoff should restore iterative-summary state."""
    compressor = _compressor()
    old_summary = "PROTECTED-HEAD-SUMMARY durable facts from before restart"
    seen_turns = []

    def fake_generate_summary(turns_to_summarize, focus_topic=None):
        seen_turns.extend(turns_to_summarize)
        return "new summary from resumed turns"

    with patch.object(compressor, "_generate_summary", side_effect=fake_generate_summary):
        compressor.compress(_messages_with_handoff(old_summary))

    assert compressor._previous_summary == old_summary
    assert seen_turns
    assert all(old_summary not in str(msg.get("content", "")) for msg in seen_turns)


def test_resume_handoff_in_protected_head_is_not_preserved_as_fossil():
    """After restart, a persisted handoff summary should decay head protection."""
    compressor = _compressor()
    old_summary = "RESTART-FOSSIL-SUMMARY durable facts from before restart"

    with patch("agent.context_compressor.call_llm", return_value=_response("fresh summary")):
        result = compressor.compress(_messages_with_handoff(old_summary))

    assert compressor._previous_summary == "fresh summary"
    summary_messages = [
        msg for msg in result
        if ContextCompressor._has_compressed_summary_metadata(msg)
        or ContextCompressor._is_context_summary_content(msg.get("content"))
    ]
    assert len(summary_messages) == 1
    assert all(
        old_summary not in str(msg.get("content", ""))
        for msg in result
    )


def test_resume_handoff_after_default_protected_head_decays_initial_turns():
    """Default protect_first_n=3 should not fossilize old protected head turns."""
    compressor = _compressor(protect_first_n=3)
    old_summary = "DEFAULT-RESTART-SUMMARY durable facts from before restart"

    with patch("agent.context_compressor.call_llm", return_value=_response("fresh summary")) as mock_call:
        result = compressor.compress(_messages_with_default_handoff(old_summary))

    prompt = mock_call.call_args.kwargs["messages"][0]["content"]
    assert "PREVIOUS SUMMARY:" in prompt
    assert prompt.count(old_summary) == 1
    assert "original task before first compaction" in prompt
    assert "original answer before first compaction" in prompt
    assert "original follow-up before first compaction" in prompt
    assert f"[ASSISTANT]: {SUMMARY_PREFIX}" not in prompt
    assert compressor._previous_summary == "fresh summary"
    assert all(
        "original task before first compaction" not in str(msg.get("content", ""))
        for msg in result
    )
    assert all(
        "original answer before first compaction" not in str(msg.get("content", ""))
        for msg in result
    )
    assert all(
        old_summary not in str(msg.get("content", ""))
        for msg in result
    )


def test_tail_summary_marker_does_not_decay_first_compaction_head():
    """A live tail summary-looking message should not mimic a resumed handoff."""
    compressor = _compressor(protect_first_n=3)
    tail_summary = "TAIL-SUMMARY-LIKE message belongs to current protected tail"
    msgs = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "HEAD-ONE original request"},
        {"role": "assistant", "content": "HEAD-TWO original answer"},
        {"role": "user", "content": "HEAD-THREE original follow-up"},
        {"role": "assistant", "content": "middle answer one"},
        {"role": "user", "content": "middle request two"},
        {"role": "assistant", "content": "middle answer two"},
        {"role": "user", "content": "middle request three"},
        {"role": "assistant", "content": "middle answer three"},
        {"role": "user", "content": "middle request four"},
        {"role": "assistant", "content": f"{SUMMARY_PREFIX}\n{tail_summary}"},
        {"role": "user", "content": "final active request stays in protected tail"},
    ]

    with patch("agent.context_compressor.call_llm", return_value=_response("fresh summary")):
        result = compressor.compress(msgs)

    result_text = "\n".join(str(msg.get("content", "")) for msg in result)
    assert "HEAD-ONE original request" in result_text
    assert "HEAD-TWO original answer" in result_text
    assert "HEAD-THREE original follow-up" in result_text
    assert tail_summary not in result_text


def test_restart_handoff_in_protected_tail_is_folded_not_preserved():
    """Short resumed transcripts should not copy old summaries as tail."""
    compressor = _compressor(protect_first_n=3)
    old_summary = "TAIL-PROTECTED-OLD-SUMMARY durable facts"

    msgs = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "original task"},
        {"role": "assistant", "content": "original answer"},
        {"role": "user", "content": "original follow-up"},
        {"role": "assistant", "content": f"{SUMMARY_PREFIX}\n{old_summary}"},
        {"role": "user", "content": "active request"},
    ]

    with patch("agent.context_compressor.call_llm", return_value=_response("fresh summary")) as mock_call:
        result = compressor.compress(msgs)

    prompt = mock_call.call_args.kwargs["messages"][0]["content"]
    assert "PREVIOUS SUMMARY:" in prompt
    assert prompt.count(old_summary) == 1
    result_text = "\n".join(str(msg.get("content", "")) for msg in result)
    assert old_summary not in result_text
    assert "active request" in result_text
    assert sum(
        1 for msg in result if ContextCompressor._is_context_summary_message(msg)
    ) == 1


def test_restart_handoff_fallback_preserves_rehydrated_summary_body():
    """Deterministic fallback should retain the rehydrated old summary."""
    compressor = _compressor(protect_first_n=3)
    old_summary = "FALLBACK-OLD-SUMMARY durable fact must survive"
    msgs = _messages_with_default_handoff(old_summary)

    with patch.object(
        ContextCompressor,
        "_find_tail_cut_by_tokens",
        return_value=len(msgs) - 1,
    ):
        with patch.object(compressor, "_generate_summary", return_value=None):
            result = compressor.compress(msgs)

    result_text = "\n".join(str(msg.get("content", "")) for msg in result)
    assert result_text.count(old_summary) == 1
    assert compressor._last_summary_dropped_count == 7
    assert sum(
        1 for msg in result if ContextCompressor._is_context_summary_message(msg)
    ) == 1


def test_zero_protect_first_n_still_folds_restart_fossil():
    """protect_first_n=0 should still self-heal restarted summaries."""
    compressor = _compressor(protect_first_n=0)
    old_summary = "OLD-SUMMARY-ZERO-PROTECT durable facts"
    msgs = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "task one"},
        {"role": "assistant", "content": "answer one"},
        {"role": "user", "content": "task two"},
        {"role": "assistant", "content": f"{SUMMARY_PREFIX}\n{old_summary}"},
        {"role": "user", "content": "active request"},
    ]

    with patch("agent.context_compressor.call_llm", return_value=_response("fresh summary")):
        result = compressor.compress(msgs)

    result_text = "\n".join(str(msg.get("content", "")) for msg in result)
    assert old_summary not in result_text
    assert result_text.index(_SUMMARY_END_MARKER) < result_text.index("active request")
    assert sum(
        1 for msg in result if ContextCompressor._is_context_summary_message(msg)
    ) == 1


def test_fossil_beyond_restart_probe_window_is_still_folded():
    """Self-heal should find summaries that drift past the decay probe."""
    compressor = _compressor(protect_first_n=1)
    old_summary = "OLD-SUMMARY-FAR-FROM-HEAD durable facts"
    msgs = [{"role": "system", "content": "system prompt"}]
    msgs += [
        {
            "role": "user" if idx % 2 else "assistant",
            "content": f"filler {idx}",
        }
        for idx in range(1, 6)
    ]
    msgs += [
        {"role": "assistant", "content": f"{SUMMARY_PREFIX}\n{old_summary}"},
        {"role": "user", "content": "active request"},
    ]

    assert compressor._effective_protect_first_n(msgs) == compressor.protect_first_n

    with patch("agent.context_compressor.call_llm", return_value=_response("fresh summary")):
        result = compressor.compress(msgs)

    assert all(old_summary not in str(msg.get("content", "")) for msg in result)


def test_tail_turns_before_late_handoff_are_not_lost():
    """Live turns before a protected-tail handoff stay verbatim in output."""
    compressor = _compressor(protect_first_n=1)
    old_summary = "LATE-TAIL-OLD-SUMMARY"
    msgs = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "task"},
        {"role": "assistant", "content": "answer"},
        {"role": "user", "content": "filler A"},
        {"role": "assistant", "content": "filler B"},
        {"role": "user", "content": "LIVE-TAIL-FOLLOWUP-must-survive"},
        {"role": "assistant", "content": f"{SUMMARY_PREFIX}\n{old_summary}"},
    ]

    with patch.object(ContextCompressor, "_find_tail_cut_by_tokens", return_value=5):
        with patch(
            "agent.context_compressor.call_llm",
            return_value=_response("fresh summary"),
        ) as mock_call:
            result = compressor.compress(msgs, focus_topic="boundary regression")

    prompt = mock_call.call_args.kwargs["messages"][0]["content"]
    result_text = "\n".join(str(msg.get("content", "")) for msg in result)
    assert "LIVE-TAIL-FOLLOWUP-must-survive" not in prompt
    assert "LIVE-TAIL-FOLLOWUP-must-survive" in result_text
    assert old_summary not in result_text


def test_user_role_fossil_does_not_satisfy_surviving_user_guard():
    """A removed user-role handoff cannot be the transcript's only user."""
    compressor = _compressor(protect_first_n=1)
    msgs = [
        {"role": "developer", "content": "protected setup"},
        {"role": "assistant", "content": "work 1"},
        {"role": "tool", "content": "result 1"},
        {"role": "assistant", "content": "work 2"},
        {"role": "tool", "content": "result 2"},
        {"role": "tool", "content": "protected tail result"},
        {"role": "assistant", "content": "protected tail answer"},
        {"role": "user", "content": f"{SUMMARY_PREFIX}\nremoved user-role handoff"},
    ]

    with patch.object(ContextCompressor, "_find_tail_cut_by_tokens", return_value=5):
        with patch(
            "agent.context_compressor.call_llm",
            return_value=_response("fresh summary"),
        ):
            result = compressor.compress(msgs, focus_topic="user-role regression")

    assert any(msg.get("role") == "user" for msg in result)
    assert all("removed user-role handoff" not in str(msg.get("content", "")) for msg in result)


def test_all_tail_messages_are_fossils_leaves_head_plus_summary_only():
    """An all-fossil protected tail still emits the fresh summary."""
    compressor = _compressor(protect_first_n=1)
    msgs = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "task one"},
        {"role": "assistant", "content": "answer one"},
        {"role": "user", "content": "task two"},
        {"role": "assistant", "content": f"{SUMMARY_PREFIX}\nstacked fossil one"},
        {"role": "user", "content": f"{SUMMARY_PREFIX}\nstacked fossil two"},
    ]

    with patch.object(ContextCompressor, "_find_tail_cut_by_tokens", return_value=4):
        with patch(
            "agent.context_compressor.call_llm",
            return_value=_response("fresh summary"),
        ):
            result = compressor.compress(msgs, focus_topic="all-fossil tail")

    assert result
    assert sum(
        1 for msg in result if ContextCompressor._is_context_summary_message(msg)
    ) == 1
    assert all("stacked fossil" not in str(msg.get("content", "")) for msg in result)


def test_abort_on_summary_failure_preserves_wide_fossil_search_on_retry():
    """An aborted first attempt keeps restart-wide fossil healing on retry."""
    compressor = _compressor(protect_first_n=3)
    compressor.abort_on_summary_failure = True
    old_summary = "ABORT-RETRY-OLD-SUMMARY"
    msgs = _messages_with_default_handoff(old_summary)

    with patch.object(compressor, "_generate_summary", return_value=None):
        unchanged = compressor.compress(msgs)

    assert unchanged == msgs
    assert compressor.compression_count == 0

    with patch(
        "agent.context_compressor.call_llm",
        return_value=_response("fresh summary"),
    ):
        result = compressor.compress(msgs, focus_topic="abort retry")

    assert all(old_summary not in str(msg.get("content", "")) for msg in result)


def test_forced_leading_merged_summary_strips_live_tail_from_summary_body():
    """Rehydrating a forced-leading merged summary should ignore live tail."""
    merged = (
        f"{SUMMARY_PREFIX}\nSUMMARY_BODY\n\n"
        f"{_SUMMARY_END_MARKER}\n\n"
        "LIVE_TAIL_REQUEST"
    )

    assert ContextCompressor._is_context_summary_content(merged) is True
    assert ContextCompressor._strip_summary_prefix(merged) == "SUMMARY_BODY"


def test_restart_probe_boundary_summary_just_inside_window_decays():
    """A summary at the last restart-probe index should still decay."""
    compressor = _compressor(protect_first_n=3)
    first_non_system = 1
    last_probe_idx = (
        first_non_system
        + compressor.protect_first_n
        + _RESTART_HANDOFF_PROBE_EXTRA_MESSAGES
        - 1
    )

    assert (
        compressor._effective_protect_first_n(
            _messages_with_summary_at_index(last_probe_idx)
        )
        == 0
    )


def test_restart_probe_boundary_summary_just_outside_window_does_not_decay():
    """A summary past the restart-probe window should not decay."""
    compressor = _compressor(protect_first_n=3)
    first_non_system = 1
    first_outside_probe_idx = (
        first_non_system
        + compressor.protect_first_n
        + _RESTART_HANDOFF_PROBE_EXTRA_MESSAGES
    )

    assert (
        compressor._effective_protect_first_n(
            _messages_with_summary_at_index(first_outside_probe_idx)
        )
        == compressor.protect_first_n
    )


def test_restart_stacked_handoffs_fold_stray_head_and_collapse_to_single_summary():
    """Stacked restart summaries should keep stray head turns as new input."""
    compressor = _compressor(protect_first_n=3)
    old_summary = "OLD-ONLY facts from the first compaction"
    newer_summary = "NEW-ONLY facts from work after restart"

    msgs = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "FOSSIL-HEAD-TURN live detail before summary"},
        {"role": "assistant", "content": f"{SUMMARY_PREFIX}\n{old_summary}"},
        {"role": "user", "content": f"{SUMMARY_PREFIX}\n{newer_summary}"},
        {"role": "assistant", "content": "work after restart"},
        {"role": "user", "content": "more work after restart"},
        {"role": "assistant", "content": "tail answer"},
        {"role": "user", "content": "active tail request"},
    ]

    with patch("agent.context_compressor.call_llm", return_value=_response("fresh summary")) as mock_call:
        result = compressor.compress(msgs)

    prompt = mock_call.call_args.kwargs["messages"][0]["content"]
    assert "PREVIOUS SUMMARY:" in prompt
    assert prompt.count(old_summary) == 1
    assert prompt.count(newer_summary) == 1
    assert "FOSSIL-HEAD-TURN live detail before summary" in prompt
    assert f"[ASSISTANT]: {SUMMARY_PREFIX}" not in prompt
    assert f"[USER]: {SUMMARY_PREFIX}" not in prompt
    summary_messages = [
        msg for msg in result
        if ContextCompressor._is_context_summary_message(msg)
    ]
    assert len(summary_messages) == 1
    assert all(old_summary not in str(msg.get("content", "")) for msg in result)
    assert all(newer_summary not in str(msg.get("content", "")) for msg in result)
    assert all("FOSSIL-HEAD-TURN" not in str(msg.get("content", "")) for msg in result)


def test_metadata_summary_decay_also_rehydrates_previous_summary():
    """Metadata-only in-process summaries should decay and rehydrate together."""
    compressor = _compressor(protect_first_n=3)

    msgs = [
        {"role": "system", "content": "system prompt"},
        {
            "role": "assistant",
            "content": "metadata-only prior summary",
            COMPRESSED_SUMMARY_METADATA_KEY: True,
        },
        {"role": "user", "content": "new work"},
        {"role": "assistant", "content": "new answer"},
        {"role": "user", "content": "tail request"},
        {"role": "assistant", "content": "tail answer"},
    ]

    with patch("agent.context_compressor.call_llm", return_value=_response("fresh summary")) as mock_call:
        compressor.compress(msgs)

    prompt = mock_call.call_args.kwargs["messages"][0]["content"]
    assert "PREVIOUS SUMMARY:" in prompt
    assert "metadata-only prior summary" in prompt
    assert compressor._previous_summary == "fresh summary"
