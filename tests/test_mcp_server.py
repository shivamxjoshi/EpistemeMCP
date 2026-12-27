"""Offline tests for MCP tools, resources, and agent state transitions."""

from __future__ import annotations

import asyncio
import json

import server


def test_mcp_registers_all_tools_and_resources() -> None:
    tools = asyncio.run(server.mcp.list_tools())
    resources = asyncio.run(server.mcp.list_resources())
    assert {tool.name for tool in tools} == {
        "crawl_and_moderate",
        "verify_claim",
        "evaluate_superposition",
        "investigate_and_learn",
    }
    assert {str(resource.uri) for resource in resources} == {
        "episteme://status",
        "episteme://trace/latest",
    }


def test_crawl_tool_uses_safe_offline_fallback() -> None:
    result = server.crawl_and_moderate("climate research")
    assert result["mode"] == "standalone"
    assert result["evidence"] == []


def test_verify_claim_requires_explicit_labeled_evidence() -> None:
    assert server.verify_claim(
        "water is wet", "supports: water is wet"
    )["verdict"] == "supports"
    assert server.verify_claim("water is wet", "some vague source")[
        "verdict"
    ] == "insufficient_evidence"


def test_superposition_collapses_with_decisive_support() -> None:
    result = server.evaluate_superposition(
        "Which?", ["A", "B"], [{"hypothesis": "A", "stance": "supports"}]
    )
    assert result["state"] == "COLLAPSED"
    assert result["winner"] == "A"


def test_investigation_held_without_network_or_evidence() -> None:
    result = server.investigate_and_learn("Which?", ["A", "B"])
    assert result["state"] == "SUPERPOSITION_HELD"
    assert result["iterations"] == server.CONFIG["agent"]["max_iterations"]
    assert result["decisive_next_question"]
    assert [step["step"] for step in result["trace"]][-1] == "Collapse"


def test_investigation_collapses_after_verified_gather(monkeypatch) -> None:
    monkeypatch.setattr(
        server.bridge,
        "crawl_and_moderate",
        lambda _query: {
            "mode": "test",
            "evidence": [
                {
                    "hypothesis": "A",
                    "content": "supports: A",
                    "source": "fixture",
                }
            ],
        },
    )
    result = server.investigate_and_learn("Which?", ["A", "B"])
    assert result["state"] == "COLLAPSED"
    assert result["winner"] == "A"
    assert result["iterations"] == 1
    assert any(step["step"] == "Verify" for step in result["trace"])


def test_status_and_latest_trace_resources_return_json() -> None:
    status = json.loads(server.status_resource())
    trace = json.loads(server.latest_trace_resource())
    assert status["server_name"] == "EpistemeMCP"
    assert set(status["layers"]) == {
        "autotune_webllm",
        "episteme_os",
        "superpose",
    }
    assert trace["state"] in {"COLLAPSED", "SUPERPOSITION_HELD"}
