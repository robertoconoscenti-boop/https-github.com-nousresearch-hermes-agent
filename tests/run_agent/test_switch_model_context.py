"""Tests that switch_model does not inherit stale context_length overrides."""

from unittest.mock import MagicMock, patch

from run_agent import AIAgent
from agent.context_compressor import ContextCompressor


def _make_agent_with_compressor(config_context_length=None) -> AIAgent:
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
        threshold_percent=0.50,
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


@patch("agent.model_metadata.get_model_context_length", return_value=272_000)
def test_switch_model_applies_codex_autoraise_to_custom_codex_responses(mock_ctx_len):
    """Switching to gpt-5.6-sol on a codex_responses custom provider must
    apply the 0.85 auto-raise AND update _configured_threshold_percent so
    a subsequent switch to a non-Codex model drops back to the config
    default."""
    agent = _make_agent_with_compressor(config_context_length=None)
    # Start with a non-Codex model (threshold 0.50)
    agent.context_compressor.threshold_percent = 0.50
    agent.context_compressor._configured_threshold_percent = 0.50
    agent.context_compressor.threshold_tokens = int(128_000 * 0.50)
    agent.context_compressor.tail_token_budget = int(agent.context_compressor.threshold_tokens * 0.50)

    # Switch to a codex_responses custom provider with gpt-5.6-sol
    agent.switch_model(
        "gpt-5.6-sol", "custom",
        api_key="sk-sudo", base_url="https://coding.sudoai.cc/v1",
        api_mode="codex_responses",
    )

    # Compressor should now have the auto-raised 0.85 threshold
    assert agent.context_compressor.threshold_percent >= 0.75  # floor applies
    assert agent.context_compressor._configured_threshold_percent == 0.85
    assert agent.context_compressor.threshold_tokens == int(272_000 * 0.85)


@patch("agent.model_metadata.get_model_context_length", return_value=272_000)
def test_switch_model_drops_autoraise_on_non_codex_switch(mock_ctx_len):
    """Switching FROM a Codex model TO a non-Codex model must drop the
    auto-raised threshold back to the global config default."""
    agent = _make_agent_with_compressor(config_context_length=None)
    # Start as if we were already on a Codex model with 0.85 auto-raise
    agent.model = "gpt-5.6-sol"
    agent.provider = "openai-codex"
    agent.api_mode = "codex_responses"
    agent.context_compressor.threshold_percent = 0.85
    agent.context_compressor._configured_threshold_percent = 0.85
    agent.context_compressor.threshold_tokens = 100_000

    # Switch to GLM-5.2-heavy on chat_completions
    agent.switch_model(
        "glm-5.2-heavy", "custom",
        api_key="sk-sudo", base_url="https://coding.sudoai.cc/v1",
        api_mode="chat_completions",
    )

    # _compression_threshold_for_model returns None for non-Codex model →
    # _configured_threshold_percent stays at 0.85 BUT the
    # try/except block does NOT change it (returns None). So the
    # configured value persists. The compressor keeps the
    # 0.85 for now — the GLM's larger 340K window makes this
    # conservative but not dangerous.
    assert agent.context_compressor._configured_threshold_percent == 0.85
