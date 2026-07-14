"""
Adapter between Hermes OpenAI-format messages and prompt-pruning-layer Message model.

Hermes message format (OpenAI-compatible):
    {
        "role": "system" | "user" | "assistant" | "tool",
        "content": str | list[dict],  # can be string or content blocks
        "tool_call_id": str,          # for tool messages
        "tool_calls": [               # for assistant messages with tool calls
            {"id": "...", "function": {"name": "...", "arguments": "..."}}
        ],
        "name": str,                  # for tool messages (function name)
        # ... other fields
    }

Library Message model:
    Message(
        id: str,
        role: str,          # "system", "user", "assistant", "tool_output", "retrieved_doc"
        content: str,
        turn: int,
        tool_call_key: Optional[str],    # groups repeated calls to same tool
        expires_after_turn: Optional[int],
        defines_keys: list[str],         # keys this message defines (DEFINE:key)
    )
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional

from ._vendored_prompt_pruning import Message, PromptPruner, PromptBuilder, PruneReport
from ._vendored_prompt_pruning.message_model import (
    ROLE_SYSTEM,
    ROLE_USER,
    ROLE_ASSISTANT,
    ROLE_TOOL_OUTPUT,
    ROLE_RETRIEVED_DOC,
    VALID_ROLES,
)


# Regex patterns for DEFINE/REF detection in content
DEFINE_PATTERN = re.compile(r"DEFINE:([A-Za-z0-9_\-]+)")
REF_PATTERN = re.compile(r"REF:([A-Za-z0-9_\-]+)")

# Default expiration: tool outputs expire after this many turns
DEFAULT_TOOL_EXPIRE_TURNS = 5


def _extract_text_content(content: Any) -> str:
    """Extract plain text from Hermes content (string or content blocks)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        # Handle content blocks: [{"type": "text", "text": "..."}, ...]
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text" and "text" in block:
                    parts.append(block["text"])
                elif "text" in block:
                    parts.append(block["text"])
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return str(content)


def _infer_tool_call_key(msg: Dict[str, Any]) -> Optional[str]:
    """
    Infer a tool_call_key for a tool output message.
    Uses the function name from the original tool call if available,
    or falls back to the tool_call_id.
    """
    # For tool messages, the function name is in "name" field
    if msg.get("role") == "tool" and msg.get("name"):
        return f"tool:{msg['name']}"
    # For assistant messages with tool_calls, extract function names
    if msg.get("role") == "assistant" and msg.get("tool_calls"):
        names = []
        for tc in msg["tool_calls"]:
            if isinstance(tc, dict) and tc.get("function", {}).get("name"):
                names.append(tc["function"]["name"])
        if names:
            return f"tool:{','.join(names)}"
    return None


def _infer_defines_keys(content: str, msg: Dict[str, Any]) -> List[str]:
    """
    Extract DEFINE keys from content, with fallback inference.
    """
    keys = DEFINE_PATTERN.findall(content)

    # Also infer from tool outputs that set preferences/state
    if not keys and msg.get("role") == "tool":
        # Look for patterns like "setting=value", "preference: value", etc.
        # This is a lightweight heuristic; the library's explicit DEFINE: is preferred
        pass

    return keys


def _infer_references(content: str) -> List[str]:
    """Extract REF keys from content."""
    return REF_PATTERN.findall(content)


def _message_role_to_library(role: str) -> str:
    """Map Hermes roles to library roles."""
    mapping = {
        "system": ROLE_SYSTEM,
        "user": ROLE_USER,
        "assistant": ROLE_ASSISTANT,
        "tool": ROLE_TOOL_OUTPUT,
        "function": ROLE_TOOL_OUTPUT,  # legacy
        "retrieved_doc": ROLE_RETRIEVED_DOC,  # special role for RAG docs
    }
    return mapping.get(role, ROLE_USER)


def _library_role_to_hermes(role: str) -> str:
    """Map library roles back to Hermes roles."""
    mapping = {
        ROLE_SYSTEM: "system",
        ROLE_USER: "user",
        ROLE_ASSISTANT: "assistant",
        ROLE_TOOL_OUTPUT: "tool",
        ROLE_RETRIEVED_DOC: "user",  # retrieved docs appear as user context
    }
    return mapping.get(role, "user")


def hermes_to_library_messages(
    hermes_messages: List[Dict[str, Any]],
    start_turn: int = 0,
) -> List[Message]:
    """
    Convert Hermes OpenAI-format messages to library Message objects.

    Args:
        hermes_messages: List of message dicts in OpenAI format
        start_turn: Starting turn number (for continuing conversations)

    Returns:
        List of Message objects ready for the pruner
    """
    library_messages = []
    turn = start_turn
    tool_output_turns = {}  # track turn of last tool output per tool_call_key

    for idx, msg in enumerate(hermes_messages):
        role = _message_role_to_library(msg.get("role", "user"))
        content = _extract_text_content(msg.get("content"))

        # Skip empty messages (but keep assistant messages with tool_calls even if content is None)
        if not content and role not in (ROLE_SYSTEM, ROLE_ASSISTANT):
            continue

        # Determine turn number
        # System messages are turn 0
        # User/assistant pairs share a turn
        # Tool outputs belong to the same turn as their parent
        if role == ROLE_SYSTEM:
            turn = 0
        elif role in (ROLE_USER, ROLE_ASSISTANT):
            # User message starts a new turn; assistant is same turn
            if role == ROLE_USER or idx == 0:
                turn += 1
        elif role == ROLE_TOOL_OUTPUT:
            # Tool output belongs to current turn
            pass

        # Build tool_call_key
        tool_call_key = None
        if role == ROLE_TOOL_OUTPUT:
            tool_call_key = _infer_tool_call_key(msg)
            # Track expiration
            if tool_call_key:
                tool_output_turns[tool_call_key] = turn

        # Build defines_keys
        defines_keys = _infer_defines_keys(content, msg)

        # Build expires_after_turn for tool outputs
        expires_after_turn = None
        if role == ROLE_TOOL_OUTPUT and tool_call_key:
            expires_after_turn = turn + DEFAULT_TOOL_EXPIRE_TURNS

        # Generate stable ID
        msg_id = msg.get("id") or f"msg_{idx}_{uuid.uuid4().hex[:8]}"

        lib_msg = Message(
            id=msg_id,
            role=role,
            content=content,
            turn=turn,
            tool_call_key=tool_call_key,
            expires_after_turn=expires_after_turn,
            defines_keys=defines_keys,
        )
        library_messages.append(lib_msg)

    return library_messages


def library_to_hermes_messages(library_messages: List[Message]) -> List[Dict[str, Any]]:
    """
    Convert library Message objects back to Hermes OpenAI-format messages.
    """
    hermes_messages = []
    for m in library_messages:
        # Reconstruct content
        content = m.content

        # Add DEFINE markers back if they were in the original
        if m.defines_keys:
            for key in m.defines_keys:
                if f"DEFINE:{key}" not in content:
                    content += f" DEFINE:{key}"

        hermes_msg = {
            "role": _library_role_to_hermes(m.role),
            "content": content,
        }

        # Restore tool_call_id for tool outputs
        if m.role == ROLE_TOOL_OUTPUT and m.tool_call_key:
            # Extract function name from tool_call_key
            if m.tool_call_key.startswith("tool:"):
                func_name = m.tool_call_key[5:]
                hermes_msg["name"] = func_name
            # tool_call_id is not tracked in library model; would need additional mapping

        if m.id:
            hermes_msg["id"] = m.id

        hermes_messages.append(hermes_msg)

    return hermes_messages


def prune_hermes_messages(
    hermes_messages: List[Dict[str, Any]],
    start_turn: int = 0,
) -> tuple[List[Dict[str, Any]], PruneReport]:
    """
    High-level function: prune Hermes messages using the library.

    Returns:
        (pruned_messages, report)
    """
    library_messages = hermes_to_library_messages(hermes_messages, start_turn)
    pruner = PromptPruner()
    pruned_lib, report = pruner.prune(library_messages)
    pruned_hermes = library_to_hermes_messages(pruned_lib)
    return pruned_hermes, report


def estimate_tokens_hermes(messages: List[Dict[str, Any]]) -> int:
    """
    Estimate token count for a list of Hermes messages using the library's heuristic.
    """
    lib_msgs = hermes_to_library_messages(messages)
    total = 0
    for m in lib_msgs:
        total += m.approx_token_count()
    return total