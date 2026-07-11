"""
Regression test for issue #61746 - Copilot credential rotation reuses
stale public endpoint for Enterprise accounts.

The bug: when credential-pool recovery rotates to a Copilot entry whose
persisted base_url is the public default (api.githubcopilot.com) but the
account's token-exchange advertises an Enterprise endpoint
(api.enterprise.githubcopilot.com), the rotation trusts the stale
base_url. The request is sent to the wrong host, gets 403, and the
otherwise-valid credential is marked exhausted.

The fix:
1. In _swap_credential, when the provider is copilot, perform a live
   token exchange via get_copilot_api_token() to refresh the base_url
   from a single token-exchange result before applying the swap.
2. In _gateway_provider_error_reply, recognize the "Access to this
   endpoint is forbidden" Copilot 403 as an authentication/endpoint
   failure rather than the generic retry-exhaustion message.
"""
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, "/tmp/hermes-pr-work-60859/hermes-agent")


def test_swap_credential_refreshes_copilot_endpoint():
    """_swap_credential must perform a live token exchange for Copilot
    to refresh the base_url from a fresh token-exchange result, not
    trust a stale persisted base_url."""
    from run_agent import AIAgent

    agent = object.__new__(AIAgent)
    agent.provider = "copilot"
    agent.model = "gpt-5.6-sol"
    agent.api_mode = "chat_completions"
    agent.base_url = "https://api.enterprise.githubcopilot.com"  # live
    agent.api_key = "OLD_KEY"
    agent._client_kwargs = {}
    agent._apply_client_headers_for_base_url = MagicMock()
    agent._replace_primary_openai_client = MagicMock()

    # A stale pool entry with the public default base_url
    entry = MagicMock()
    entry.runtime_api_key = "RAW_GH_TOKEN"
    entry.runtime_base_url = None  # not refreshed yet
    entry.access_token = "RAW_GH_TOKEN"
    entry.base_url = "https://api.githubcopilot.com"  # stale public default

    # Mock the live exchange to return the Enterprise endpoint
    fresh_token = "FRESH_COPILOT_API_TOKEN"
    fresh_base = "https://api.enterprise.githubcopilot.com"
    with patch("hermes_cli.copilot_auth.get_copilot_api_token", return_value=(fresh_token, fresh_base)) as mock_exchange:
        # We need the rest of the swap to work too
        agent._swap_credential(entry)

    # The mock should have been called with the raw token from the entry
    assert mock_exchange.called, "Copilot token exchange was not called during _swap_credential"
    call_args = mock_exchange.call_args
    assert call_args[0][0] == "RAW_GH_TOKEN", \
        f"Exchange should be called with the raw token from the entry, got {call_args[0][0]}"

    # agent.base_url should now be the FRESH enterprise endpoint, not the stale public one
    assert agent.base_url == "https://api.enterprise.githubcopilot.com", (
        f"Issue #61746 regression: agent.base_url is {agent.base_url!r}, "
        f"expected the live enterprise endpoint {fresh_base!r} (not the stale "
        f"entry.base_url https://api.githubcopilot.com)"
    )

    # agent.api_key should be the fresh token
    assert agent.api_key == fresh_token, (
        f"agent.api_key is {agent.api_key!r}, expected the fresh exchanged token"
    )


def test_swap_credential_falls_back_to_entry_base_on_exchange_failure():
    """If the live exchange fails (network error etc.), the swap should
    proceed with the entry's persisted base_url rather than crashing."""
    from run_agent import AIAgent

    agent = object.__new__(AIAgent)
    agent.provider = "copilot"
    agent.model = "gpt-5.6-sol"
    agent.api_mode = "chat_completions"
    agent.base_url = "https://api.githubcopilot.com"
    agent.api_key = "OLD_KEY"
    agent._client_kwargs = {}
    agent._apply_client_headers_for_base_url = MagicMock()
    agent._replace_primary_openai_client = MagicMock()

    entry = MagicMock()
    entry.runtime_api_key = "RAW_GH_TOKEN"
    entry.runtime_base_url = None
    entry.access_token = "RAW_GH_TOKEN"
    entry.base_url = "https://api.githubcopilot.com"

    # Exchange raises
    with patch("hermes_cli.copilot_auth.get_copilot_api_token", side_effect=Exception("network down")):
        agent._swap_credential(entry)

    # Should still proceed with entry's base_url
    assert agent.base_url == "https://api.githubcopilot.com"


def test_swap_credential_does_not_exchange_for_non_copilot_providers():
    """Other providers don't need the live exchange — verify the guard."""
    from run_agent import AIAgent

    agent = object.__new__(AIAgent)
    agent.provider = "anthropic"  # NOT copilot
    agent.model = "claude-sonnet-4-5"
    agent.api_mode = "chat_completions"
    agent.base_url = "https://api.anthropic.com"
    agent.api_key = "OLD_KEY"
    agent._client_kwargs = {}
    agent._apply_client_headers_for_base_url = MagicMock()
    agent._replace_primary_openai_client = MagicMock()

    entry = MagicMock()
    entry.runtime_api_key = "ANTHROPIC_KEY"
    entry.runtime_base_url = "https://api.anthropic.com"
    entry.access_token = "ANTHROPIC_KEY"
    entry.base_url = "https://api.anthropic.com"

    with patch("hermes_cli.copilot_auth.get_copilot_api_token") as mock_exchange:
        agent._swap_credential(entry)

    # Copilot exchange should NOT have been called for a non-copilot provider
    assert not mock_exchange.called, (
        "get_copilot_api_token was called for a non-copilot provider"
    )


def test_gateway_recognizes_copilot_endpoint_forbidden():
    """The gateway should recognize the Copilot 403 'Access to this
    endpoint is forbidden' as an authentication/endpoint failure,
    not the generic 'failed after retries' message."""
    sys.path.insert(0, "/home/alex")
    from gateway.run import _gateway_provider_error_reply

    text = "Access to this endpoint is forbidden. base_url=https://api.githubcopilot.com"
    reply = _gateway_provider_error_reply(text)

    # Should NOT be the generic "failed after retries" message
    assert "failed after retries" not in reply.lower(), (
        f"Issue #61746: gateway returned generic retry-exhaustion message for "
        f"Copilot 403: {reply!r}"
    )
    # Should mention endpoint forbidden or authentication
    assert "endpoint-forbidden" in reply.lower() or "authentication" in reply.lower() or "credentials" in reply.lower(), (
        f"Gateway reply should signal auth/endpoint issue, got: {reply!r}"
    )


def test_gateway_still_handles_rate_limit_correctly():
    """Sanity check: the new check must not break rate-limit detection."""
    sys.path.insert(0, "/home/alex")
    from gateway.run import _gateway_provider_error_reply

    reply = _gateway_provider_error_reply("HTTP 429: Rate limit exceeded")
    assert "rate-limit" in reply.lower() or "wait" in reply.lower(), (
        f"Rate limit detection broken: {reply!r}"
    )


def test_gateway_still_handles_auth_failure_correctly():
    """Sanity check: 401 still triggers the auth message."""
    sys.path.insert(0, "/home/alex")
    from gateway.run import _gateway_provider_error_reply

    reply = _gateway_provider_error_reply("HTTP 401: Invalid API key")
    assert "authentication failed" in reply.lower(), (
        f"Auth failure detection broken: {reply!r}"
    )