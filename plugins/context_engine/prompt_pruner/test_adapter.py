"""
Tests for the PromptPrunerEngine adapter and engine.
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "src"))

import pytest
from plugins.context_engine.prompt_pruner.adapter import (
    hermes_to_library_messages,
    library_to_hermes_messages,
    prune_hermes_messages,
    estimate_tokens_hermes,
    _message_role_to_library,
    _library_role_to_hermes,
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
    from plugins.context_engine.prompt_pruner.adapter import _extract_text_content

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
            "content": None,
            "tool_calls": [
                {"id": "call_123", "function": {"name": "search", "arguments": '{"query": "X"}'}}
            ],
        },
        {"role": "tool", "content": "Results for X", "tool_call_id": "call_123", "name": "search"},
    ]

    lib_msgs = hermes_to_library_messages(hermes_msgs)

    assert len(lib_msgs) == 3
    assert lib_msgs[1].role == ROLE_ASSISTANT
    assert lib_msgs[2].role == ROLE_TOOL_OUTPUT
    assert lib_msgs[2].tool_call_key == "tool:search"
    assert lib_msgs[2].turn == 1


def test_library_to_hermes_roundtrip():
    """Test round-trip conversion preserves essential content."""
    hermes_msgs = [
        {"role": "system", "content": "System prompt"},
        {"role": "user", "content": "User message"},
        {"role": "assistant", "content": "Assistant reply"},
    ]

    lib_msgs = hermes_to_library_messages(hermes_msgs)
    back = library_to_hermes_messages(lib_msgs)

    assert len(back) == 3
    assert back[0]["role"] == "system"
    assert back[1]["role"] == "user"
    assert back[2]["role"] == "assistant"
    assert "System prompt" in back[0]["content"]
    assert "User message" in back[1]["content"]


def test_prune_expired_tool_output():
    """Test that expired (superseded) tool outputs are removed."""
    hermes_msgs = [
        {"role": "user", "content": "Search A"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "function": {"name": "search", "arguments": '{"q":"A"}'}}]},
        {"role": "tool", "content": "Old result A", "tool_call_id": "c1", "name": "search"},
        {"role": "user", "content": "Search A again"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c2", "function": {"name": "search", "arguments": '{"q":"A"}'}}]},
        {"role": "tool", "content": "New result A", "tool_call_id": "c2", "name": "search"},
    ]

    pruned, report = prune_hermes_messages(hermes_msgs)

    # Should keep the newer tool output, drop the older one
    tool_outputs = [m for m in pruned if m.get("role") == "tool"]
    assert len(tool_outputs) == 1
    assert tool_outputs[0]["content"] == "New result A"
    assert report.expired_removed == 1


def test_prune_duplicate_retrieved_docs():
    """Test that duplicate retrieved docs are collapsed."""
    hermes_msgs = [
        {"role": "user", "content": "Query"},
        {"role": "user", "content": "Retrieved passage about X"},
        {"role": "user", "content": "RETRIEVED passage   about   X"},  # near-duplicate
    ]

    pruned, report = prune_hermes_messages(hermes_msgs)

    # Should keep only the first occurrence
    user_msgs = [m for m in pruned if m.get("role") == "user"]
    assert len(user_msgs) == 2  # system + 1 user
    assert report.duplicates_removed == 1


def test_dependency_restoration():
    """Test that DEFINE/REF dependencies are restored."""
    hermes_msgs = [
        {"role": "user", "content": "My format is CSV. DEFINE:fmt1"},
        {"role": "assistant", "content": "Got it"},
        {"role": "user", "content": "Search again"},
        {"role": "assistant", "content": "Results"},
        {"role": "user", "content": "Export now. REF:fmt1"},  # references the DEFINE
    ]

    pruned, report = prune_hermes_messages(hermes_msgs)

    # The DEFINE message should be restored even if it would be dropped
    contents = [m["content"] for m in pruned]
    assert any("DEFINE:fmt1" in c for c in contents)
    assert report.restored_for_dependency >= 1


def test_estimate_tokens():
    """Test token estimation on Hermes messages."""
    msgs = [
        {"role": "user", "content": "Hello world"},
        {"role": "assistant", "content": "Hi there!" * 10},
    ]
    tokens = estimate_tokens_hermes(msgs)
    assert tokens > 0


def test_prompt_pruner_idempotence():
    """Test that prune(prune(x)) == prune(x)."""
    hermes_msgs = [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": "Reply 1"},
        {"role": "user", "content": "Search A"},
        {"role": "tool", "content": "Result A", "tool_call_id": "c1", "name": "search"},
        {"role": "user", "content": "Search A again"},
        {"role": "tool", "content": "Result A newer", "tool_call_id": "c2", "name": "search"},
        {"role": "user", "content": "Search B"},
        {"role": "tool", "content": "Result B", "tool_call_id": "c3", "name": "search"},
        {"role": "user", "content": "REF:pref1"},
    ]

    once, _ = prune_hermes_messages(hermes_msgs)
    twice, _ = prune_hermes_messages(once)

    once_ids = [m.get("id") or m.get("content")[:20] for m in once]
    twice_ids = [m.get("id") or m.get("content")[:20] for m in twice]

    assert once_ids == twice_ids, "Pruning should be idempotent"


def test_define_ref_detection():
    """Test DEFINE and REF pattern detection."""
    from plugins.context_engine.prompt_pruner.adapter import _infer_defines_keys, _infer_references

    content = "My preferred output is CSV. DEFINE:fmt_csv DEFINE:lang_python"
    msg = {"role": "user", "content": content}

    keys = _infer_defines_keys(content, msg)
    assert "fmt_csv" in keys
    assert "lang_python" in keys

    ref_content = "Please use REF:fmt_csv and REF:lang_python"
    refs = _infer_references(ref_content)
    assert "fmt_csv" in refs
    assert "lang_python" in refs


if __name__ == "__main__":
    pytest.main([__file__, "-v"])