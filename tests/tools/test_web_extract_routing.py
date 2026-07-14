import asyncio
import json
from typing import Any, Dict, Iterable, List

import httpx
import pytest

from tools import web_tools


class FakeExtractProvider:
    def __init__(self, results: Iterable[Dict[str, Any]]):
        self.results = list(results)
        self.calls: List[tuple[list[str], Any]] = []
        self.name = "firecrawl"
        self.display_name = "Firecrawl"

    def supports_extract(self) -> bool:
        return True

    def extract(self, urls, format=None):
        self.calls.append((list(urls), format))
        return list(self.results)


class FakeStreamResponse:
    def __init__(
        self,
        url: str,
        *,
        status_code: int = 200,
        headers: Dict[str, str] | None = None,
        body: str = "",
        encoding: str = "utf-8",
    ):
        self.url = httpx.URL(url)
        self.status_code = status_code
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self._body = body.encode(encoding)
        self.encoding = encoding
        self.request = httpx.Request("GET", url)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    @property
    def is_redirect(self) -> bool:
        return self.status_code in {301, 302, 303, 307, 308}

    def raise_for_status(self):
        if self.status_code >= 400:
            response = httpx.Response(self.status_code, request=self.request)
            raise httpx.HTTPStatusError("HTTP error", request=self.request, response=response)

    def iter_bytes(self):
        yield self._body


@pytest.fixture(autouse=True)
def _reset_web_extract_cache(monkeypatch):
    monkeypatch.setattr(web_tools, "_web_plugins_loaded", False, raising=False)
    yield


@pytest.fixture(autouse=True)
def _disable_real_plugin_discovery(monkeypatch):
    import hermes_cli.plugins as hermes_plugins

    monkeypatch.setattr(hermes_plugins, "_ensure_plugins_discovered", lambda: None)
    yield


@pytest.fixture
def safe_route_environment(monkeypatch):
    async def _safe_url(_url: str) -> bool:
        return True

    monkeypatch.setattr(web_tools, "async_is_safe_url", _safe_url)
    monkeypatch.setattr(web_tools, "is_safe_url", lambda _url: True)
    monkeypatch.setattr(web_tools, "check_website_access", lambda _url: None)
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "firecrawl")

    def _get_provider(_backend: str):
        return None

    monkeypatch.setattr("agent.web_search_registry.get_provider", _get_provider)
    monkeypatch.setattr("agent.web_search_registry.get_active_extract_provider", lambda: None)
    monkeypatch.setattr("agent.web_search_registry._disabled_web_plugin_for", lambda **kwargs: None)


@pytest.fixture
def provider_environment(monkeypatch, safe_route_environment):
    provider = FakeExtractProvider(
        [
            {
                "url": "https://example.com/article",
                "title": "Example article",
                "content": "Example content",
                "raw_content": "Example content",
            }
        ]
    )
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "firecrawl")
    monkeypatch.setattr("agent.web_search_registry.get_provider", lambda _backend: provider)
    return provider


def _run_extract(urls, **kwargs):
    return asyncio.run(web_tools.web_extract_tool(urls, **kwargs))


def _results(urls, **kwargs):
    return json.loads(_run_extract(urls, **kwargs))["results"]


def _install_streams(monkeypatch, handlers):
    calls: list[str] = []
    queues = {
        url: list(items if isinstance(items, list) else [items])
        for url, items in handlers.items()
    }

    def fake_stream(method, url, **kwargs):
        calls.append(url)
        if url not in queues or not queues[url]:
            raise AssertionError(f"Unexpected stream request for {url}")
        item = queues[url].pop(0)
        if callable(item):
            item = item(url=url, method=method, kwargs=kwargs)
        return item

    monkeypatch.setattr(web_tools.httpx, "stream", fake_stream)
    return calls


def test_web_extract_routes_github_blob_to_raw_without_provider(monkeypatch, safe_route_environment):
    url = "https://github.com/octo/repo/blob/main/README.md"
    raw_url = "https://raw.githubusercontent.com/octo/repo/main/README.md"

    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: (_ for _ in ()).throw(AssertionError("provider lookup should not run for routed-only requests")))
    calls = _install_streams(
        monkeypatch,
        {
            raw_url: FakeStreamResponse(
                raw_url,
                headers={"content-type": "text/plain; charset=utf-8"},
                body="# hello world\n",
            )
        },
    )

    results = _results([url])

    assert calls == [raw_url]
    assert results[0]["url"] == raw_url
    assert "hello world" in results[0]["content"]
    assert results[0]["error"] is None


def test_web_extract_uses_github_raw_link_when_ref_contains_slashes(monkeypatch, safe_route_environment):
    url = "https://github.com/octo/repo/blob/feature/foo/README.md"
    guessed_raw = "https://raw.githubusercontent.com/octo/repo/feature/foo/README.md"
    html_url = url
    corrected_raw = "https://raw.githubusercontent.com/octo/repo/refs/heads/feature/foo/README.md"

    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: (_ for _ in ()).throw(AssertionError("provider lookup should not run for routed-only requests")))
    calls = _install_streams(
        monkeypatch,
        {
            guessed_raw: FakeStreamResponse(guessed_raw, status_code=404),
            html_url: FakeStreamResponse(
                html_url,
                headers={"content-type": "text/html; charset=utf-8"},
                body=(
                    '<html><body>'
                    f'<a data-permalink-href="/octo/repo/raw/refs/heads/feature/foo/README.md">raw</a>'
                    '</body></html>'
                ),
            ),
            corrected_raw: FakeStreamResponse(
                corrected_raw,
                headers={"content-type": "text/plain; charset=utf-8"},
                body="feature branch file\n",
            ),
        },
    )

    results = _results([url])

    assert calls == [guessed_raw, html_url, corrected_raw]
    assert results[0]["url"] == corrected_raw
    assert "feature branch file" in results[0]["content"]
    assert results[0]["error"] is None


def test_web_extract_redirect_targets_are_validated(monkeypatch, safe_route_environment):
    url = "https://example.com/readme.txt"
    redirected = "http://127.0.0.1/private"

    def unsafe_url(candidate: str) -> bool:
        return candidate != redirected

    monkeypatch.setattr(web_tools, "is_safe_url", unsafe_url)
    calls = _install_streams(
        monkeypatch,
        {
            url: FakeStreamResponse(
                url,
                status_code=302,
                headers={"location": redirected},
            ),
        },
    )

    results = _results([url])

    assert calls == [url]
    assert results[0]["url"] == redirected
    assert "private or internal network" in results[0]["error"]


def test_web_extract_routes_x_status_to_public_metadata(monkeypatch, safe_route_environment):
    url = "https://x.com/octo/status/12345"
    body = (
        "<html><head>"
        '<meta property="og:title" content="Status title">'
        '<meta property="og:description" content="Status description">'
        "</head><body>"
        "{\"full_text\":\"Hello from X\"}"
        "</body></html>"
    )

    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: (_ for _ in ()).throw(AssertionError("provider lookup should not run for routed-only requests")))
    calls = _install_streams(
        monkeypatch,
        {
            url: FakeStreamResponse(url, headers={"content-type": "text/html; charset=utf-8"}, body=body),
        },
    )

    results = _results([url])

    assert calls == [url]
    assert results[0]["title"] == "Status title"
    assert "Author: @octo" in results[0]["content"]
    assert "Tweet ID: 12345" in results[0]["content"]
    assert "Description: Status description" in results[0]["content"]
    assert results[0]["error"] is None


def test_web_extract_uses_provider_for_generic_urls(monkeypatch, provider_environment):
    url = "https://example.com/article"
    results = _results([url])

    assert provider_environment.calls == [([url], None)]
    assert results == [
        {
            "url": "https://example.com/article",
            "title": "Example article",
            "content": "Example content",
            "error": None,
        }
    ]


def test_web_extract_preserves_input_order_with_mixed_routing(monkeypatch, safe_route_environment):
    generic_url = "https://example.com/article"
    github_url = "https://github.com/octo/repo/blob/main/README.md"
    raw_url = "https://raw.githubusercontent.com/octo/repo/main/README.md"
    provider = FakeExtractProvider(
        [
            {
                "url": generic_url,
                "title": "Generic",
                "content": "Generic content",
                "raw_content": "Generic content",
            }
        ]
    )
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "firecrawl")
    monkeypatch.setattr("agent.web_search_registry.get_provider", lambda _backend: provider)
    _install_streams(
        monkeypatch,
        {
            raw_url: FakeStreamResponse(
                raw_url,
                headers={"content-type": "text/plain; charset=utf-8"},
                body="# routed file\n",
            )
        },
    )

    results = _results([generic_url, github_url])

    assert provider.calls == [([generic_url], None)]
    assert results[0]["url"] == generic_url
    assert results[0]["title"] == "Generic"
    assert results[1]["url"] == raw_url
    assert "routed file" in results[1]["content"]


def test_web_extract_drops_extra_provider_results_and_keeps_alignment(monkeypatch, safe_route_environment):
    generic_url = "https://example.com/article"
    provider = FakeExtractProvider(
        [
            {
                "url": generic_url,
                "title": "First",
                "content": "First content",
                "raw_content": "First content",
            },
            {
                "url": "https://example.com/extra",
                "title": "Second",
                "content": "Second content",
                "raw_content": "Second content",
            },
        ]
    )
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "firecrawl")
    monkeypatch.setattr("agent.web_search_registry.get_provider", lambda _backend: provider)

    results = _results([generic_url])

    assert len(results) == 1
    assert results[0]["url"] == generic_url
    assert results[0]["title"] == "First"
    assert "First content" in results[0]["content"]


def test_web_extract_available_without_backend(monkeypatch):
    monkeypatch.setattr(web_tools, "check_web_api_key", lambda: False)
    assert web_tools.check_web_extract_available() is True


def test_provider_discovery_runs_once(monkeypatch, safe_route_environment):
    generic_url = "https://example.com/article"
    provider = FakeExtractProvider(
        [
            {
                "url": generic_url,
                "title": "Generic",
                "content": "Generic content",
                "raw_content": "Generic content",
            }
        ]
    )
    discovery_calls: list[int] = []

    import hermes_cli.plugins as hermes_plugins

    def fake_discovery():
        discovery_calls.append(1)

    monkeypatch.setattr(hermes_plugins, "_ensure_plugins_discovered", fake_discovery)
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "firecrawl")
    monkeypatch.setattr("agent.web_search_registry.get_provider", lambda _backend: provider)

    _results([generic_url])
    _results([generic_url])

    assert discovery_calls == [1]
