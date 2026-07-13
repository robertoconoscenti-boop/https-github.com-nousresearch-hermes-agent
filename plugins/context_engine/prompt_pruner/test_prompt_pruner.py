"""
Tests for the PromptPrunerEngine adapter and engine.
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", ".."))

import pytest
from plugins.context_engine.prompt_pruner.adapter import (
    hermes_to_library_messages,
    library_to_hermes_messages,
    prune_hermes_messages,
    estimate_tokens_hermes,
    _message_role_to_library,
    _library_role_to_hermes,
    _extract_text_content,
)
from plugins.context_engine.prompt_pruner._vendored_prompt_pruning import (
    Message, ROLE_SYSTEM, ROLE_USER, ROLE_ASSISTANT, ROLE_TOOL_OUTPUT, ROLE_RETRIEVED_DOC,
    PromptPruner, PromptBuilder,
)


def test_role_mapping():
    """Test Hermes -> Library role mapping."""
    assert _message_role_to_library("system") == ROLE_SYSTEM
    assert _message_role_to_library("user") == ROLE_USER
    assert _message_role_to_library("assistant") == ROLE_ASSISTANT
    assert _message_role_to_library("tool") == ROLE_TOOL_OUTPUT
    assert _message_role_to_library("function") == ROLE_TOOL_OUTPUT
    assert _message_role_to_library("unknown") == ROLE_USER  # fallback

    # Round-trip
    assert _library_role_to_hermes(ROLE_SYSTEM) == "system"
    assert _library_role_to_hermes(ROLE_USER) == "user"
    assert _library_role_to_hermes(ROLE_ASSISTANT) == "assistant"
    assert _library_role_to_hermes(ROLE_TOOL_OUTPUT) == "tool"
    assert _library_role_to_hermes(ROLE_RETRIEVED_DOC) == "user"


def test_extract_text_content():
    """Test content extraction from various formats."""
    assert _extract_text_content("plain string") == "plain string"
    assert _extract_text_content(None) == ""
    assert _extract_text_content([{"type": "text", "text": "block1"}, {"type": "text", "text": "block2"}]) == "block1\nblock2"
    assert _extract_text_content([{"text": "direct"}]) == "direct"
    assert _extract_text_content(["string", "in", "list"]) == "string\nin\nlist"


def test_hermes_to_library_basic():
    """Test basic message conversion."""
    hermes_msgs = [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there!"},
    ]

    lib_msgs = hermes_to_library_messages(hermes_msgs)

    assert len(lib_msgs) == 3
    assert lib_msgs[0].role == ROLE_SYSTEM
    assert lib_msgs[0].turn == 0
    assert lib_msgs[1].role == ROLE_USER
    assert lib_msgs[1].turn == 1
    assert lib_msgs[2].role == ROLE_ASSISTANT
    assert lib_msgs[2].turn == 1


def test_hermes_to_library_with_tools():
    """Test conversion with tool calls and tool outputs."""
    hermes_msgs = [
        {"role": "user", "content": "Search for X"},
        {
            "role": "assistant",
            "content": "I'll search for that",
            "tool_calls": [
                {"id": "call_1", "function": {"name": "search", "arguments": '{"query": "X"}'}}
            ],
        },
        {"role": "tool", "content": "Search results for X", "name": "search", "tool_call_id": "call_1"},
    ]

    lib_msgs = hermes_to_library_messages(hermes_msgs)

    # Should have user, assistant, tool_output
    assert len(lib_msgs) >= 2
    assert any(m.role == ROLE_TOOL_OUTPUT for m in lib_msgs)
    tool_msg = next(m for m in lib_msgs if m.role == ROLE_TOOL_OUTPUT)
    assert tool_msg.tool_call_key == "tool:search"


def test_expired_context_elimination():
    """Test that superseded tool outputs are removed."""
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "q1"},
        {"role": "tool", "content": "old result", "name": "get_weather", "tool_call_id": "call_1"},
        {"role": "user", "content": "q2"},
        {"role": "tool", "content": "newer result", "name": "get_weather", "tool_call_id": "call_2"},
    ]

    pruned, report = prune_hermes_messages(msgs)

    assert report.expired_removed == 1
    assert len(pruned) == 4  # removed the first tool output
    # The surviving tool output should be the newer one
    tool_contents = [m.get("content") for m in pruned if m["role"] == "tool"]
    assert "newer result" in tool_contents
    assert "old result" not in tool_contents


def test_duplicate_context_elimination():
    """Test that near-duplicate retrieved docs are collapsed."""
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "q1"},
        {"role": "retrieved_doc", "content": "Retrieved passage about X"},
        {"role": "retrieved_doc", "content": "RETRIEVED   passage   about   X"},  # near-duplicate
    ]

    pruned, report = prune_hermes_messages(msgs)

    assert report.duplicates_removed == 1
    assert len(pruned) == 3  # collapsed the duplicate


def test_dependency_restoration():
    """Test that DEFINE/REF dependencies are preserved."""
    msgs = [
        {"role": "user", "content": "My preferred output format is CSV. DEFINE:fmt1"},
        {"role": "tool", "content": "Setting updated DEFINE:fmt1", "name": "update_pref", "tool_call_id": "call_1"},
        {"role": "tool", "content": "New setting", "name": "update_pref", "tool_call_id": "call_2"},  # supersedes
        {"role": "user", "content": "Export the results. REF:fmt1"},  # references the DEFINE
    ]

    pruned, report = prune_hermes_messages(msgs)

    assert report.expired_removed == 1
    assert report.restored_for_dependency == 1
    # The first tool message should be restored
    tool_contents = [m.get("content") for m in pruned if m["role"] == "tool"]
    assert any("DEFINE:fmt1" in c for c in tool_contents)


def test_estimate_tokens_hermes():
    """Test token estimation."""
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hello world"},
    ]
    tokens = estimate_tokens_hermes(msgs)
    assert tokens > 0


def test_pruning_idempotent():
    """Test that pruning is idempotent."""
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "q1"},
        {"role": "tool", "content": "result1", "name": "t1", "tool_call_id": "c1"},
        {"role": "tool", "content": "result2", "name": "t1", "tool_call_id": "c2"},  # supersedes
        {"role": "user", "content": "q2"},
    ]

    pruned1, _ = prune_hermes_messages(msgs)
    pruned2, _ = prune_hermes_messages(pruned1)

    ids1 = {m.get("id") for m in pruned1}
    ids2 = {m.get("id") for m in pruned2}
    assert ids1 == ids2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])