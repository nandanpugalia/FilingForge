"""FilingForge MCP server — a thin adapter over `tools.py`.

Everything real lives in `tools.py` (pure, tested, SDK-free). This module only
registers those functions as MCP tools and starts a transport, so the MCP SDK
stays an optional dependency:

    pip install "filingforge-engine[mcp]"
    filingforge-mcp --root ~/FilingForge

Point any MCP client at it and the model can browse the library, read clean
Markdown, and pull new filings from BSE.

The library root is fixed at startup, not passed per call — a model should not
be able to redirect reads or writes to an arbitrary directory.

Over the web (`--transport streamable-http`) the server is read-only: the two
tools that download from BSE are never registered, and every request must carry
the secret token from FILINGFORGE_MCP_TOKEN as `Authorization: Bearer <token>`.
Put it behind your own HTTPS (a Cloudflare Tunnel, a reverse proxy); it listens
on 127.0.0.1 unless told otherwise.
"""
from __future__ import annotations

import argparse
import hmac
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from engine.bse_client import BSEClient
from engine.models import CURATED_BY_KEY
from mcp_server import tools

INSTRUCTIONS = """\
A local library of official Indian company filings from BSE, already converted
to clean Markdown.

Start with list_companies to see what is held. Use search_filings to locate a
document, then read_filing on the path it returns — that gives you the clean
Markdown, never the PDF. get_index returns the human-written index.

"""

PULL_INSTRUCTIONS = """
pull_company downloads a company that is not held yet; it will not guess
between similarly-named companies, so expect to pick from candidates. Annual
reports go back to 1997 where BSE has them.
"""

TOKEN_ENV = "FILINGFORGE_MCP_TOKEN"


def build_server(root: Path, *, client_factory=BSEClient, read_only: bool = False,
                 reader=tools, instructions: str | None = None) -> MCPServer:
    """`read_only` leaves out the two tools that download from BSE.

    `reader` supplies list_companies / get_index / search_filings / read_filing
    with the signatures in tools.py, so another library layout can sit behind
    the same server, with its own `instructions` for the model. The download tools
    always use tools.py.
    """
    root = Path(root).expanduser()
    server = MCPServer(
        name="filingforge",
        title="FilingForge — Indian company filings",
        instructions=instructions or (INSTRUCTIONS + ("" if read_only else PULL_INSTRUCTIONS)),
    )

    @server.tool(description="List every company held in the local library, with filing counts.")
    def list_companies() -> list[dict]:
        return reader.list_companies(root)

    @server.tool(description="Read INDEX.md for one company, or the master index if ticker is omitted.")
    def get_index(ticker: str | None = None) -> str:
        return reader.get_index(root, ticker)

    @server.tool(
        description=(
            "Find filings by text in their title. Narrow with ticker, category "
            "or year. An empty query returns everything in scope, so the filters "
            "alone work as a browser. Returns paths for read_filing."
        )
    )
    def search_filings(query: str = "", ticker: str | None = None,
                       category: str | None = None, year: str | None = None,
                       limit: int = 50) -> list[dict]:
        return reader.search_filings(root, query, ticker=ticker, category=category,
                                    year=year, limit=limit)

    @server.tool(description="Read a filing as clean Markdown. Takes a path from search_filings.")
    def read_filing(path: str) -> str:
        return reader.read_filing(root, path)

    if read_only:
        return server

    @server.tool(
        description=(
            "Download a company's filings from BSE into the library. Returns "
            "status 'ambiguous' with candidates when the name matches more than "
            f"one company — pick one and pass its scrip code with a ticker. "
            f"Categories: {sorted(CURATED_BY_KEY)}."
        )
    )
    def pull_company(name: str, years: int = 5, categories: list[str] | None = None,
                     ticker: str | None = None) -> dict:
        client = client_factory()
        try:
            return tools.pull_company(name, root, years=years, client=client,
                                      categories=categories, ticker=ticker)
        finally:
            client.close()

    @server.tool(description="Re-pull a company already held, keeping the categories it was built with.")
    def refresh_company(ticker: str, years: int | None = None) -> dict:
        client = client_factory()
        try:
            return tools.refresh_company(root, ticker, client=client, years=years)
        finally:
            client.close()

    return server


class _RequireToken:
    """ASGI wrapper: refuse any HTTP request without `Authorization: Bearer <token>`.

    A plain 401 with no WWW-Authenticate: the client is configured with a fixed
    key, so there is no sign-in flow to point it at.
    """

    def __init__(self, app, token: str):
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            got = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(got, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await self.app(scope, receive, send)


def http_app(server: MCPServer, *, token: str, public_hosts=()):
    """The web app: token required, and only Host headers we expect.

    Stateless with JSON replies: there is nothing to keep between calls, and it
    survives the tunnel reconnecting.
    """
    if not token:
        raise ValueError(f"set {TOKEN_ENV}: the web mode never runs without a token")
    hosts = ["127.0.0.1:*", "localhost:*", *public_hosts]
    app = server.streamable_http_app(
        stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=hosts, allowed_origins=[f"https://{h}" for h in public_hosts]),
    )
    return _RequireToken(app, token)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="filingforge-mcp", description=__doc__)
    parser.add_argument("--root", default="~/FilingForge",
                        help="library root (default: ~/FilingForge)")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "streamable-http"])
    parser.add_argument("--host", default="127.0.0.1", help="web mode: address to listen on")
    parser.add_argument("--port", type=int, default=8765, help="web mode: port")
    parser.add_argument("--public-host", action="append", default=[],
                        help="web mode: the hostname clients reach it by, e.g. filings.example.com")
    args = parser.parse_args(argv)
    if args.transport == "stdio":
        build_server(Path(args.root)).run(transport="stdio")
        return
    import uvicorn

    app = http_app(build_server(Path(args.root), read_only=True),
                   token=os.environ.get(TOKEN_ENV, ""), public_hosts=args.public_host)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
