"""EpistemeMCP server exposing the unified reasoning stack over MCP."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

try:
    from mcp.server.fastmcp import FastMCP

    _MCP_SERVER_V2 = False
except ModuleNotFoundError:
    from mcp.server.mcpserver import MCPServer as FastMCP

    _MCP_SERVER_V2 = True

from adapters.stack_bridge import StackBridge
from agent.orchestrator import AgentOrchestrator
from config import load_config

LOGGER = logging.getLogger(__name__)
CONFIG = load_config()
bridge = StackBridge(CONFIG, Path(__file__).resolve().parent)
orchestrator = AgentOrchestrator(
    bridge,
    max_iterations=CONFIG["agent"]["max_iterations"],
    collapse_threshold=CONFIG["agent"]["collapse_threshold"],
)
mcp = FastMCP(
    CONFIG["server_name"],
)
_latest_trace: dict[str, Any] = {
    "state": "NOT_RUN",
    "trace": [],
    "decisive_next_question": None,
}


@mcp.tool()
def crawl_and_moderate(topic_or_url: str) -> dict[str, Any]:
    """Gather and moderate available material for a topic or URL."""
    return bridge.crawl_and_moderate(topic_or_url)


@mcp.tool()
def verify_claim(claim: str, evidence: str) -> dict[str, str]:
    """Check whether supplied evidence explicitly supports or refutes a claim."""
    return bridge.verify_claim(claim, evidence)


@mcp.tool()
def evaluate_superposition(
    query: str,
    hypotheses: list[str],
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    """Score hypotheses against evidence and return collapse state."""
    return bridge.evaluate_superposition(
        query,
        hypotheses,
        evidence,
        CONFIG["agent"]["collapse_threshold"],
    )


@mcp.tool()
def investigate_and_learn(query: str, hypotheses: list[str]) -> dict[str, Any]:
    """Run the bounded autonomous Observe-to-Collapse investigation loop."""
    global _latest_trace
    try:
        _latest_trace = orchestrator.investigate(query, hypotheses)
    except Exception:
        LOGGER.exception("investigate_and_learn failed")
        raise
    return _latest_trace


@mcp.resource("episteme://status")
def status_resource() -> str:
    """Expose live layer connectivity, transport, and agent configuration."""
    return json.dumps(
        {
            "server_name": CONFIG["server_name"],
            "transport": CONFIG["transport"],
            "layers": bridge.status(),
            "agent": CONFIG["agent"],
        },
        sort_keys=True,
    )


@mcp.resource("episteme://trace/latest")
def latest_trace_resource() -> str:
    """Expose the latest autonomous investigation trace as JSON."""
    return json.dumps(_latest_trace, sort_keys=True)


def main() -> None:
    """Run the MCP server over the selected transport."""
    parser = argparse.ArgumentParser(description="Run the EpistemeMCP server.")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default=CONFIG["transport"],
        help="MCP transport (default: configured stdio)",
    )
    parser.add_argument("--host", default=CONFIG["host"])
    parser.add_argument("--port", type=int, default=CONFIG["port"])
    args = parser.parse_args()
    if _MCP_SERVER_V2:
        mcp.run(transport=args.transport, host=args.host, port=args.port)
    else:
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
