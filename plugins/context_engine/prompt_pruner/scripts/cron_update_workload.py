#!/usr/bin/env python3
"""
Cron job script to periodically extract workload parameters from real session logs
and update the corpus generator with production-measured values.

This implements the repo's recommendation:
"Workload parameters are illustrative, not measured from production telemetry.
They were fixed based on plausible production characteristics before any benchmark
was run. Regenerating them from real usage logs is the natural next step if you
have that data."

Run via: hermes cron create "0 3 * * 0" --name "prompt_pruner_workload_update" \
  --script "plugins/context_engine/prompt_pruner/scripts/cron_update_workload.py"
"""

from __future__ import annotations

import os
import sys
import logging

# Setup path for running as cron script
sys.path.insert(0, os.path.expanduser("~/.hermes/hermes-agent"))

from plugins.context_engine.prompt_pruner.scripts.extract_workload_params import (
    extract_from_sessions,
    update_corpus_generator,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def main():
    """Entry point for cron job."""
    session_dir = os.path.expanduser("~/.hermes/sessions")
    corpus_path = os.path.expanduser(
        "~/.hermes/hermes-agent/plugins/context_engine/prompt_pruner/_vendored_prompt_pruning/corpus_generator.py"
    )
    
    if not os.path.exists(session_dir):
        logger.warning(f"Session directory not found: {session_dir}")
        return
    
    logger.info(f"Loading sessions from {session_dir}")
    try:
        config = extract_from_sessions(session_dir)
        logger.info(f"Measured parameters: {config}")
        
        update_corpus_generator(config, corpus_path)
        logger.info("Successfully updated corpus_generator.py with measured parameters")
        
    except Exception as e:
        logger.error(f"Failed to update workload parameters: {e}")
        raise


if __name__ == "__main__":
    main()