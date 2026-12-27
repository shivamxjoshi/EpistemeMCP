"""Direct integrations with the three sibling reasoning repositories."""

from __future__ import annotations

import importlib
import importlib.util
import json
import logging
import math
import re
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.error import URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from config import load_config

LOGGER = logging.getLogger(__name__)
LAYER_KEYS = {
    "autotune_webllm": "autotune_webllm",
    "episteme_os": "episteme_os",
    "superpose": "superpose",
}
LAB_SCRIPT_PREFIX = "lab_script:"
MAX_CRAWL_PAGES = 3
MAX_EVIDENCE_CHARS = 6000


def _load_package(package_name: str, package_dir: Path) -> ModuleType:
    init_file = package_dir / "__init__.py"
    spec = importlib.util.spec_from_file_location(
        package_name,
        init_file,
        submodule_search_locations=[str(package_dir)],
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load Python package from {package_dir}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[package_name] = module
    spec.loader.exec_module(module)
    return module


def _load_file(module_name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load Python module from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _normalize_claim(value: str) -> str:
    return re.sub(r"\W+", " ", value.casefold()).strip()


class StackBridge:
    """Run AutoTune-WebLLM, EpistemeOS, and Superpose directly."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        config_dir: str | Path | None = None,
    ) -> None:
        self.config = config or load_config()
        base_dir = Path(config_dir) if config_dir else Path(__file__).resolve().parent.parent
        self.repo_paths: dict[str, Path] = {}
        self.autotune: dict[str, Any] | None = None
        self.episteme_os: dict[str, Any] | None = None
        self.superpose: dict[str, Any] | None = None
        self._episteme_store: tempfile.TemporaryDirectory[str] | None = None

        for key in LAYER_KEYS:
            candidate = Path(self.config["repo_paths"][key]).expanduser()
            if not candidate.is_absolute():
                candidate = base_dir / candidate
            self.repo_paths[key] = candidate.resolve()

        if self.repo_paths["autotune_webllm"].is_dir():
            self.autotune = self._load_autotune(self.repo_paths["autotune_webllm"])
        if self.repo_paths["episteme_os"].is_dir():
            self.episteme_os = self._load_episteme_os(self.repo_paths["episteme_os"])
        if self.repo_paths["superpose"].is_dir():
            self.superpose = self._load_superpose(self.repo_paths["superpose"])

    @staticmethod
    def _load_autotune(path: Path) -> dict[str, Any]:
        root = str(path)
        if root not in sys.path:
            sys.path.insert(0, root)
        source_package = importlib.import_module("src")
        source_path = Path(source_package.__file__).resolve().parent
        if source_path != (path / "src").resolve():
            raise ImportError(
                f"Conflicting 'src' package loaded from {source_path}, expected {path / 'src'}"
            )
        config_module = importlib.import_module("src.config")
        crawler_module = importlib.import_module("src.crawler")
        moderator_module = importlib.import_module("src.moderator")
        return {
            "load_config": config_module.load_config,
            "WebCrawler": crawler_module.WebCrawler,
            "WebDocument": crawler_module.WebDocument,
            "Moderator": moderator_module.Moderator,
            "config": config_module.load_config(path / "config.yaml"),
        }

    def _load_episteme_os(self, path: Path) -> dict[str, Any]:
        package_name = f"epistememcp_epistemeos_{id(self)}"
        _load_package(package_name, path / "kernel")
        graph_module = importlib.import_module(f"{package_name}.epistemic_graph")
        wake_module = importlib.import_module(f"{package_name}.wake_daemon")
        lab_module = importlib.import_module(f"{package_name}.lab_sandbox")
        self._episteme_store = tempfile.TemporaryDirectory(
            prefix="epistememcp-epistemeos-"
        )
        store = Path(self._episteme_store.name)
        graph_path = store / "epistemic_graph.sqlite3"
        graph_export_path = store / "knowledge_graph.json"
        lab = lab_module.LabSandbox(
            timeout_seconds=3,
            max_memory_mb=128,
            evidence_path=store / "lab_evidence.jsonl",
            enable_code_verification=True,
        )
        return {
            "graph_factory": lambda: graph_module.EpistemicGraph(
                graph_path,
                graph_export_path,
            ),
            "extract_claims": wake_module.extract_claims,
            "LabSandbox": lab,
        }

    @staticmethod
    def _load_superpose(path: Path) -> dict[str, Any]:
        package_name = f"epistememcp_superpose_{id(path)}"
        _load_package(package_name, path / "engine")
        state_module = importlib.import_module(f"{package_name}.state_vector")
        controller_module = importlib.import_module(
            f"{package_name}.collapse_controller"
        )
        return {
            "Hypothesis": state_module.Hypothesis,
            "StateVector": state_module.StateVector,
            "CollapseController": controller_module.CollapseController,
            "config": StackBridge._read_superpose_config(path / "superpose_config.yaml"),
        }

    @staticmethod
    def _read_superpose_config(path: Path) -> dict[str, Any]:
        import yaml

        with path.open(encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file) or {}
        if not isinstance(config, dict):
            raise TypeError(f"Superpose config at {path} must be a YAML mapping")
        return config

    @property
    def mode(self) -> str:
        if all(
            layer is not None
            for layer in (self.autotune, self.episteme_os, self.superpose)
        ):
            return "live_5_repo_stack"
        if any(
            layer is not None
            for layer in (self.autotune, self.episteme_os, self.superpose)
        ):
            return "partial_repo_stack"
        return "standalone"

    def status(self) -> dict[str, dict[str, Any]]:
        """Report repository presence and the active implementation per layer."""
        loaded = {
            "autotune_webllm": self.autotune is not None,
            "episteme_os": self.episteme_os is not None,
            "superpose": self.superpose is not None,
        }
        return {
            key: {
                "path": str(self.repo_paths[key]),
                "repository_found": self.repo_paths[key].is_dir(),
                "adapter_connected": loaded[key],
                "mode": (
                    self.mode
                    if loaded[key]
                    else "standalone"
                ),
            }
            for key in LAYER_KEYS
        }

    def crawl_and_moderate(self, topic_or_url: str) -> dict[str, Any]:
        """Search, crawl, and moderate with AutoTune-WebLLM."""
        if self.autotune is None:
            return {
                "mode": "standalone",
                "topic": topic_or_url,
                "evidence": [],
                "message": "AutoTune-WebLLM repository is missing.",
            }
        topic = topic_or_url.strip()
        if not topic:
            raise ValueError("topic_or_url cannot be empty")
        moderation = self.autotune["config"]["moderation"]
        parsed = urlsplit(topic)
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            urls = [topic]
        else:
            urls = self._topic_urls(
                topic,
                min(MAX_CRAWL_PAGES, int(moderation["max_pages"])),
                self.autotune["config"].get("seed_urls", []),
            )
        max_pages = min(MAX_CRAWL_PAGES, int(moderation["max_pages"]))
        crawler = self.autotune["WebCrawler"](
            requests_per_second=float(moderation["requests_per_second"]),
            timeout=10,
        )
        documents = crawler.crawl(urls, max_pages=max_pages)
        approved = self.autotune["Moderator"](moderation).moderate(documents)
        return {
            "mode": self.mode,
            "topic": topic,
            "evidence": [
                {
                    "claim": topic,
                    "content": sample.text[:MAX_EVIDENCE_CHARS],
                    "source_url": sample.url,
                    "quality_score": sample.quality_score,
                    "toxicity_score": sample.toxicity_score,
                }
                for sample in approved
            ],
        }

    @staticmethod
    def _topic_urls(
        topic: str,
        max_results: int,
        seed_urls: list[str],
    ) -> list[str]:
        params = urlencode(
            {
                "action": "query",
                "format": "json",
                "list": "search",
                "srsearch": topic,
                "srlimit": max_results,
            }
        )
        request = Request(
            f"https://en.wikipedia.org/w/api.php?{params}",
            headers={"User-Agent": "EpistemeMCP/1.0 (public research)"},
        )
        try:
            with urlopen(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, TimeoutError, URLError, json.JSONDecodeError) as error:
            LOGGER.warning(
                "Topic search failed; using AutoTune seed URLs: %s",
                error,
            )
            return list(seed_urls[:max_results])
        search_results = payload.get("query", {}).get("search", [])
        urls = [
            "https://en.wikipedia.org/wiki/"
            + quote(str(result["title"]).replace(" ", "_"), safe="_()'-")
            for result in search_results
            if isinstance(result, dict) and isinstance(result.get("title"), str)
        ]
        return urls or list(seed_urls[:max_results])

    def verify_claim(
        self,
        claim: str,
        evidence: str,
        source_url: str = "mcp://evidence",
    ) -> dict[str, str]:
        """Record and assess evidence with the EpistemeOS graph and lab."""
        if self.episteme_os is None:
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

        graph = self.episteme_os["graph_factory"]()
        try:
            return self._verify_episteme_claim(graph, claim, evidence, source_url)
        finally:
            graph.close()

    def _verify_episteme_claim(
        self,
        graph: Any,
        claim: str,
        evidence: str,
        source_url: str,
    ) -> dict[str, str]:
        target = graph.add_claim(claim, source_url, confidence_score=0.5)
        lab_script = evidence.strip()
        if lab_script.casefold().startswith(LAB_SCRIPT_PREFIX):
            script = lab_script[len(LAB_SCRIPT_PREFIX) :].strip()
            verdict = self.episteme_os["LabSandbox"].run(
                script,
                claim_id=target.claim_id,
            )
            if verdict.passed:
                graph.update_status(target.claim_id, "corroborated")
                return {
                    "verdict": "supports",
                    "mode": self.mode,
                    "verification": "epistemeos_lab_passed",
                }
            return {
                "verdict": "insufficient_evidence",
                "mode": self.mode,
                "verification": "epistemeos_lab_not_passed",
            }

        normalized_evidence = evidence.strip()
        for stance, prefix, status in (
            ("supports", "supports:", "corroborated"),
            ("refutes", "refutes:", "falsified"),
        ):
            if normalized_evidence.casefold().startswith(prefix):
                labeled_claim = normalized_evidence[len(prefix) :].strip()
                if _normalize_claim(labeled_claim) == _normalize_claim(claim):
                    graph.update_status(target.claim_id, status)
                    return {
                        "verdict": stance,
                        "mode": self.mode,
                        "verification": f"epistemeos_graph_{status}",
                    }

        extracted_claims = self.episteme_os["extract_claims"](
            evidence,
            max_claims=12,
        )
        exact_match = any(
            _normalize_claim(item) == _normalize_claim(claim)
            for item in extracted_claims
        )
        for statement in extracted_claims:
            graph.add_claim(statement, source_url, confidence_score=0.5)
        current = graph.get_claim(target.claim_id)
        if current and current.status == "contradicted":
            return {
                "verdict": "refutes",
                "mode": self.mode,
                "verification": "epistemeos_graph_contradiction",
            }
        if exact_match:
            graph.update_status(target.claim_id, "corroborated")
            return {
                "verdict": "supports",
                "mode": self.mode,
                "verification": "epistemeos_graph_match",
            }
        return {
            "verdict": "insufficient_evidence",
            "mode": self.mode,
            "verification": "epistemeos_graph_unverified",
        }

    def evaluate_superposition(
        self,
        query: str,
        hypotheses: list[str],
        evidence: list[dict[str, Any]],
        collapse_threshold: float,
    ) -> dict[str, Any]:
        """Apply verified evidence with Superpose's state vector and controller."""
        if self.superpose is None:
            return self._standalone_superposition(
                query,
                hypotheses,
                evidence,
                collapse_threshold,
            )
        if not hypotheses:
            raise ValueError("At least one hypothesis is required")
        config = self.superpose["config"]
        hypothesis_ids = {
            f"hypothesis-{index}": text
            for index, text in enumerate(hypotheses)
        }
        hypothesis_by_text = {
            text.casefold(): identifier
            for identifier, text in hypothesis_ids.items()
        }
        state = self.superpose["StateVector"](
            [
                self.superpose["Hypothesis"](identifier, text)
                for identifier, text in hypothesis_ids.items()
            ],
            interference_strength=float(config.get("interference_strength", 0.8)),
            max_hypotheses=int(config.get("max_hypotheses", 12)),
        )
        for item in evidence:
            target = str(
                item.get("hypothesis_id")
                or item.get("hypothesis")
                or item.get("claim")
                or ""
            )
            hypothesis_id = target if target in hypothesis_ids else hypothesis_by_text.get(
                target.casefold()
            )
            stance = str(item.get("stance", "")).casefold()
            if hypothesis_id is None or stance not in {"supports", "refutes"}:
                continue
            weight = float(item.get("weight", item.get("confidence", 1.0)))
            phase = 0.0 if stance == "supports" else math.pi
            state.apply_interference(hypothesis_id, min(1.0, max(0.0, weight)), phase)

        decision = self.superpose["CollapseController"](collapse_threshold).decide(state)
        winner = hypothesis_ids.get(decision.winner) if decision.winner else None
        return {
            "state": (
                "COLLAPSED"
                if decision.status == "COLLAPSED"
                else "SUPERPOSITION_HELD"
            ),
            "query": query,
            "hypotheses": hypotheses,
            "scores": {
                hypothesis_ids[identifier]: probability
                for identifier, probability in decision.probabilities.items()
            },
            "winner": winner,
            "confidence": (
                decision.probabilities[decision.winner]
                if decision.winner
                else None
            ),
            "entropy": decision.entropy,
            "decisive_question": decision.decisive_question,
            "mode": self.mode,
        }

    @staticmethod
    def _standalone_superposition(
        query: str,
        hypotheses: list[str],
        evidence: list[dict[str, Any]],
        collapse_threshold: float,
    ) -> dict[str, Any]:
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
        self,
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        """Preserve evidence provenance while attaching an EpistemeOS verdict."""
        hypothesis = str(evidence.get("hypothesis", evidence.get("claim", "")))
        content = str(evidence.get("content", ""))
        checked = self.verify_claim(
            hypothesis,
            content,
            str(evidence.get("source_url", "mcp://evidence")),
        )
        return {
            **evidence,
            "stance": checked["verdict"],
            "verification": checked,
        }


__all__ = ["StackBridge"]
