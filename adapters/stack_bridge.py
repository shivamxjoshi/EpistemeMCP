"""Integration bridge with deterministic, network-free standalone behavior."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

from config import load_config

LAYER_KEYS = {
    "autotune_webllm": "autotune_webllm",
    "episteme_os": "episteme_os",
    "superpose": "superpose",
}
_MISSING = object()


def _plugin_for(path: Path) -> ModuleType | None:
    """Load the documented opt-in adapter entry point from an existing repo."""
    entrypoint = path / "epistememcp_adapter.py"
    if not entrypoint.is_file():
        return None
    spec = importlib.util.spec_from_file_location(
        f"epistememcp_plugin_{path.name.lower()}", entrypoint
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load stack adapter at {entrypoint}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StackBridge:
    """Bridge the three optional repos while keeping a useful offline mode."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        config_dir: Path | None = None,
    ) -> None:
        self.config = config or load_config()
        base_dir = config_dir or Path(__file__).resolve().parent.parent
        self.repo_paths: dict[str, Path] = {}
        self.plugins: dict[str, ModuleType | None] = {}
        for key in LAYER_KEYS:
            candidate = Path(self.config["repo_paths"][key]).expanduser()
            if not candidate.is_absolute():
                candidate = base_dir / candidate
            repo_path = candidate.resolve()
            self.repo_paths[key] = repo_path
            self.plugins[key] = _plugin_for(repo_path) if repo_path.is_dir() else None

    def status(self) -> dict[str, dict[str, Any]]:
        """Return connection and fallback state for each stack layer."""
        return {
            key: {
                "path": str(self.repo_paths[key]),
                "repository_found": self.repo_paths[key].is_dir(),
                "adapter_connected": self.plugins[key] is not None,
                "mode": "integrated" if self.plugins[key] is not None else "standalone",
            }
            for key in LAYER_KEYS
        }

    def _plugin_call(
        self, layer: str, operation: str, *args: Any, **kwargs: Any
    ) -> Any:
        plugin = self.plugins[layer]
        function = getattr(plugin, operation, None) if plugin else None
        if function is None:
            return _MISSING
        return function(*args, **kwargs)

    def crawl_and_moderate(self, topic_or_url: str) -> dict[str, Any]:
        """Moderate a topic using AutoTune's opt-in hook or offline fallback."""
        result = self._plugin_call(
            "autotune_webllm", "crawl_and_moderate", topic_or_url
        )
        if result is not _MISSING:
            if not isinstance(result, dict):
                raise TypeError("crawl_and_moderate adapter must return a dictionary")
            return result
        return {
            "mode": "standalone",
            "topic": topic_or_url,
            "evidence": [],
            "message": "Offline fallback does not crawl the network or invent sources.",
        }

    def verify_claim(self, claim: str, evidence: str) -> dict[str, str]:
        """Check evidence through EpistemeOS or explicit offline evidence labels."""
        result = self._plugin_call("episteme_os", "verify_claim", claim, evidence)
        if result is not _MISSING:
            if not isinstance(result, dict):
                raise TypeError("verify_claim adapter must return a dictionary")
            return result
        normalized = evidence.strip()
        for stance, prefix in (
            ("supports", "supports:"),
            ("refutes", "refutes:"),
        ):
            if normalized.casefold().startswith(prefix):
                labeled_claim = normalized[len(prefix) :].strip()
                if labeled_claim.casefold() == claim.strip().casefold():
                    return {"verdict": stance, "mode": "standalone"}
        return {"verdict": "insufficient_evidence", "mode": "standalone"}

    def evaluate_superposition(
        self,
        query: str,
        hypotheses: list[str],
        evidence: list[dict[str, Any]],
        collapse_threshold: float,
    ) -> dict[str, Any]:
        """Evaluate explicit evidence labels into a deterministic state."""
        result = self._plugin_call(
            "superpose",
            "evaluate_superposition",
            query,
            hypotheses,
            evidence,
        )
        if result is not _MISSING:
            if not isinstance(result, dict):
                raise TypeError(
                    "evaluate_superposition adapter must return a dictionary"
                )
            return result

        scores: dict[str, float] = {}
        for hypothesis in hypotheses:
            supports = 0
            refutes = 0
            for item in evidence:
                target = str(item.get("hypothesis", item.get("claim", "")))
                stance = str(item.get("stance", "")).casefold()
                if target.casefold() != hypothesis.casefold():
                    continue
                supports += stance == "supports"
                refutes += stance == "refutes"
            total = supports + refutes
            scores[hypothesis] = supports / total if total else 0.5

        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        winner = ranked[0] if ranked else None
        tied = len(ranked) > 1 and winner is not None and ranked[1][1] == winner[1]
        collapsed = (
            winner is not None
            and winner[1] >= collapse_threshold
            and not tied
            and winner[1] > 0.5
        )
        return {
            "state": "COLLAPSED" if collapsed else "SUPERPOSITION_HELD",
            "query": query,
            "hypotheses": hypotheses,
            "scores": scores,
            "winner": winner[0] if collapsed and winner else None,
            "confidence": winner[1] if collapsed and winner else None,
            "mode": "standalone",
        }

    def verify_evidence(
        self, evidence: dict[str, Any]
    ) -> dict[str, Any]:
        """Apply fact checking and contradiction filtering to one evidence item."""
        hypothesis = str(evidence.get("hypothesis", evidence.get("claim", "")))
        content = str(evidence.get("content", ""))
        checked = self.verify_claim(hypothesis, content)
        return {**evidence, "stance": checked["verdict"]}


__all__ = ["StackBridge"]
