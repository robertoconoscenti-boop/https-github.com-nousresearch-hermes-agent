"""Tests that switch_model does not inherit stale context_length overrides."""

from unittest.mock import MagicMock, patch

import pytest

from run_agent import AIAgent
from agent.context_compressor import ContextCompressor


def _make_agent_with_compressor(
    config_context_length=None, global_threshold=0.50,
) -> AIAgent:
    """Build a minimal AIAgent with a context_compressor, skipping __init__."""
    agent = AIAgent.__new__(AIAgent)

    # Primary model settings
    agent.model = "primary-model"
    agent.provider = "openrouter"
    agent.base_url = "https://openrouter.ai/api/v1"
    agent.api_key = "sk-primary"
    agent.api_mode = "chat_completions"
    agent.client = MagicMock()
    agent.quiet_mode = True

    # Store the initial config_context_length override used at agent construction.
    agent._config_context_length = config_context_length

    # Context compressor with primary model values
    compressor = ContextCompressor(
        model="primary-model",
        threshold_percent=global_threshold,
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-primary",
        provider="openrouter",
        quiet_mode=True,
        config_context_length=config_context_length,
    )
    agent.context_compressor = compressor

    # For switch_model
    agent._primary_runtime = {}

    return agent


@patch("agent.model_metadata.get_model_context_length", return_value=131_072)
def test_switch_model_clears_previous_config_context_length(mock_ctx_len):
    """Switching models must not reuse the previous model.context_length override."""
    agent = _make_agent_with_compressor(config_context_length=32_768)

    assert agent.context_compressor.model == "primary-model"
    assert agent.context_compressor.context_length == 32_768  # From config override

    # Switch model
    agent.switch_model("new-model", "openrouter", api_key="sk-new", base_url="https://openrouter.ai/api/v1")

    # Verify the old config override is not passed to the new model.
    mock_ctx_len.assert_called_once()
    call_kwargs = mock_ctx_len.call_args.kwargs
    assert call_kwargs.get("config_context_length") is None

    # Verify compressor was updated from the newly resolved model metadata.
    assert agent.context_compressor.model == "new-model"
    assert agent.context_compressor.context_length == 131_072


def test_switch_model_without_config_context_length():
    """When switching models without config override, config_context_length should be None."""
    agent = _make_agent_with_compressor(config_context_length=None)

    with patch("agent.model_metadata.get_model_context_length", return_value=128_000) as mock_ctx_len:
        # Switch model
        agent.switch_model("new-model", "openrouter", api_key="sk-new", base_url="https://openrouter.ai/api/v1")

        # Verify get_model_context_length was called with None
        mock_ctx_len.assert_called_once()
        call_kwargs = mock_ctx_len.call_args.kwargs
        assert call_kwargs.get("config_context_length") is None


@pytest.mark.parametrize("codex_context_length", [272_000, 372_000])
@patch("agent.model_metadata.get_model_context_length")
def test_switch_model_threshold_round_trip(mock_ctx_len, codex_context_length):
    """A known bounded custom Codex route raises, then GLM restores global."""
    mock_ctx_len.side_effect = [codex_context_length, 340_000]
    # Deliberately omit the new agent attributes: direct callers that construct
    # a bare agent must capture the compressor's configured 0.75 on first use.
    agent = _make_agent_with_compressor(
        config_context_length=None, global_threshold=0.75,
    )

    agent.switch_model(
        "gpt-5.6-sol",
        "custom",
        api_key="sk-sudo",
        base_url="https://coding.sudoai.cc/v1",
        api_mode="codex_responses",
    )

    assert agent._compression_global_threshold == 0.75
    assert agent.context_compressor._configured_threshold_percent == 0.85
    assert agent.context_compressor.threshold_percent == 0.85
    assert agent.context_compressor.threshold_tokens == int(codex_context_length * 0.85)

    agent.switch_model(
        "glm-5.2-heavy",
        "custom",
        api_key="sk-sudo",
        base_url="https://coding.sudoai.cc/v1",
        api_mode="chat_completions",
    )

    assert agent.context_compressor.context_length == 340_000
    assert agent.context_compressor._configured_threshold_percent == 0.75
    assert agent.context_compressor.threshold_percent == 0.75
    assert agent.context_compressor.threshold_tokens == int(340_000 * 0.75)
    assert mock_ctx_len.call_count == 2


@pytest.mark.parametrize("codex_context_length", [272_000, 372_000])
@patch("agent.model_metadata.get_model_context_length")
def test_switch_model_codex_autoraise_respects_opt_out(mock_ctx_len, codex_context_length):
    mock_ctx_len.return_value = codex_context_length
    agent = _make_agent_with_compressor(
        config_context_length=None, global_threshold=0.75,
    )
    agent._compression_global_threshold = 0.75
    agent._codex_gpt55_autoraise = False

    agent.switch_model(
        "gpt-5.6-sol",
        "custom",
        api_key="sk-sudo",
        base_url="https://coding.sudoai.cc/v1",
        api_mode="codex_responses",
    )

    assert agent.context_compressor._configured_threshold_percent == 0.75
    assert agent.context_compressor.threshold_percent == 0.75
    assert agent.context_compressor.threshold_tokens == int(codex_context_length * 0.75)
    mock_ctx_len.assert_called_once()
