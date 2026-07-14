#!/usr/bin/env python3
"""
Extract workload parameters from real Hermes session logs.

The prompt-pruning-layer's WorkloadConfig parameters are currently "illustrative,
not measured from production telemetry" (per the upstream repo). This script
analyzes actual Hermes session data to compute real workload parameters.

Usage:
    python -m plugins.context_engine.prompt_pruner.scripts.extract_workload_params \
        --session-dir ~/.hermes/sessions \
        --output plugins/context_engine/prompt_pruner/_vendored_prompt_pruning/corpus_generator.py

Or import as a module and call extract_from_sessions().
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, List, Dict


def _is_valid_tool_name(name: str) -> bool:
    """Filter out garbage tool names that are clearly not real tool identifiers."""
    if not name or not isinstance(name, str):
        return False
    # Too long - clearly garbage (shell commands, JSON blobs, etc.)
    if len(name) > 80:
        return False
    # Contains shell metacharacters or common garbage patterns
    garbage_patterns = [
        r'\s',  # any whitespace
        r'[;&|$`]',  # shell metacharacters
        r'[{}[\]<>]',  # brackets/braces typical of JSON/dict
        r'https?://',  # URLs
        r'\.\w{2,4}(\s|$)',  # file extensions
        r'^\s*$',  # empty/whitespace only
        r'^[<\[]',  # starts with angle bracket (looks like JSON/HTML)
        r'["\']',  # quotes
        r'^[-\d]+$',  # just numbers/dashes (like timestamps)
    ]
    for pat in garbage_patterns:
        if re.search(pat, name):
            return False
    return True


@dataclass
class WorkloadConfig:
    """Parameters defining a workload profile."""
    name: str
    retrieval_per_turn: float
    retrieval_overlap_rate: float
    tool_call_rate: float
    tool_repeat_rate: float
    tool_keys: list
    dependency_rate: float
    dependency_reference_rate: float
    overlap_window: int = 8


def load_session_files(session_dir: str) -> list[dict]:
    """Load all session JSON/JSONL files from directory."""
    sessions = []
    path = Path(session_dir)
    for file_path in path.glob("*.json*"):
        try:
            with open(file_path) as f:
                # Try JSON first (single object per file)
                data = json.load(f)
                if isinstance(data, dict) and "messages" in data:
                    sessions.append(data)
        except json.JSONDecodeError:
            # Try JSONL (one JSON object per line)
            try:
                with open(file_path) as f:
                    messages = []
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                msg = json.loads(line)
                                if isinstance(msg, dict):
                                    messages.append(msg)
                            except Exception:
                                pass
                    if messages:
                        sessions.append({"messages": messages})
            except Exception:
                pass
        except Exception:
            pass
    return sessions


def analyze_sessions(sessions: List[Dict[str, Any]]) -> WorkloadConfig:
        """Analyze session messages to extract workload parameters."""
   
        total_turns = 0
        total_retrievals = 0
        retrieval_overlap_count = 0
        total_tool_calls = 0
        tool_repeat_count = 0
        tool_keys_seen = set()
        total_dependencies = 0
        total_dependency_refs = 0
   
        # Track for overlap detection
        recent_docs_pool = []  # rolling window of recent doc content hashes
   
        # Track for tool repeat detection
        session_tool_calls = []
   
        for session in sessions:
            messages = session.get("messages", [])
            if not messages:
                continue
           
            # Count user turns (approximate)
            user_turns = sum(1 for m in messages if m.get("role") == "user")
            total_turns += user_turns
       
            # Analyze retrievals (RAG/documents in tool results)
            # In Hermes, retrieved docs often appear in tool results
            retrieved_docs = []
            for msg in messages:
                content = msg.get("content", "")
                role = msg.get("role", "")
           
                # Check for retrieved documents (common patterns)
                if role == "tool" and msg.get("name") in ("search", "web_search", "search_docs", "fetch_source", "web_extract", "web_search"):
                    retrieved_docs.append(content)
                elif role == "user" and ("retrieved" in str(content).lower() or "context:" in str(content).lower() or "search results" in str(content).lower()):
                    retrieved_docs.append(content)
       
            total_retrievals += len(retrieved_docs)
       
            # Check overlap in retrieved docs
            for doc in retrieved_docs:
                if isinstance(doc, str):
                    doc_hash = hash(" ".join(doc.lower().split()[:50]))  # First 50 words
                    if doc_hash in recent_docs_pool:
                        retrieval_overlap_count += 1
                    recent_docs_pool.append(doc_hash)
                    if len(recent_docs_pool) > 8:
                        recent_docs_pool.pop(0)
       
            # Analyze tool calls
            session_tool_calls = []
            for msg in messages:
                if msg.get("role") == "assistant" and msg.get("tool_calls"):
                    for tc in msg["tool_calls"]:
                        if isinstance(tc, dict):
                            fn = tc.get("function", {})
                            name = fn.get("name", "")
                            if name and _is_valid_tool_name(name):
                                session_tool_calls.append(name)
                                tool_keys_seen.add(name)
                elif msg.get("role") == "tool" and msg.get("name"):
                    # Also track tool names from tool messages
                    name = msg["name"]
                    if _is_valid_tool_name(name):
                        tool_keys_seen.add(name)
       
            total_tool_calls += len(session_tool_calls)
       
            # Count tool repeats within session
            tool_key_counts = Counter(session_tool_calls)
            for key, count in tool_key_counts.items():
                if count > 1:
                    tool_repeat_count += count - 1
       
            # Analyze dependencies (DEFINE/REF patterns or preferences)
            for msg in messages:
                content = msg.get("content", "")
                if isinstance(content, str):
                    # Look for DEFINE patterns
                    defines = re.findall(r"DEFINE:([A-Za-z0-9_\-]+)", content)
                    total_dependencies += len(defines)
               
                    # Look for REF patterns
                    refs = re.findall(r"REF:([A-Za-z0-9_\-]+)", content)
                    total_dependency_refs += len(refs)
               
                    # Also check for preference statements
                    pref_patterns = [
                        r"my preferred",
                        r"i prefer",
                        r"always use",
                        r"default to",
                    ]
                    for pat in pref_patterns:
                        if re.search(pat, content, re.IGNORECASE):
                            total_dependencies += 1
                            break
   
        if total_turns == 0:
            total_turns = 1  # Avoid division by zero
   
        # Calculate rates
        retrieval_per_turn = total_retrievals / total_turns if total_turns > 0 else 0
        retrieval_overlap_rate = retrieval_overlap_count / total_retrievals if total_retrievals > 0 else 0
        tool_call_rate = min(1.0, total_tool_calls / total_turns) if total_turns > 0 else 0
        tool_repeat_rate = tool_repeat_count / total_tool_calls if total_tool_calls > 0 else 0
        dependency_rate = total_dependencies / total_turns if total_turns > 0 else 0
        dependency_reference_rate = total_dependency_refs / total_dependencies if total_dependencies > 0 else 0
   
        return WorkloadConfig(
            name="Hermes production (measured)",
            retrieval_per_turn=round(retrieval_per_turn, 2),
            retrieval_overlap_rate=round(retrieval_overlap_rate, 2),
            tool_call_rate=round(tool_call_rate, 2),
            tool_repeat_rate=round(tool_repeat_rate, 2),
            tool_keys=sorted(tool_keys_seen) if tool_keys_seen else ["search", "web_fetch", "calculator"],
            dependency_rate=round(dependency_rate, 2),
            dependency_reference_rate=round(dependency_reference_rate, 2),
            overlap_window=8,
        )


def update_corpus_generator(config: WorkloadConfig, corpus_path: str) -> None:
    """Update the corpus_generator.py with measured workload parameters."""
    with open(corpus_path) as f:
        content = f.read()
    
    # Generate the new WORKLOAD_PRODUCTION config block
    tool_keys_str = "[" + ", ".join(f'"{k}"' for k in config.tool_keys) + "]"
    
    new_config = f'''WORKLOAD_PRODUCTION = WorkloadConfig(
    name="{config.name}",
    retrieval_per_turn={config.retrieval_per_turn},
    retrieval_overlap_rate={config.retrieval_overlap_rate},
    tool_call_rate={config.tool_call_rate},
    tool_repeat_rate={config.tool_repeat_rate},
    tool_keys={tool_keys_str},
    dependency_rate={config.dependency_rate},
    dependency_reference_rate={config.dependency_reference_rate},
    overlap_window={config.overlap_window},
)

ALL_WORKLOADS = [WORKLOAD_CHAT, WORKLOAD_RAG, WORKLOAD_TOOL_AGENT, WORKLOAD_PRODUCTION]'''
    
    # Replace from WORKLOAD_PRODUCTION (if exists) through ALL_WORKLOADS
    import re
    pattern = r'(WORKLOAD_PRODUCTION\s*=\s*WorkloadConfig\(.*?\n\)\s*\n\nALL_WORKLOADS\s*=\s*\[.*?\])'
    if re.search(pattern, content, re.DOTALL):
        content = re.sub(pattern, new_config, content, flags=re.DOTALL)
    else:
        # Add after WORKLOAD_TOOL_AGENT
        pattern2 = r'(WORKLOAD_TOOL_AGENT\s*=\s*WorkloadConfig\(.*?\n\))'
        replacement = r'\1\n\n' + new_config
        content = re.sub(pattern2, replacement, content, flags=re.DOTALL)
    
    with open(corpus_path, "w") as f:
        f.write(content)
    
    print(f"Updated {corpus_path} with measured workload parameters")


def main():
    parser = argparse.ArgumentParser(
        description="Extract workload parameters from Hermes session logs"
    )
    parser.add_argument(
        "--session-dir",
        default="~/.hermes/sessions",
        help="Directory containing session JSON files"
    )
    parser.add_argument(
        "--output",
        default="plugins/context_engine/prompt_pruner/_vendored_prompt_pruning/corpus_generator.py",
        help="Path to corpus_generator.py to update"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print measured parameters without updating file"
    )
    
    args = parser.parse_args()
    
    session_dir = os.path.expanduser(args.session_dir)
    if not os.path.exists(session_dir):
        print(f"Session directory not found: {session_dir}")
        sys.exit(1)
    
    print(f"Loading sessions from {session_dir}...")
    sessions = load_session_files(session_dir)
    print(f"Loaded {len(sessions)} sessions")
    
    if not sessions:
        print("No valid sessions found")
        sys.exit(1)
    
    config = analyze_sessions(sessions)
    
    print("\n=== Measured Workload Parameters ===")
    print(f"name:                    {config.name}")
    print(f"retrieval_per_turn:      {config.retrieval_per_turn:.2f}")
    print(f"retrieval_overlap_rate:  {config.retrieval_overlap_rate:.2f}")
    print(f"tool_call_rate:          {config.tool_call_rate:.2f}")
    print(f"tool_repeat_rate:        {config.tool_repeat_rate:.2f}")
    print(f"tool_keys:               {config.tool_keys}")
    print(f"dependency_rate:         {config.dependency_rate:.2f}")
    print(f"dependency_reference_rate: {config.dependency_reference_rate:.2f}")
    print(f"overlap_window:          {config.overlap_window}")
    
    if not args.dry_run:
        update_corpus_generator(config, args.output)
        print("\n✓ Updated corpus_generator.py with production-measured parameters")
    else:
        print("\nDry run - no changes made")


def extract_from_sessions(session_dir: str) -> WorkloadConfig:
    """Module entry point: extract workload config from session directory."""
    session_dir = os.path.expanduser(session_dir)
    sessions = load_session_files(session_dir)
    return analyze_sessions(sessions)


if __name__ == "__main__":
    main()