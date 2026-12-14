"""The MCP adapter: right tools registered, root pinned, clients closed.

The behaviour itself is covered in test_tools.py / test_pull.py. What matters
here is that the adapter wires it up correctly and does not widen the surface.
"""
import asyncio

import pytest

pytest.importorskip("mcp.server.mcpserver", reason="MCP SDK is an optional extra (separate env: pip install '.[mcp]')")

from mcp_server.server import build_server  # noqa: E402


class _FakeClient:
    """Records that the adapter closes what it opens."""
    opened = 0
    closed = 0

    def __init__(self):
        type(self).opened += 1

    def close(self):
        type(self).closed += 1


@pytest.fixture(autouse=True)
def _reset_client():
    _FakeClient.opened = _FakeClient.closed = 0


def _tool_names(server):
    return {t.name for t in asyncio.run(server.list_tools())}


def test_registers_the_read_and_pull_tools(tmp_path):
    server = build_server(tmp_path, client_factory=_FakeClient)
    assert _tool_names(server) == {
        "list_companies", "get_index", "search_filings",
        "read_filing", "pull_company", "refresh_company",
    }


def test_the_server_is_named_and_carries_instructions(tmp_path):
    server = build_server(tmp_path, client_factory=_FakeClient)
    assert server.name == "filingforge"
    assert "clean Markdown" in (server.instructions or "")


def test_building_a_server_opens_no_network_client(tmp_path):
    build_server(tmp_path, client_factory=_FakeClient)
    assert _FakeClient.opened == 0


# --- read-only + web mode -------------------------------------------------

READ_TOOLS = {"list_companies", "get_index", "search_filings", "read_filing"}


def test_read_only_leaves_out_the_download_tools(tmp_path):
    server = build_server(tmp_path, client_factory=_FakeClient, read_only=True)
    assert _tool_names(server) == READ_TOOLS
    assert "pull_company" not in (server.instructions or "")


def test_a_reader_replaces_the_library_layout(tmp_path):
    class Reader:
        def list_companies(self, root): return [{"ticker": "X"}]
        def get_index(self, root, ticker=None): return "idx"
        def search_filings(self, root, query, **kw): return []
        def read_filing(self, root, path): return f"read {path}"

    server = build_server(tmp_path, read_only=True, reader=Reader())
    result = asyncio.run(server.call_tool("read_filing", {"path": "a/b.md"}))
    assert "read a/b.md" in str(result)


TOKEN = "s3cret-token"
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {},
    "clientInfo": {"name": "test", "version": "0"}}}
HDRS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


@pytest.fixture
def web(tmp_path):
    from starlette.testclient import TestClient
    from mcp_server.server import http_app

    d = tmp_path / "ESCORTS" / "annual-reports" / "2013"
    d.mkdir(parents=True)
    (d / "2013-02-22_Annual_Report__AR-1.md").write_text("# Escorts AR\n\nTractors.\n")
    app = http_app(build_server(tmp_path, read_only=True), token=TOKEN,
                   public_hosts=["filings.example.com"])
    with TestClient(app, base_url="http://filings.example.com") as client:
        yield client


def _rpc(client, method, params, token=TOKEN, rid=2):
    hdrs = dict(HDRS, authorization=f"Bearer {token}")
    client.post("/mcp", json=INIT, headers=hdrs)
    return client.post("/mcp", headers=hdrs,
                       json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params})


def test_web_lists_only_the_read_tools_and_reads_a_text_only_filing(web):
    tools_reply = _rpc(web, "tools/list", {})
    assert tools_reply.status_code == 200
    assert {t["name"] for t in tools_reply.json()["result"]["tools"]} == READ_TOOLS

    found = _rpc(web, "tools/call", {"name": "search_filings", "arguments": {"query": "annual"}})
    assert "AR-1.md" in found.text
    read = _rpc(web, "tools/call", {"name": "read_filing", "arguments": {
        "path": "ESCORTS/annual-reports/2013/2013-02-22_Annual_Report__AR-1.md"}})
    assert "Tractors." in read.text


@pytest.mark.parametrize("auth", [None, "Bearer wrong", f"Basic {TOKEN}", TOKEN])
def test_web_refuses_a_missing_or_wrong_token(web, auth):
    hdrs = dict(HDRS) if auth is None else dict(HDRS, authorization=auth)
    assert web.post("/mcp", json=INIT, headers=hdrs).status_code == 401


def test_web_still_refuses_paths_outside_the_library(web):
    reply = _rpc(web, "tools/call", {"name": "read_filing", "arguments": {"path": "../../etc/passwd"}})
    assert "passwd" not in reply.json().get("result", {}).get("structuredContent", {}).get("result", "")
    assert reply.json()["result"].get("isError") is True


def test_web_refuses_an_unknown_host(tmp_path):
    from starlette.testclient import TestClient
    from mcp_server.server import http_app

    app = http_app(build_server(tmp_path, read_only=True), token=TOKEN, public_hosts=["filings.example.com"])
    with TestClient(app, base_url="http://evil.example.com") as client:
        reply = client.post("/mcp", json=INIT, headers=dict(HDRS, authorization=f"Bearer {TOKEN}"))
    assert reply.status_code == 421


def test_web_mode_never_starts_without_a_token(tmp_path):
    from mcp_server.server import http_app
    with pytest.raises(ValueError):
        http_app(build_server(tmp_path, read_only=True), token="")
