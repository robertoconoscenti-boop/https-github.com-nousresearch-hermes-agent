"""Background service registry + plugin registration hook.

Covers the register_background_service() plugin surface: registry CRUD,
the create_service() gate chain (deps -> config validation -> factory),
and the PluginContext hook that plugins call from register().
"""

import pytest

from gateway.service_registry import (
    BackgroundServiceEntry,
    BackgroundServiceRegistry,
    service_registry,
)


def _entry(name="svc_test", source="plugin", **overrides) -> BackgroundServiceEntry:
    defaults = dict(
        name=name,
        label="Service Test",
        service_factory=lambda cfg, gateway: ("instance", cfg, gateway),
        check_fn=lambda: True,
    )
    defaults.update(overrides)
    return BackgroundServiceEntry(source=source, **defaults)


class TestRegistryCrud:
    def test_register_get_is_registered(self):
        reg = BackgroundServiceRegistry()
        entry = _entry()
        reg.register(entry)
        assert reg.is_registered("svc_test")
        assert reg.get("svc_test") is entry
        assert reg.all_entries() == [entry]

    def test_reregister_replaces_last_writer_wins(self):
        reg = BackgroundServiceRegistry()
        reg.register(_entry(source="builtin"))
        replacement = _entry(source="plugin")
        reg.register(replacement)
        assert reg.get("svc_test") is replacement
        assert len(reg.all_entries()) == 1

    def test_unregister(self):
        reg = BackgroundServiceRegistry()
        reg.register(_entry())
        assert reg.unregister("svc_test") is True
        assert reg.unregister("svc_test") is False
        assert not reg.is_registered("svc_test")

    def test_plugin_entries_filters_source(self):
        reg = BackgroundServiceRegistry()
        reg.register(_entry(name="a", source="builtin"))
        reg.register(_entry(name="b", source="plugin"))
        assert [e.name for e in reg.plugin_entries()] == ["b"]


class TestCreateService:
    def test_happy_path_passes_config_and_gateway(self):
        reg = BackgroundServiceRegistry()
        reg.register(_entry())
        cfg = {"enabled": True}
        gateway = object()
        result = reg.create_service("svc_test", cfg, gateway)
        assert result == ("instance", cfg, gateway)

    def test_unknown_name_returns_none(self):
        reg = BackgroundServiceRegistry()
        assert reg.create_service("nope", {}, None) is None

    def test_failed_check_fn_returns_none(self):
        reg = BackgroundServiceRegistry()
        reg.register(_entry(check_fn=lambda: False, install_hint="pip install x"))
        assert reg.create_service("svc_test", {}, None) is None

    def test_failed_validate_config_returns_none(self):
        reg = BackgroundServiceRegistry()
        reg.register(_entry(validate_config=lambda cfg: False))
        assert reg.create_service("svc_test", {}, None) is None

    def test_raising_validate_config_returns_none(self):
        reg = BackgroundServiceRegistry()

        def boom(cfg):
            raise ValueError("bad config")

        reg.register(_entry(validate_config=boom))
        assert reg.create_service("svc_test", {}, None) is None

    def test_raising_factory_returns_none(self):
        reg = BackgroundServiceRegistry()

        def factory(cfg, gateway):
            raise RuntimeError("init failed")

        reg.register(_entry(service_factory=factory))
        assert reg.create_service("svc_test", {}, None) is None


class TestPluginContextHook:
    @pytest.fixture
    def ctx(self):
        from hermes_cli.plugins import PluginContext, PluginManifest, PluginManager

        manifest = PluginManifest(
            name="svc-test-plugin", source="test", key="svc-test-plugin"
        )
        return PluginContext(manifest, PluginManager())

    def test_register_background_service_posts_to_registry(self, ctx):
        try:
            ctx.register_background_service(
                name="ctx_svc_test",
                label="Ctx Service",
                service_factory=lambda cfg, gateway: "svc",
                check_fn=lambda: True,
                required_env=["CTX_SVC_TOKEN"],
                install_hint="pip install ctx-svc",
            )
            entry = service_registry.get("ctx_svc_test")
            assert entry is not None
            assert entry.label == "Ctx Service"
            assert entry.source == "plugin"
            assert entry.plugin_name == "svc-test-plugin"
            assert entry.required_env == ["CTX_SVC_TOKEN"]
            assert service_registry.create_service("ctx_svc_test", {}, None) == "svc"
        finally:
            service_registry.unregister("ctx_svc_test")
