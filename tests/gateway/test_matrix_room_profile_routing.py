"""Per-room persona routing over one shared Matrix connection.

Two cooperating pieces:

- ``platforms.matrix.room_profile_map`` — the adapter stamps
  ``source.profile`` on inbound messages from mapped rooms, so session
  keying, authorization, and the agent turn resolve to that profile.
- ``gateway.multiplex_routing_only`` — with ``multiplex_profiles`` on, the
  gateway starts no secondary-profile adapters (all profiles share the
  default profile's credentials) but still REGISTERS every served profile:
  ``_profile_adapters[profile]`` points at the shared adapter map and each
  profile gets its own PairingStore. That registration is what makes a
  stamped source resolve to a live adapter for authorization and egress —
  ``_authorization_adapter`` deliberately fails closed on unregistered
  stamped profiles.
"""
import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.run import GatewayRunner
from gateway.session import SessionSource, _session_key_namespace


# ---------------------------------------------------------------------------
# Adapter: room_profile_map stamping
# ---------------------------------------------------------------------------

def _make_adapter(room_profile_map=None):
    """MatrixAdapter with mocked transport, optionally with a room map."""
    from plugins.platforms.matrix.adapter import MatrixAdapter

    extra = {
        "homeserver": "https://matrix.example.org",
        "user_id": "@bot:example.org",
    }
    if room_profile_map is not None:
        extra["room_profile_map"] = room_profile_map
    config = PlatformConfig(enabled=True, token="syt_test_token", extra=extra)
    adapter = MatrixAdapter(config)
    adapter._client = MagicMock()
    adapter._is_dm_room = AsyncMock(return_value=True)
    adapter._get_display_name = AsyncMock(return_value="Alice")
    adapter._background_read_receipt = MagicMock()
    return adapter


async def _resolve_source(adapter, room_id):
    ctx = await adapter._resolve_message_context(
        room_id, "@alice:example.org", "$event1", "hello", {}, {}
    )
    assert ctx is not None
    return ctx[5]


class TestRoomProfileMapStamping:
    @pytest.mark.asyncio
    async def test_mapped_room_stamps_profile(self):
        adapter = _make_adapter({"!milo:example.org": "milo"})
        source = await _resolve_source(adapter, "!milo:example.org")
        assert source.profile == "milo"
        # The stamp is what namespaces the session away from the default
        # profile's sessions.
        assert _session_key_namespace(source.profile) == "agent:milo"

    @pytest.mark.asyncio
    async def test_unmapped_room_is_not_stamped(self):
        adapter = _make_adapter({"!milo:example.org": "milo"})
        source = await _resolve_source(adapter, "!other:example.org")
        assert not source.profile
        assert _session_key_namespace(source.profile) == "agent:main"

    @pytest.mark.asyncio
    async def test_default_mapping_is_not_stamped(self):
        # Stamping "default" would make _authorization_adapter treat the
        # active profile as an (unregistered) secondary one and fail closed.
        adapter = _make_adapter({"!main:example.org": "default"})
        source = await _resolve_source(adapter, "!main:example.org")
        assert not source.profile

    @pytest.mark.asyncio
    async def test_no_map_configured_is_not_stamped(self):
        adapter = _make_adapter()
        source = await _resolve_source(adapter, "!any:example.org")
        assert not source.profile

    @pytest.mark.asyncio
    async def test_existing_stamp_is_not_overridden(self):
        # A source already stamped upstream (e.g. per-credential adapter
        # ownership) must win over the room map.
        adapter = _make_adapter({"!milo:example.org": "milo"})
        original_build_source = adapter.build_source

        def _prestamped(**kwargs):
            source = original_build_source(**kwargs)
            source.profile = "writer"
            return source

        adapter.build_source = _prestamped
        source = await _resolve_source(adapter, "!milo:example.org")
        assert source.profile == "writer"


# ---------------------------------------------------------------------------
# Config: multiplex_routing_only + room_profile_map bridging
# ---------------------------------------------------------------------------

class TestRoutingOnlyConfig:
    def test_defaults_off(self):
        assert GatewayConfig().multiplex_routing_only is False
        assert GatewayConfig.from_dict({}).multiplex_routing_only is False

    def test_from_dict_top_level(self):
        cfg = GatewayConfig.from_dict(
            {"multiplex_profiles": True, "multiplex_routing_only": True}
        )
        assert cfg.multiplex_routing_only is True

    def test_from_dict_nested_gateway_section(self):
        cfg = GatewayConfig.from_dict(
            {"gateway": {"multiplex_profiles": True, "multiplex_routing_only": True}}
        )
        assert cfg.multiplex_routing_only is True

    def test_to_dict_roundtrip(self):
        cfg = GatewayConfig(multiplex_profiles=True, multiplex_routing_only=True)
        restored = GatewayConfig.from_dict(cfg.to_dict())
        assert restored.multiplex_routing_only is True

    def test_load_gateway_config_nested_form(self, tmp_path, monkeypatch):
        hermes_home = tmp_path / ".hermes"
        hermes_home.mkdir()
        (hermes_home / "config.yaml").write_text(
            "gateway:\n"
            "  multiplex_profiles: true\n"
            "  multiplex_routing_only: true\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("HERMES_HOME", str(hermes_home))

        from gateway.config import load_gateway_config

        cfg = load_gateway_config()
        assert cfg.multiplex_profiles is True
        assert cfg.multiplex_routing_only is True

    def test_room_profile_map_bridged_into_matrix_extra(self, tmp_path, monkeypatch):
        hermes_home = tmp_path / ".hermes"
        hermes_home.mkdir()
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  matrix:\n"
            "    enabled: true\n"
            "    room_profile_map:\n"
            '      "!milo:example.org": milo\n'
            '      "!theo:example.org": theo\n',
            encoding="utf-8",
        )
        monkeypatch.setenv("HERMES_HOME", str(hermes_home))

        from gateway.config import load_gateway_config

        cfg = load_gateway_config()
        matrix_cfg = cfg.platforms.get(Platform.MATRIX)
        assert matrix_cfg is not None
        assert matrix_cfg.extra.get("room_profile_map") == {
            "!milo:example.org": "milo",
            "!theo:example.org": "theo",
        }


# ---------------------------------------------------------------------------
# Gateway: routing-only shared-adapter registration
# ---------------------------------------------------------------------------

def _bare_runner(routing_only=True, shared_adapter=None):
    runner = GatewayRunner.__new__(GatewayRunner)
    runner.config = GatewayConfig(
        multiplex_profiles=True, multiplex_routing_only=routing_only
    )
    runner.adapters = {Platform.MATRIX: shared_adapter or MagicMock(name="shared-matrix")}
    runner._profile_adapters = {}
    runner.pairing_store = MagicMock(name="global-pairing-store")
    runner.pairing_stores = {}
    return runner


def _serve_default_and_milo(monkeypatch, tmp_path):
    import hermes_cli.profiles as profiles_mod

    monkeypatch.setattr(
        profiles_mod,
        "profiles_to_serve",
        lambda multiplex: [
            ("default", tmp_path / "default"),
            ("milo", tmp_path / "profiles" / "milo"),
        ],
    )
    monkeypatch.setattr(profiles_mod, "get_active_profile_name", lambda: "default")
    # PairingStore resolves its directory from HERMES_HOME at construction.
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))


class TestRoutingOnlyRegistration:
    @pytest.mark.asyncio
    async def test_registers_shared_adapters_and_pairing_store(
        self, monkeypatch, tmp_path
    ):
        shared = MagicMock(name="shared-matrix")
        runner = _bare_runner(shared_adapter=shared)
        _serve_default_and_milo(monkeypatch, tmp_path)

        async def _boom(*a, **k):  # noqa: ANN002, ANN003
            raise AssertionError(
                "routing-only must not start secondary profile adapters"
            )

        monkeypatch.setattr(runner, "_start_one_profile_adapters", _boom)

        connected = await runner._start_secondary_profile_adapters()

        assert connected == 0
        assert runner._profile_adapters["milo"][Platform.MATRIX] is shared
        milo_store = runner.pairing_stores.get("milo")
        assert milo_store is not None
        assert milo_store.profile == "milo"

    @pytest.mark.asyncio
    async def test_stamped_source_resolves_to_shared_adapter(
        self, monkeypatch, tmp_path
    ):
        """The review's failure mode: a stamped profile with no registry entry
        resolves to NO adapter (authorization fails closed and egress has
        nothing to send through). Routing-only registration must make the
        stamped source resolve to the shared adapter instead."""
        shared = MagicMock(name="shared-matrix")
        runner = _bare_runner(shared_adapter=shared)
        _serve_default_and_milo(monkeypatch, tmp_path)

        # Before registration: fail closed, exactly as authz_mixin documents.
        assert runner._authorization_adapter(Platform.MATRIX, "milo") is None

        await runner._start_secondary_profile_adapters()

        assert runner._authorization_adapter(Platform.MATRIX, "milo") is shared
        source = SessionSource(
            platform=Platform.MATRIX,
            chat_id="!milo:example.org",
            user_id="@alice:example.org",
            profile="milo",
        )
        assert runner._adapter_for_source(source) is shared

    @pytest.mark.asyncio
    async def test_unserved_profile_still_fails_closed(self, monkeypatch, tmp_path):
        runner = _bare_runner()
        _serve_default_and_milo(monkeypatch, tmp_path)

        await runner._start_secondary_profile_adapters()

        assert runner._authorization_adapter(Platform.MATRIX, "ghost") is None

    @pytest.mark.asyncio
    async def test_pairing_checks_use_per_profile_store(self, monkeypatch, tmp_path):
        runner = _bare_runner()
        _serve_default_and_milo(monkeypatch, tmp_path)

        await runner._start_secondary_profile_adapters()

        stamped = SessionSource(
            platform=Platform.MATRIX,
            chat_id="!milo:example.org",
            user_id="@alice:example.org",
            profile="milo",
        )
        unstamped = SessionSource(
            platform=Platform.MATRIX,
            chat_id="!main:example.org",
            user_id="@alice:example.org",
        )
        assert runner._pairing_store_for(stamped) is runner.pairing_stores["milo"]
        assert runner._pairing_store_for(unstamped) is runner.pairing_store

    @pytest.mark.asyncio
    async def test_full_multiplex_path_unchanged_when_flag_off(
        self, monkeypatch, tmp_path
    ):
        runner = _bare_runner(routing_only=False)
        _serve_default_and_milo(monkeypatch, tmp_path)

        started = []

        async def _fake_start(profile_name, profile_home, claimed):
            started.append(profile_name)
            return 1

        monkeypatch.setattr(runner, "_start_one_profile_adapters", _fake_start)

        connected = await runner._start_secondary_profile_adapters()

        assert started == ["milo"]
        assert connected == 1

    @pytest.mark.asyncio
    async def test_served_profiles_recorded(self, monkeypatch, tmp_path):
        runner = _bare_runner()
        _serve_default_and_milo(monkeypatch, tmp_path)

        recorded = {}

        def _fake_write(**kwargs):
            recorded.update(kwargs)

        import gateway.status as status_mod

        monkeypatch.setattr(status_mod, "write_runtime_status", _fake_write)

        await runner._start_secondary_profile_adapters()

        assert recorded.get("served_profiles") == ["default", "milo"]
