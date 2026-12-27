"""Observe, reason, gather, verify, and collapse investigation loop."""

from __future__ import annotations

from typing import Any

from adapters.stack_bridge import StackBridge


class AgentOrchestrator:
    """Run bounded investigations and retain an auditable action trace."""

    def __init__(
        self,
        bridge: StackBridge,
        max_iterations: int = 3,
        collapse_threshold: float = 0.75,
    ) -> None:
        if max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        if not 0 <= collapse_threshold <= 1:
            raise ValueError("collapse_threshold must be between 0 and 1")
        self.bridge = bridge
        self.max_iterations = max_iterations
        self.collapse_threshold = collapse_threshold

    def investigate(
        self,
        query: str,
        hypotheses: list[str],
        initial_evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Investigate a query and return state, concise trace, and next question."""
        evidence = list(initial_evidence or [])
        trace: list[dict[str, Any]] = [
            {
                "step": "Observe",
                "query": query,
                "hypotheses": hypotheses,
                "mode": self.bridge.mode,
                "stack": self.bridge.status(),
            }
        ]
        evaluation = self.bridge.evaluate_superposition(
            query, hypotheses, evidence, self.collapse_threshold
        )
        trace.append({"step": "Reason", "iteration": 0, "evaluation": evaluation})

        for iteration in range(1, self.max_iterations + 1):
            if evaluation["state"] == "COLLAPSED":
                break

            gathered = self.bridge.crawl_and_moderate(query)
            new_evidence = gathered.get("evidence", [])
            if not isinstance(new_evidence, list):
                raise TypeError("crawl_and_moderate evidence must be a list")
            trace.append(
                {
                    "step": "Gather",
                    "iteration": iteration,
                    "mode": gathered.get("mode", "integrated"),
                    "count": len(new_evidence),
                }
            )

            verified = [self.bridge.verify_evidence(item) for item in new_evidence]
            evidence.extend(verified)
            trace.append(
                {
                    "step": "Verify",
                    "iteration": iteration,
                    "checked": len(verified),
                }
            )

            evaluation = self.bridge.evaluate_superposition(
                query, hypotheses, evidence, self.collapse_threshold
            )
            trace.append(
                {"step": "Collapse", "iteration": iteration, "evaluation": evaluation}
            )
            if evaluation["state"] == "COLLAPSED":
                break

        collapsed = evaluation["state"] == "COLLAPSED"
        return {
            **evaluation,
            "trace": trace,
            "evidence": evidence,
            "decisive_next_question": (
                None
                if collapsed
                else (
                    "What reliable, independently sourced evidence would distinguish "
                    "the remaining hypotheses?"
                )
            ),
            "iterations": sum(step["step"] == "Gather" for step in trace),
            "mode": self.bridge.mode,
            "stack": self.bridge.status(),
        }


__all__ = ["AgentOrchestrator"]
