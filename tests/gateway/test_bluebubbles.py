"""Tests for the BlueBubbles iMessage gateway adapter."""
import asyncio
import json

import pytest

from gateway.config import Platform, PlatformConfig
from gateway.platforms.base import MessageEvent


_BLUEBUBBLES_ENV_VARS = (
    "BLUEBUBBLES_ALLOWED_USERS",
    "BLUEBUBBLES_ALLOW_ALL_USERS",
    "BLUEBUBBLES_API_URL",
    "BLUEBUBBLES_AUTO_REACT",
    "BLUEBUBBLES_AUTO_REACT_TYPE",
    "BLUEBUBBLES_HOME_CHANNEL",
    "BLUEBUBBLES_HOME_CHANNEL_NAME",
    "BLUEBUBBLES_MENTION_PATTERNS",
    "BLUEBUBBLES_PASSWORD",
    "BLUEBUBBLES_PUBLIC_URL",
    "BLUEBUBBLES_REQUIRE_MENTION",
    "BLUEBUBBLES_SEND_READ_RECEIPTS",
    "BLUEBUBBLES_SERVER_URL",
    "BLUEBUBBLES_TYPING_INDICATORS",
    "BLUEBUBBLES_WEBHOOK_EVENTS",
    "BLUEBUBBLES_WEBHOOK_HOST",
    "BLUEBUBBLES_WEBHOOK_PATH",
    "BLUEBUBBLES_WEBHOOK_PORT",
    "BLUEBUBBLES_WEBHOOK_URL",
)


@pytest.fixture(autouse=True)
def clean_bluebubbles_env(monkeypatch):
    """Keep developer machine BlueBubbles settings from leaking into tests."""
    for name in _BLUEBUBBLES_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def _make_adapter(monkeypatch, **extra):
    monkeypatch.setenv("BLUEBUBBLES_SERVER_URL", "http://localhost:1234")
    monkeypatch.setenv("BLUEBUBBLES_PASSWORD", "secret")
    from gateway.platforms.bluebubbles import BlueBubblesAdapter

    cfg = PlatformConfig(
        enabled=True,
        extra={
            "server_url": "http://localhost:1234",
            "password": "secret",
            **extra,
        },
    )
    return BlueBubblesAdapter(cfg)


class TestBlueBubblesConfigLoading:
    def test_apply_env_overrides_bluebubbles(self, monkeypatch):
        monkeypatch.setenv("BLUEBUBBLES_SERVER_URL", "http://localhost:1234")
        monkeypatch.setenv("BLUEBUBBLES_PASSWORD", "secret")
        monkeypatch.setenv("BLUEBUBBLES_WEBHOOK_PORT", "9999")
        monkeypatch.setenv("BLUEBUBBLES_REQUIRE_MENTION", "true")
        monkeypatch.setenv("BLUEBUBBLES_MENTION_PATTERNS", r'["(?i)^amos\\b"]')
        from gateway.config import GatewayConfig, _apply_env_overrides

        config = GatewayConfig()
        _apply_env_overrides(config)
        assert Platform.BLUEBUBBLES in config.platforms
        bc = config.platforms[Platform.BLUEBUBBLES]
        assert bc.enabled is True
        assert bc.extra["server_url"] == "http://localhost:1234"
        assert bc.extra["password"] == "secret"
        assert bc.extra["webhook_port"] == 9999
        assert bc.extra["require_mention"] is True
        assert bc.extra["mention_patterns"] == ["(?i)^amos\\b"]

    def test_home_channel_set_from_env(self, monkeypatch):
        monkeypatch.setenv("BLUEBUBBLES_SERVER_URL", "http://localhost:1234")
        monkeypatch.setenv("BLUEBUBBLES_PASSWORD", "secret")
        monkeypatch.setenv("BLUEBUBBLES_HOME_CHANNEL", "user@example.com")
        from gateway.config import GatewayConfig, _apply_env_overrides

        config = GatewayConfig()
        _apply_env_overrides(config)
        hc = config.platforms[Platform.BLUEBUBBLES].home_channel
        assert hc is not None
        assert hc.chat_id == "user@example.com"

    @pytest.mark.parametrize(
        "config_block",
        [
            """
bluebubbles:
  enabled: true
  auto_react: false
  auto_react_type: loved
  send_read_receipts: false
  split_paragraph_replies: true
  typing_indicators: true
  webhook_events:
    - new-message
    - updated-message
  webhook_host: 0.0.0.0
  webhook_path: custom-bluebubbles-hook
  webhook_port: 9876
""".strip(),
            """
platforms:
  bluebubbles:
    enabled: true
    auto_react: false
    auto_react_type: loved
    send_read_receipts: false
    split_paragraph_replies: true
    typing_indicators: true
    webhook_events:
      - new-message
      - updated-message
    webhook_host: 0.0.0.0
    webhook_path: custom-bluebubbles-hook
    webhook_port: 9876
""".strip(),
            """
gateway:
  platforms:
    bluebubbles:
      enabled: true
      auto_react: false
      auto_react_type: loved
      send_read_receipts: false
      split_paragraph_replies: true
      typing_indicators: true
      webhook_events:
        - new-message
        - updated-message
      webhook_host: 0.0.0.0
      webhook_path: custom-bluebubbles-hook
      webhook_port: 9876
""".strip(),
        ],
    )
    def test_yaml_bluebubbles_options_bridge_to_platform_extra(self, monkeypatch, tmp_path, config_block):
        monkeypatch.setenv("HERMES_HOME", str(tmp_path))
        monkeypatch.setenv("BLUEBUBBLES_SERVER_URL", "http://localhost:1234")
        monkeypatch.setenv("BLUEBUBBLES_PASSWORD", "secret")
        (tmp_path / "config.yaml").write_text(config_block)
        from gateway.config import load_gateway_config

        config = load_gateway_config()
        extra = config.platforms[Platform.BLUEBUBBLES].extra
        assert extra["auto_react"] is False
        assert extra["auto_react_type"] == "loved"
        assert extra["send_read_receipts"] is False
        assert extra["split_paragraph_replies"] is True
        assert extra["typing_indicators"] is True
        assert extra["webhook_events"] == ["new-message", "updated-message"]
        assert extra["webhook_host"] == "0.0.0.0"
        assert extra["webhook_path"] == "custom-bluebubbles-hook"
        assert extra["webhook_port"] == 9876

    def test_not_connected_without_password(self, monkeypatch):
        monkeypatch.setenv("BLUEBUBBLES_SERVER_URL", "http://localhost:1234")
        monkeypatch.delenv("BLUEBUBBLES_PASSWORD", raising=False)
        from gateway.config import GatewayConfig, _apply_env_overrides

        config = GatewayConfig()
        _apply_env_overrides(config)
        assert Platform.BLUEBUBBLES not in config.get_connected_platforms()


class TestBlueBubblesHelpers:
    def test_check_requirements(self, monkeypatch):
        monkeypatch.setenv("BLUEBUBBLES_SERVER_URL", "http://localhost:1234")
        monkeypatch.setenv("BLUEBUBBLES_PASSWORD", "secret")
        from gateway.platforms.bluebubbles import check_bluebubbles_requirements

        assert check_bluebubbles_requirements() is True

    def test_supports_message_editing_is_false(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        assert adapter.SUPPORTS_MESSAGE_EDITING is False

    def test_truncate_message_omits_pagination_suffixes(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        chunks = adapter.truncate_message("abcdefghij", max_length=6)
        assert len(chunks) > 1
        assert "".join(chunks) == "abcdefghij"
        assert all("(" not in chunk for chunk in chunks)

    @pytest.mark.asyncio
    async def test_send_keeps_paragraphs_in_single_bubble_by_default(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        sent = []

        async def fake_resolve_chat_guid(chat_id):
            return "iMessage;-;user@example.com"

        async def fake_api_post(path, payload):
            sent.append(payload["message"])
            return {"data": {"guid": f"msg-{len(sent)}"}}

        monkeypatch.setattr(adapter, "_resolve_chat_guid", fake_resolve_chat_guid)
        monkeypatch.setattr(adapter, "_api_post", fake_api_post)

        result = await adapter.send("user@example.com", "first thought\n\nsecond thought")

        assert result.success is True
        assert sent == ["first thought\n\nsecond thought"]

    @pytest.mark.asyncio
    async def test_send_can_split_paragraphs_when_configured(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, split_paragraph_replies=True)
        sent = []

        async def fake_resolve_chat_guid(chat_id):
            return "iMessage;-;user@example.com"

        async def fake_api_post(path, payload):
            sent.append(payload["message"])
            return {"data": {"guid": f"msg-{len(sent)}"}}

        monkeypatch.setattr(adapter, "_resolve_chat_guid", fake_resolve_chat_guid)
        monkeypatch.setattr(adapter, "_api_post", fake_api_post)

        result = await adapter.send("user@example.com", "first thought\n\nsecond thought")

        assert result.success is True
        assert sent == ["first thought", "second thought"]

    def test_format_message_strips_markdown(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        assert adapter.format_message("**Hello** `world`") == "Hello world"

    def test_format_message_preserves_underscores_in_identifiers(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        text = "Use /api_v2 with FEATURE_FLAG_NAME and config_file.json"
        assert adapter.format_message(text) == text

    def test_strip_markdown_headers(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        assert adapter.format_message("## Heading\ntext") == "Heading\ntext"

    def test_strip_markdown_links(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        assert adapter.format_message("[click here](http://example.com)") == "click here"

    def test_init_normalizes_webhook_path(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_path="bluebubbles-webhook")
        assert adapter.webhook_path == "/bluebubbles-webhook"

    def test_init_preserves_leading_slash(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_path="/my-hook")
        assert adapter.webhook_path == "/my-hook"

    def test_server_url_normalized(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, server_url="http://localhost:1234/")
        assert adapter.server_url == "http://localhost:1234"

    def test_server_url_adds_scheme(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, server_url="localhost:1234")
        assert adapter.server_url == "http://localhost:1234"

    def test_default_mention_patterns_match_hermes_variants(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, require_mention=True)

        assert adapter.require_mention is True
        assert adapter._message_matches_mention_patterns("Hermes, summarize this")
        assert adapter._message_matches_mention_patterns("@Hermes agent help")
        assert not adapter._message_matches_mention_patterns("casual family chatter")
        assert not adapter._message_matches_mention_patterns("antihermes should not match")

    def test_custom_mention_patterns_override_defaults(self, monkeypatch):
        adapter = _make_adapter(
            monkeypatch,
            require_mention=True,
            mention_patterns=[r"(?<![\w@])@?amos\b[,:\-]?"],
        )

        assert adapter._message_matches_mention_patterns("Amos what is next?")
        assert not adapter._message_matches_mention_patterns("Hermes what is next?")

    def test_clean_mention_text_strips_leading_wake_word(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, require_mention=True)

        assert adapter._clean_mention_text("Hermes, summarize this") == "summarize this"
        assert adapter._clean_mention_text("Hermes agent: summarize this") == "summarize this"
        assert adapter._clean_mention_text("please ask Hermes about this") == "please ask Hermes about this"

    def test_webhook_events_default_to_new_and_updated_message(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        assert adapter.webhook_events == ["new-message", "updated-message"]

    def test_typing_indicators_default_on(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        assert adapter.typing_indicators is True

    def test_send_read_receipts_parses_quoted_false(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, send_read_receipts="false")
        assert adapter.send_read_receipts is False

    def test_auto_react_default_on_without_delayed_ack(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        assert adapter.auto_react is True
        assert adapter.auto_react_type == "like"
        assert adapter.split_paragraph_replies is False
        assert not hasattr(adapter, "delayed_ack")
        assert not hasattr(adapter, "delayed_ack_text")
        assert not hasattr(adapter, "_delayed_ack_tasks")

    def test_webhook_events_config_parses_comma_list(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_events="new-message,updated-message")
        assert adapter.webhook_events == ["new-message", "updated-message"]

    def test_behavior_env_vars_do_not_override_config_defaults(self, monkeypatch):
        monkeypatch.setenv("BLUEBUBBLES_AUTO_REACT", "false")
        monkeypatch.setenv("BLUEBUBBLES_AUTO_REACT_TYPE", "loved")
        monkeypatch.setenv("BLUEBUBBLES_TYPING_INDICATORS", "true")
        monkeypatch.setenv("BLUEBUBBLES_WEBHOOK_EVENTS", "message")

        adapter = _make_adapter(monkeypatch)

        assert adapter.auto_react is True
        assert adapter.auto_react_type == "like"
        assert adapter.typing_indicators is True
        assert adapter.webhook_events == ["new-message", "updated-message"]

    def test_dedup_key_prefers_message_guid_and_text_hash(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        payload = {"type": "new-message", "data": {"guid": "msg-1", "text": "hello"}}
        record = adapter._extract_payload_record(payload) or {}
        first = adapter._message_dedup_key(payload, record, "hello")
        second = adapter._message_dedup_key(payload, record, "hello again")
        assert first.startswith("guid:msg-1:")
        assert first != second

    @pytest.mark.asyncio
    async def test_send_typing_posts_by_default(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        adapter._private_api_enabled = True
        adapter._helper_connected = True
        posts = []

        class Client:
            async def post(self, *args, **kwargs):
                posts.append((args, kwargs))

        adapter.client = Client()

        async def fake_resolve_chat_guid(chat_id):
            return "iMessage;-;user@example.com"

        monkeypatch.setattr(adapter, "_resolve_chat_guid", fake_resolve_chat_guid)

        await adapter.send_typing("user@example.com")

        assert len(posts) == 1
        assert posts[0][0][0].endswith("/api/v1/chat/iMessage%3B-%3Buser%40example.com/typing?password=secret")

        await adapter.stop_typing("user@example.com")

    @pytest.mark.asyncio
    async def test_typing_refreshes_until_stopped(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, typing_refresh_interval=1)
        adapter.typing_refresh_interval = 0.01
        adapter._private_api_enabled = True
        adapter._helper_connected = True
        posts = []
        deletes = []

        class Client:
            async def post(self, *args, **kwargs):
                posts.append((args, kwargs))

            async def delete(self, *args, **kwargs):
                deletes.append((args, kwargs))

        adapter.client = Client()

        async def fake_resolve_chat_guid(chat_id):
            return "iMessage;-;user@example.com"

        monkeypatch.setattr(adapter, "_resolve_chat_guid", fake_resolve_chat_guid)

        await adapter.send_typing("user@example.com")
        await asyncio.sleep(0.035)
        await adapter.stop_typing("user@example.com")
        posts_after_stop = len(posts)
        await asyncio.sleep(0.025)

        assert posts_after_stop >= 3
        assert len(posts) == posts_after_stop
        assert len(deletes) == 1
        assert adapter._typing_refresh_tasks == {}

    @pytest.mark.asyncio
    async def test_send_typing_noops_when_configured_off(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, typing_indicators=False)
        adapter._private_api_enabled = True
        adapter._helper_connected = True
        posts = []

        class Client:
            async def post(self, *args, **kwargs):
                posts.append((args, kwargs))

        adapter.client = Client()
        monkeypatch.setattr(adapter, "_resolve_chat_guid", lambda chat_id: "iMessage;-;user@example.com")

        await adapter.send_typing("user@example.com")

        assert posts == []

    @pytest.mark.asyncio
    async def test_processing_start_reacts_without_sending_ack_message(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        source = adapter.build_source(chat_id="iMessage;-;user@example.com", user_id="user@example.com")
        event = MessageEvent(text="hello", source=source, message_id="msg-1")
        reactions = []
        sent = []

        async def fake_reaction(chat_id, message_id, reaction):
            reactions.append((chat_id, message_id, reaction))
            return True

        async def fake_send(chat_id, content, reply_to=None, metadata=None):
            sent.append((chat_id, content, reply_to))

        monkeypatch.setattr(adapter, "_send_reaction", fake_reaction)
        monkeypatch.setattr(adapter, "send", fake_send)

        await adapter.on_processing_start(event)

        assert reactions == [("iMessage;-;user@example.com", "msg-1", "like")]
        assert sent == []

    @pytest.mark.asyncio
    async def test_webhook_listener_port_conflict_enters_outbound_only_mode(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        cleaned = []

        class Router:
            def add_get(self, *args, **kwargs):
                pass

            def add_post(self, *args, **kwargs):
                pass

        class App:
            def __init__(self, **kwargs):
                self.router = Router()

        class Runner:
            def __init__(self, app, **kwargs):
                self.app = app

            async def setup(self):
                pass

            async def cleanup(self):
                cleaned.append(True)

        class Site:
            def __init__(self, runner, host, port):
                pass

            async def start(self):
                raise OSError(98, "address already in use")

        class Web:
            Application = App
            AppRunner = Runner
            TCPSite = Site

            @staticmethod
            def Response(text=""):
                return text

        started = await adapter._start_webhook_listener(Web)

        assert started is False
        assert adapter._runner is None
        assert cleaned == [True]

    @pytest.mark.asyncio
    async def test_connect_skips_webhook_registration_when_listener_is_busy(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        registered = []
        unregistered = []

        async def fake_api_get(path):
            if path == "/api/v1/server/info":
                return {"data": {"private_api": True, "helper_connected": True}}
            return {"status": 200}

        async def fake_start_listener(web):
            return False

        async def fake_register():
            registered.append(True)
            return True

        async def fake_unregister():
            unregistered.append(True)
            return True

        monkeypatch.setattr(adapter, "_api_get", fake_api_get)
        monkeypatch.setattr(adapter, "_start_webhook_listener", fake_start_listener)
        monkeypatch.setattr(adapter, "_register_webhook", fake_register)
        monkeypatch.setattr(adapter, "_unregister_webhook", fake_unregister)

        ok = await adapter.connect()
        try:
            assert ok is True
            assert adapter.is_connected is True
            assert adapter._owns_webhook_listener is False
            assert registered == []
        finally:
            await adapter.disconnect()
        assert unregistered == []


class _FakeBlueBubblesRequest:
    def __init__(self, payload, password="secret"):
        self.query = {"password": password}
        self.headers = {}
        self._body = json.dumps(payload).encode("utf-8")

    async def read(self):
        return self._body


class TestBlueBubblesMentionGating:
    @pytest.mark.asyncio
    async def test_group_message_without_mention_is_acknowledged_and_skipped(self, monkeypatch):
        adapter = _make_adapter(
            monkeypatch,
            require_mention=True,
            send_read_receipts=False,
        )
        handled = []

        async def fake_handle_message(event):
            handled.append(event)

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        response = await adapter._handle_webhook(_FakeBlueBubblesRequest({
            "type": "new-message",
            "data": {
                "guid": "msg-1",
                "text": "casual family chatter",
                "handle": {"address": "+15555550100"},
                "isFromMe": False,
                "isGroup": True,
                "chats": [{"guid": "iMessage;+;group-chat"}],
            },
        }))
        await asyncio.sleep(0)

        assert response.status == 200
        assert handled == []

    @pytest.mark.asyncio
    async def test_group_message_with_default_mention_is_dispatched_cleaned(self, monkeypatch):
        adapter = _make_adapter(
            monkeypatch,
            require_mention=True,
            send_read_receipts=False,
        )
        handled = []

        async def fake_handle_message(event):
            handled.append(event)

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        response = await adapter._handle_webhook(_FakeBlueBubblesRequest({
            "type": "new-message",
            "data": {
                "guid": "msg-2",
                "text": "Hermes, summarize this",
                "handle": {"address": "+15555550100"},
                "isFromMe": False,
                "isGroup": True,
                "chats": [{"guid": "iMessage;+;group-chat"}],
            },
        }))
        await asyncio.sleep(0)

        assert response.status == 200
        assert [event.text for event in handled] == ["summarize this"]

    @pytest.mark.asyncio
    async def test_dm_message_does_not_require_mention(self, monkeypatch):
        adapter = _make_adapter(
            monkeypatch,
            require_mention=True,
            send_read_receipts=False,
        )
        handled = []

        async def fake_handle_message(event):
            handled.append(event)

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        response = await adapter._handle_webhook(_FakeBlueBubblesRequest({
            "type": "new-message",
            "data": {
                "guid": "msg-3",
                "text": "hello from a dm",
                "handle": {"address": "user@example.com"},
                "isFromMe": False,
                "chatGuid": "iMessage;-;user@example.com",
                "chatIdentifier": "user@example.com",
            },
        }))
        await asyncio.sleep(0)

        assert response.status == 200
        assert [event.text for event in handled] == ["hello from a dm"]


class TestBlueBubblesWebhookHandling:
    @pytest.mark.asyncio
    async def test_updated_message_status_only_is_acknowledged_but_not_processed(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, send_read_receipts=False)
        handled = []

        async def fake_handle_message(event):
            handled.append(event)

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        payload = {
            "type": "updated-message",
            "data": {
                "guid": "msg-1",
                "text": "hello",
                "handle": {"address": "user@example.com"},
                "isFromMe": False,
                "chats": [{"guid": "iMessage;-;user@example.com"}],
            },
        }

        response = await adapter._handle_webhook(_FakeBlueBubblesRequest(payload))
        await asyncio.sleep(0)

        assert response.text == "ok"
        assert handled == []

    @pytest.mark.asyncio
    async def test_updated_message_edit_is_processed_once(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, send_read_receipts=False)
        handled = []

        async def fake_handle_message(event):
            handled.append(event.text)

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        payload = {
            "type": "updated-message",
            "data": {
                "guid": "msg-edit-1",
                "text": "hello edited",
                "dateEdited": 123,
                "handle": {"address": "user@example.com"},
                "isFromMe": False,
                "chats": [{"guid": "iMessage;-;user@example.com"}],
            },
        }

        response = await adapter._handle_webhook(_FakeBlueBubblesRequest(payload))
        await asyncio.sleep(0)

        assert response.text == "ok"
        assert handled == ["hello edited"]

    @pytest.mark.asyncio
    async def test_updated_message_retraction_is_acknowledged_but_not_processed(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, send_read_receipts=False)
        handled = []

        async def fake_handle_message(event):
            handled.append(event)

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        payload = {
            "type": "updated-message",
            "data": {
                "guid": "msg-retracted-1",
                "text": "deleted text",
                "dateRetracted": 123,
                "handle": {"address": "user@example.com"},
                "isFromMe": False,
                "chats": [{"guid": "iMessage;-;user@example.com"}],
            },
        }

        response = await adapter._handle_webhook(_FakeBlueBubblesRequest(payload))
        await asyncio.sleep(0)

        assert response.text == "ok"
        assert handled == []

    @pytest.mark.asyncio
    async def test_legacy_message_event_is_processed_for_existing_webhooks(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_events=["new-message"], send_read_receipts=False)
        handled = []

        async def fake_handle_message(event):
            handled.append(event.text)

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        payload = {
            "type": "message",
            "data": {
                "guid": "legacy-msg-1",
                "text": "legacy hello",
                "handle": {"address": "user@example.com"},
                "isFromMe": False,
                "chats": [{"guid": "iMessage;-;user@example.com"}],
            },
        }

        response = await adapter._handle_webhook(_FakeBlueBubblesRequest(payload))
        await asyncio.sleep(0)

        assert response.text == "ok"
        assert handled == ["legacy hello"]

    @pytest.mark.asyncio
    async def test_distinct_attachment_only_messages_are_not_content_deduped(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, send_read_receipts=False)
        handled = []

        async def fake_handle_message(event):
            handled.append((event.message_id, event.media_urls))

        async def fake_download_attachment(att_guid, attachment):
            return f"/tmp/{att_guid}.jpg"

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        monkeypatch.setattr(adapter, "_download_attachment", fake_download_attachment)

        def payload(message_guid, attachment_guid):
            return {
                "type": "new-message",
                "data": {
                    "guid": message_guid,
                    "text": "",
                    "handle": {"address": "user@example.com"},
                    "isFromMe": False,
                    "chatIdentifier": "user@example.com",
                    "attachments": [
                        {"guid": attachment_guid, "mimeType": "image/jpeg"}
                    ],
                },
            }

        first = await adapter._handle_webhook(_FakeBlueBubblesRequest(payload("msg-photo-1", "att-1")))
        second = await adapter._handle_webhook(_FakeBlueBubblesRequest(payload("msg-photo-2", "att-2")))
        await asyncio.sleep(0)

        assert first.text == "ok"
        assert second.text == "ok"
        assert handled == [
            ("msg-photo-1", ["/tmp/att-1.jpg"]),
            ("msg-photo-2", ["/tmp/att-2.jpg"]),
        ]

    @pytest.mark.asyncio
    async def test_duplicate_attachment_webhook_variant_is_content_deduped(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, send_read_receipts=False)
        handled = []
        downloaded = []

        async def fake_handle_message(event):
            handled.append((event.message_id, event.media_urls))

        async def fake_download_attachment(att_guid, attachment):
            downloaded.append(att_guid)
            return f"/tmp/{att_guid}.jpg"

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        monkeypatch.setattr(adapter, "_download_attachment", fake_download_attachment)
        first_payload = {
            "type": "new-message",
            "data": {
                "guid": "msg-photo-a",
                "text": "",
                "handle": {"address": "+155****4567"},
                "isFromMe": False,
                "chats": [{"guid": "any;-;+155****4567", "chatIdentifier": "+155****4567"}],
                "attachments": [{"guid": "att-same", "mimeType": "image/jpeg"}],
            },
        }
        second_payload = {
            "type": "new-message",
            "data": {
                "guid": "msg-photo-b",
                "text": "",
                "handle": {"address": "+155****4567"},
                "isFromMe": False,
                "chatIdentifier": "+155****4567",
                "attachments": [{"guid": "att-same", "mimeType": "image/jpeg"}],
            },
        }

        await adapter._handle_webhook(_FakeBlueBubblesRequest(first_payload))
        await adapter._handle_webhook(_FakeBlueBubblesRequest(second_payload))
        await asyncio.sleep(0)

        assert handled == [("msg-photo-a", ["/tmp/att-same.jpg"])]
        assert downloaded == ["att-same"]

    @pytest.mark.asyncio
    async def test_exact_attachment_replay_is_deduped_before_download(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, send_read_receipts=False)
        handled = []
        downloaded = []

        async def fake_handle_message(event):
            handled.append(event.message_id)

        async def fake_download_attachment(att_guid, attachment):
            downloaded.append(att_guid)
            return f"/tmp/{att_guid}.jpg"

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        monkeypatch.setattr(adapter, "_download_attachment", fake_download_attachment)
        payload = {
            "type": "new-message",
            "data": {
                "guid": "msg-photo-replay",
                "text": "",
                "handle": {"address": "user@example.com"},
                "isFromMe": False,
                "chatIdentifier": "user@example.com",
                "attachments": [{"guid": "att-replay", "mimeType": "image/jpeg"}],
            },
        }

        await adapter._handle_webhook(_FakeBlueBubblesRequest(payload))
        await adapter._handle_webhook(_FakeBlueBubblesRequest(payload))
        await asyncio.sleep(0)

        assert handled == ["msg-photo-replay"]
        assert downloaded == ["att-replay"]

    @pytest.mark.asyncio
    async def test_duplicate_guid_and_text_only_processes_once(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_events=["new-message", "updated-message"], send_read_receipts=False)
        handled = []

        async def fake_handle_message(event):
            handled.append(event.text)

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        payload = {
            "type": "new-message",
            "data": {
                "guid": "msg-2",
                "text": "hello",
                "handle": {"address": "user@example.com"},
                "isFromMe": False,
                "chats": [{"guid": "iMessage;-;user@example.com"}],
            },
        }

        first = await adapter._handle_webhook(_FakeBlueBubblesRequest(payload))
        second = await adapter._handle_webhook(_FakeBlueBubblesRequest(payload))
        await asyncio.sleep(0)

        assert first.text == "ok"
        assert second.text == "ok"
        assert handled == ["hello"]

    @pytest.mark.asyncio
    async def test_duplicate_dm_guid_variants_only_process_once(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_events=["new-message", "updated-message"], send_read_receipts=False)
        handled = []

        async def fake_handle_message(event):
            handled.append((event.text, event.source.chat_id))

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        first_payload = {
            "type": "new-message",
            "data": {
                "guid": "msg-guid-a",
                "text": "same text",
                "handle": {"address": "+155****4567"},
                "isFromMe": False,
                "chats": [{"guid": "any;-;+155****4567", "chatIdentifier": "+155****4567"}],
            },
        }
        second_payload = {
            "type": "new-message",
            "data": {
                "guid": "msg-guid-b",
                "text": "same text",
                "handle": {"address": "+155****4567"},
                "isFromMe": False,
                "chatIdentifier": "+155****4567",
            },
        }

        first = await adapter._handle_webhook(_FakeBlueBubblesRequest(first_payload))
        second = await adapter._handle_webhook(_FakeBlueBubblesRequest(second_payload))
        await asyncio.sleep(0)

        assert first.text == "ok"
        assert second.text == "ok"
        assert handled == [("same text", "any;-;+155****4567")]

    @pytest.mark.asyncio
    async def test_rapid_same_text_messages_with_same_shape_are_both_processed(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_events=["new-message"], send_read_receipts=False)
        handled = []
        current_time = 100.0

        async def fake_handle_message(event):
            handled.append((event.text, event.message_id))

        def fake_monotonic():
            return current_time

        monkeypatch.setattr(adapter, "handle_message", fake_handle_message)
        monkeypatch.setattr("gateway.platforms.bluebubbles.time.monotonic", fake_monotonic)

        first_payload = {
            "type": "new-message",
            "data": {
                "text": "yes",
                "handle": {"address": "+155****4567"},
                "isFromMe": False,
                "chatIdentifier": "+155****4567",
            },
        }
        second_payload = {
            "type": "new-message",
            "data": {
                "text": "yes",
                "handle": {"address": "+155****4567"},
                "isFromMe": False,
                "chatIdentifier": "+155****4567",
            },
        }

        await adapter._handle_webhook(_FakeBlueBubblesRequest(first_payload))
        await adapter._handle_webhook(_FakeBlueBubblesRequest(second_payload))
        await asyncio.sleep(0)

        assert handled == [("yes", None), ("yes", None)]


class TestBlueBubblesWebhookParsing:
    def test_webhook_prefers_chat_guid_over_message_guid(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        payload = {
            "guid": "MESSAGE-GUID",
            "chatGuid": "iMessage;-;user@example.com",
            "chatIdentifier": "user@example.com",
        }
        record = adapter._extract_payload_record(payload) or {}
        chat_guid = adapter._value(
            record.get("chatGuid"),
            payload.get("chatGuid"),
            record.get("chat_guid"),
            payload.get("chat_guid"),
            payload.get("guid"),
        )
        assert chat_guid == "iMessage;-;user@example.com"

    def test_webhook_can_fall_back_to_sender_when_chat_fields_missing(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        payload = {
            "data": {
                "guid": "MESSAGE-GUID",
                "text": "hello",
                "handle": {"address": "user@example.com"},
                "isFromMe": False,
            }
        }
        record = adapter._extract_payload_record(payload) or {}
        chat_guid = adapter._value(
            record.get("chatGuid"),
            payload.get("chatGuid"),
            record.get("chat_guid"),
            payload.get("chat_guid"),
            payload.get("guid"),
        )
        chat_identifier = adapter._value(
            record.get("chatIdentifier"),
            record.get("identifier"),
            payload.get("chatIdentifier"),
            payload.get("identifier"),
        )
        sender = (
            adapter._value(
                record.get("handle", {}).get("address")
                if isinstance(record.get("handle"), dict)
                else None,
                record.get("sender"),
                record.get("from"),
                record.get("address"),
            )
            or chat_identifier
            or chat_guid
        )
        if not (chat_guid or chat_identifier) and sender:
            chat_identifier = sender
        assert chat_identifier == "user@example.com"

    def test_webhook_extracts_chat_guid_from_chats_array_dm(self, monkeypatch):
        """BB v1.9+ webhook payloads omit top-level chatGuid; GUID is in chats[0].guid."""
        adapter = _make_adapter(monkeypatch)
        payload = {
            "type": "new-message",
            "data": {
                "guid": "MESSAGE-GUID",
                "text": "hello",
                "handle": {"address": "+15551234567"},
                "isFromMe": False,
                "chats": [
                    {"guid": "any;-;+15551234567", "chatIdentifier": "+15551234567"}
                ],
            },
        }
        record = adapter._extract_payload_record(payload) or {}
        chat_guid = adapter._value(
            record.get("chatGuid"),
            payload.get("chatGuid"),
            record.get("chat_guid"),
            payload.get("chat_guid"),
            payload.get("guid"),
        )
        if not chat_guid:
            _chats = record.get("chats") or []
            if _chats and isinstance(_chats[0], dict):
                chat_guid = _chats[0].get("guid") or _chats[0].get("chatGuid")
        assert chat_guid == "any;-;+15551234567"

    def test_webhook_extracts_chat_guid_from_chats_array_group(self, monkeypatch):
        """Group chat GUIDs contain ;+; and must be extracted from chats array."""
        adapter = _make_adapter(monkeypatch)
        payload = {
            "type": "new-message",
            "data": {
                "guid": "MESSAGE-GUID",
                "text": "hello everyone",
                "handle": {"address": "+15551234567"},
                "isFromMe": False,
                "isGroup": True,
                "chats": [{"guid": "any;+;chat-uuid-abc123"}],
            },
        }
        record = adapter._extract_payload_record(payload) or {}
        chat_guid = adapter._value(
            record.get("chatGuid"),
            payload.get("chatGuid"),
            record.get("chat_guid"),
            payload.get("chat_guid"),
            payload.get("guid"),
        )
        if not chat_guid:
            _chats = record.get("chats") or []
            if _chats and isinstance(_chats[0], dict):
                chat_guid = _chats[0].get("guid") or _chats[0].get("chatGuid")
        assert chat_guid == "any;+;chat-uuid-abc123"

    def test_extract_payload_record_accepts_list_data(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        payload = {
            "type": "new-message",
            "data": [
                {
                    "text": "hello",
                    "chatGuid": "iMessage;-;user@example.com",
                    "chatIdentifier": "user@example.com",
                }
            ],
        }
        record = adapter._extract_payload_record(payload)
        assert record == payload["data"][0]

    def test_extract_payload_record_dict_data(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        payload = {"data": {"text": "hello", "chatGuid": "iMessage;-;+1234"}}
        record = adapter._extract_payload_record(payload)
        assert record["text"] == "hello"

    def test_extract_payload_record_fallback_to_message(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        payload = {"message": {"text": "hello"}}
        record = adapter._extract_payload_record(payload)
        assert record["text"] == "hello"


class TestBlueBubblesGuidResolution:
    def test_raw_guid_returned_as_is(self, monkeypatch):
        """If target already contains ';' it's a raw GUID — return unchanged."""
        adapter = _make_adapter(monkeypatch)
        import asyncio

        result = asyncio.get_event_loop().run_until_complete(
            adapter._resolve_chat_guid("iMessage;-;user@example.com")
        )
        assert result == "iMessage;-;user@example.com"

    def test_empty_target_returns_none(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        import asyncio

        result = asyncio.get_event_loop().run_until_complete(
            adapter._resolve_chat_guid("")
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_exact_chat_identifier_match_returns_dm_guid(self, monkeypatch):
        """A 1:1 DM whose chatIdentifier equals the target resolves to its guid."""
        adapter = _make_adapter(monkeypatch)

        async def fake_api_post(path, payload):
            return {
                "data": [
                    {
                        "guid": "iMessage;-;user@example.com",
                        "chatIdentifier": "user@example.com",
                        "participants": [{"address": "user@example.com"}],
                    }
                ]
            }

        monkeypatch.setattr(adapter, "_api_post", fake_api_post)
        result = await adapter._resolve_chat_guid("user@example.com")
        assert result == "iMessage;-;user@example.com"

    @pytest.mark.asyncio
    async def test_participant_only_match_does_not_resolve_to_group(self, monkeypatch):
        """Regression for #24157: contact appearing as a participant in a group
        chat must NOT be selected when no DM with that exact chatIdentifier exists.

        Otherwise an outbound DM reply leaks into the group thread.
        """
        adapter = _make_adapter(monkeypatch)

        async def fake_api_post(path, payload):
            return {
                "data": [
                    {
                        "guid": "iMessage;+;chat0000000000-family-group",
                        "chatIdentifier": "chat0000000000",
                        "participants": [
                            {"address": "user@example.com"},
                            {"address": "+15555550100"},
                        ],
                    }
                ]
            }

        monkeypatch.setattr(adapter, "_api_post", fake_api_post)
        result = await adapter._resolve_chat_guid("user@example.com")
        assert result is None, (
            "participant-only match must not resolve to a group GUID — DM "
            "replies would leak into the group thread"
        )

    @pytest.mark.asyncio
    async def test_dm_chosen_over_group_when_both_contain_contact(self, monkeypatch):
        """Even when a group chat is returned BEFORE a DM in the query result,
        the resolver must lock onto the DM by chatIdentifier and not the
        group via participant fallback.
        """
        adapter = _make_adapter(monkeypatch)

        async def fake_api_post(path, payload):
            return {
                "data": [
                    {
                        "guid": "iMessage;+;chat0000000000-family-group",
                        "chatIdentifier": "chat0000000000",
                        "participants": [{"address": "user@example.com"}],
                    },
                    {
                        "guid": "iMessage;-;user@example.com",
                        "chatIdentifier": "user@example.com",
                        "participants": [{"address": "user@example.com"}],
                    },
                ]
            }

        monkeypatch.setattr(adapter, "_api_post", fake_api_post)
        result = await adapter._resolve_chat_guid("user@example.com")
        assert result == "iMessage;-;user@example.com"

    @pytest.mark.asyncio
    async def test_unresolved_target_is_not_cached(self, monkeypatch):
        """When no exact match is found, the resolver must NOT cache anything.

        Otherwise a later attempt — after the DM has been created — would
        keep returning the stale ``None`` from cache. Also guards against a
        latent variant of #24157 where a group GUID could be cached under a
        bare address key and persist across calls.
        """
        adapter = _make_adapter(monkeypatch)

        async def fake_api_post(path, payload):
            return {
                "data": [
                    {
                        "guid": "iMessage;+;chat0000000000-family-group",
                        "chatIdentifier": "chat0000000000",
                        "participants": [{"address": "user@example.com"}],
                    }
                ]
            }

        monkeypatch.setattr(adapter, "_api_post", fake_api_post)
        await adapter._resolve_chat_guid("user@example.com")
        assert "user@example.com" not in adapter._guid_cache


class TestBlueBubblesAttachmentDownload:
    """Verify _download_attachment routes to the correct cache helper."""

    def test_download_image_uses_image_cache(self, monkeypatch):
        """Image MIME routes to cache_image_from_bytes."""
        adapter = _make_adapter(monkeypatch)
        import asyncio

        # Mock the HTTP client response
        class MockResponse:
            status_code = 200
            content = b"\x89PNG\r\n\x1a\n"

            def raise_for_status(self):
                pass

        async def mock_get(*args, **kwargs):
            return MockResponse()

        adapter.client = type("MockClient", (), {"get": mock_get})()

        cached_path = None

        def mock_cache_image(data, ext):
            nonlocal cached_path
            cached_path = f"/tmp/test_image{ext}"
            return cached_path

        monkeypatch.setattr(
            "gateway.platforms.bluebubbles.cache_image_from_bytes",
            mock_cache_image,
        )

        att_meta = {"mimeType": "image/png", "transferName": "photo.png"}
        result = asyncio.get_event_loop().run_until_complete(
            adapter._download_attachment("att-guid-123", att_meta)
        )
        assert result == "/tmp/test_image.png"

    def test_download_audio_uses_audio_cache(self, monkeypatch):
        """Audio MIME routes to cache_audio_from_bytes."""
        adapter = _make_adapter(monkeypatch)
        import asyncio

        class MockResponse:
            status_code = 200
            content = b"fake-audio-data"

            def raise_for_status(self):
                pass

        async def mock_get(*args, **kwargs):
            return MockResponse()

        adapter.client = type("MockClient", (), {"get": mock_get})()

        cached_path = None

        def mock_cache_audio(data, ext):
            nonlocal cached_path
            cached_path = f"/tmp/test_audio{ext}"
            return cached_path

        monkeypatch.setattr(
            "gateway.platforms.bluebubbles.cache_audio_from_bytes",
            mock_cache_audio,
        )

        att_meta = {"mimeType": "audio/mpeg", "transferName": "voice.mp3"}
        result = asyncio.get_event_loop().run_until_complete(
            adapter._download_attachment("att-guid-456", att_meta)
        )
        assert result == "/tmp/test_audio.mp3"

    def test_download_document_uses_document_cache(self, monkeypatch):
        """Non-image/audio MIME routes to cache_document_from_bytes."""
        adapter = _make_adapter(monkeypatch)
        import asyncio

        class MockResponse:
            status_code = 200
            content = b"fake-doc-data"

            def raise_for_status(self):
                pass

        async def mock_get(*args, **kwargs):
            return MockResponse()

        adapter.client = type("MockClient", (), {"get": mock_get})()

        cached_path = None

        def mock_cache_doc(data, filename):
            nonlocal cached_path
            cached_path = f"/tmp/{filename}"
            return cached_path

        monkeypatch.setattr(
            "gateway.platforms.bluebubbles.cache_document_from_bytes",
            mock_cache_doc,
        )

        att_meta = {"mimeType": "application/pdf", "transferName": "report.pdf"}
        result = asyncio.get_event_loop().run_until_complete(
            adapter._download_attachment("att-guid-789", att_meta)
        )
        assert result == "/tmp/report.pdf"

    def test_download_returns_none_without_client(self, monkeypatch):
        """No client → returns None gracefully."""
        adapter = _make_adapter(monkeypatch)
        adapter.client = None
        import asyncio

        result = asyncio.get_event_loop().run_until_complete(
            adapter._download_attachment("att-guid", {"mimeType": "image/png"})
        )
        assert result is None


# ---------------------------------------------------------------------------
# Webhook registration
# ---------------------------------------------------------------------------


class TestBlueBubblesWebhookUrl:
    """_webhook_url preserves the listener address family."""

    def test_default_host(self, monkeypatch):
        adapter = _make_adapter(monkeypatch)
        assert "127.0.0.1" in adapter._webhook_url
        assert str(adapter.webhook_port) in adapter._webhook_url
        assert adapter.webhook_path in adapter._webhook_url

    @pytest.mark.parametrize(
        ("host", "expected"),
        [
            ("0.0.0.0", "127.0.0.1"),
            ("127.0.0.1", "127.0.0.1"),
            ("localhost", "localhost"),
            ("::", "[::1]"),
            ("::1", "[::1]"),
        ],
    )
    def test_local_hosts_preserve_address_family(self, monkeypatch, host, expected):
        adapter = _make_adapter(monkeypatch, webhook_host=host)
        assert adapter._webhook_url.startswith(f"http://{expected}:")

    def test_custom_ipv6_host_is_bracketed(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_host="2001:db8::5")
        assert adapter._webhook_url.startswith("http://[2001:db8::5]:")

    def test_custom_host_preserved(self, monkeypatch):
        adapter = _make_adapter(monkeypatch, webhook_host="192.168.1.50")
        assert "192.168.1.50" in adapter._webhook_url

    def test_register_url_embeds_password(self, monkeypatch):
        """_webhook_register_url should append ?password=... for inbound auth."""
        adapter = _make_adapter(monkeypatch, password="secret123")
        assert adapter._webhook_register_url.endswith("?password=secret123")
        assert adapter._webhook_register_url.startswith(adapter._webhook_url)

    def test_register_url_url_encodes_password(self, monkeypatch):
        """Passwords with special characters must be URL-encoded."""
        adapter = _make_adapter(monkeypatch, password="W9fTC&L5JL*@")
        assert "password=W9fTC%26L5JL%2A%40" in adapter._webhook_register_url

    def test_register_url_for_log_masks_password(self, monkeypatch):
        """Log-safe webhook URLs must never expose the webhook password."""
        adapter = _make_adapter(monkeypatch, password="W9fTC&L5JL*@")
        safe_url = adapter._webhook_register_url_for_log
        assert safe_url.endswith("?password=***")
        assert "W9fTC" not in safe_url
        assert "%26" not in safe_url

    def test_register_url_omits_query_when_no_password(self, monkeypatch):
        """If no password is configured, the register URL should be the bare URL."""
        monkeypatch.delenv("BLUEBUBBLES_PASSWORD", raising=False)
        from gateway.platforms.bluebubbles import BlueBubblesAdapter
        cfg = PlatformConfig(
            enabled=True,
            extra={"server_url": "http://localhost:1234", "password": ""},
        )
        adapter = BlueBubblesAdapter(cfg)
        assert adapter._webhook_register_url == adapter._webhook_url


class TestBlueBubblesWebhookRegistration:
    """Tests for _register_webhook, _unregister_webhook, _find_registered_webhooks."""

    @staticmethod
    def _mock_client(get_response=None, post_response=None, delete_ok=True):
        """Build a tiny mock httpx.AsyncClient."""

        async def mock_get(*args, **kwargs):
            class R:
                status_code = 200
                def raise_for_status(self):
                    pass
                def json(self):
                    return get_response or {"status": 200, "data": []}
            return R()

        async def mock_post(*args, **kwargs):
            class R:
                status_code = 200
                def raise_for_status(self):
                    pass
                def json(self):
                    return post_response or {"status": 200, "data": {}}
            return R()

        async def mock_delete(*args, **kwargs):
            class R:
                status_code = 200 if delete_ok else 500
                def raise_for_status(self_inner):
                    if not delete_ok:
                        raise Exception("delete failed")
            return R()

        return type(
            "MockClient", (),
            {"get": mock_get, "post": mock_post, "delete": mock_delete},
        )()

    # -- _find_registered_webhooks --

    def test_find_registered_webhooks_returns_matches(self, monkeypatch):
        import asyncio
        adapter = _make_adapter(monkeypatch)
        url = adapter._webhook_url
        adapter.client = self._mock_client(
            get_response={"status": 200, "data": [
                {"id": 1, "url": url, "events": ["new-message"]},
                {"id": 2, "url": "http://other:9999/hook", "events": ["message"]},
            ]}
        )
        result = asyncio.get_event_loop().run_until_complete(
            adapter._find_registered_webhooks(url)
        )
        assert len(result) == 1
        assert result[0]["id"] == 1

    def test_find_registered_webhooks_empty_when_none(self, monkeypatch):
        import asyncio
        adapter = _make_adapter(monkeypatch)
        adapter.client = self._mock_client(
            get_response={"status": 200, "data": []}
        )
        result = asyncio.get_event_loop().run_until_complete(
            adapter._find_registered_webhooks(adapter._webhook_url)
        )
        assert result == []

    def test_find_registered_webhooks_handles_api_error(self, monkeypatch):
        import asyncio
        adapter = _make_adapter(monkeypatch)
        adapter.client = self._mock_client()

        # Override _api_get to raise
        async def bad_get(path):
            raise ConnectionError("server down")
        adapter._api_get = bad_get

        result = asyncio.get_event_loop().run_until_complete(
            adapter._find_registered_webhooks(adapter._webhook_url)
        )
        assert result == []

    # -- _register_webhook --

    def test_register_fresh(self, monkeypatch):
        """No existing webhook → POST creates one."""
        import asyncio
        adapter = _make_adapter(monkeypatch)
        adapter.client = self._mock_client(
            get_response={"status": 200, "data": []},
            post_response={"status": 200, "data": {"id": 42}},
        )
        ok = asyncio.get_event_loop().run_until_complete(
            adapter._register_webhook()
        )
        assert ok is True

    def test_register_accepts_201(self, monkeypatch):
        """BB might return 201 Created — must still succeed."""
        import asyncio
        adapter = _make_adapter(monkeypatch)
        adapter.client = self._mock_client(
            get_response={"status": 200, "data": []},
            post_response={"status": 201, "data": {"id": 43}},
        )
        ok = asyncio.get_event_loop().run_until_complete(
            adapter._register_webhook()
        )
        assert ok is True

    def test_register_reuses_existing(self, monkeypatch):
        """Crash resilience — existing registration is reused, no POST needed."""
        import asyncio
        adapter = _make_adapter(monkeypatch)
        url = adapter._webhook_register_url
        adapter.client = self._mock_client(
            get_response={"status": 200, "data": [
                {"id": 7, "url": url, "events": ["new-message", "updated-message"]},
            ]},
        )

        # Track whether POST was called
        post_called = False
        orig_api_post = adapter._api_post
        async def tracking_post(path, payload):
            nonlocal post_called
            post_called = True
            return await orig_api_post(path, payload)
        adapter._api_post = tracking_post

        ok = asyncio.get_event_loop().run_until_complete(
            adapter._register_webhook()
        )
        assert ok is True
        assert not post_called, "Should reuse existing, not POST again"

    def test_register_replaces_existing_when_event_set_changes(self, monkeypatch):
        """Config changes must replace a stale registration instead of reusing it."""
        import asyncio

        adapter = _make_adapter(monkeypatch)
        url = adapter._webhook_register_url
        deleted = []
        posted = []
        adapter.client = self._mock_client(
            get_response={
                "status": 200,
                "data": [{"id": 7, "url": url, "events": ["new-message"]}],
            },
            post_response={"status": 200, "data": {"id": 8}},
        )

        original_delete = adapter.client.delete

        async def tracking_delete(*args, **kwargs):
            deleted.append(args[0])
            return await original_delete(*args, **kwargs)

        original_post = adapter._api_post

        async def tracking_post(path, payload):
            posted.append((path, payload))
            return await original_post(path, payload)

        adapter.client.delete = tracking_delete
        adapter._api_post = tracking_post

        ok = asyncio.get_event_loop().run_until_complete(adapter._register_webhook())

        assert ok is True
        assert len(deleted) == 1
        assert posted == [
            (
                "/api/v1/webhook",
                {"url": url, "events": ["new-message", "updated-message"]},
            )
        ]

    def test_register_aborts_replacement_when_stale_delete_fails(self, monkeypatch):
        """A failed DELETE must not add another active webhook registration."""
        import asyncio

        adapter = _make_adapter(monkeypatch)
        url = adapter._webhook_register_url
        posted = []
        adapter.client = self._mock_client(
            get_response={
                "status": 200,
                "data": [{"id": 7, "url": url, "events": ["new-message"]}],
            },
            delete_ok=False,
        )

        async def tracking_post(path, payload):
            posted.append((path, payload))
            return {"status": 200}

        adapter._api_post = tracking_post
        ok = asyncio.get_event_loop().run_until_complete(adapter._register_webhook())

        assert ok is False
        assert posted == []

    def test_register_returns_false_without_client(self, monkeypatch):
        import asyncio
        adapter = _make_adapter(monkeypatch)
        adapter.client = None
        ok = asyncio.get_event_loop().run_until_complete(
            adapter._register_webhook()
        )
        assert ok is False

    def test_register_returns_false_on_server_error(self, monkeypatch):
        import asyncio
        adapter = _make_adapter(monkeypatch)
        adapter.client = self._mock_client(
            get_response={"status": 200, "data": []},
            post_response={"status": 500, "message": "internal error"},
        )
        ok = asyncio.get_event_loop().run_until_complete(
            adapter._register_webhook()
        )
        assert ok is False

    # -- _unregister_webhook --

    def test_unregister_removes_matching(self, monkeypatch):
        import asyncio
        adapter = _make_adapter(monkeypatch)
        url = adapter._webhook_register_url
        adapter.client = self._mock_client(
            get_response={"status": 200, "data": [
                {"id": 10, "url": url},
            ]},
        )
        ok = asyncio.get_event_loop().run_until_complete(
            adapter._unregister_webhook()
        )
        assert ok is True

    def test_unregister_removes_all_duplicates(self, monkeypatch):
        """Multiple orphaned registrations for same URL — all get removed."""
        import asyncio
        adapter = _make_adapter(monkeypatch)
        url = adapter._webhook_register_url
        deleted_ids = []

        async def mock_delete(*args, **kwargs):
            # Extract ID from URL
            url_str = args[0] if args else ""
            deleted_ids.append(url_str)
            class R:
                status_code = 200
                def raise_for_status(self):
                    pass
            return R()

        adapter.client = self._mock_client(
            get_response={"status": 200, "data": [
                {"id": 1, "url": url},
                {"id": 2, "url": url},
                {"id": 3, "url": "http://other/hook"},
            ]},
        )
        adapter.client.delete = mock_delete

        ok = asyncio.get_event_loop().run_until_complete(
            adapter._unregister_webhook()
        )
        assert ok is True
        assert len(deleted_ids) == 2

    def test_unregister_returns_false_without_client(self, monkeypatch):
        import asyncio
        adapter = _make_adapter(monkeypatch)
        adapter.client = None
        ok = asyncio.get_event_loop().run_until_complete(
            adapter._unregister_webhook()
        )
        assert ok is False

    def test_unregister_handles_api_failure_gracefully(self, monkeypatch):
        import asyncio
        adapter = _make_adapter(monkeypatch)
        adapter.client = self._mock_client()

        async def bad_get(path):
            raise ConnectionError("server down")
        adapter._api_get = bad_get

        ok = asyncio.get_event_loop().run_until_complete(
            adapter._unregister_webhook()
        )
        assert ok is False
