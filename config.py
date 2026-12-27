"""Configuration loading and defaults for EpistemeMCP."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG: dict[str, Any] = {
    "server_name": "EpistemeMCP",
    "transport": "stdio",
    "host": "127.0.0.1",
    "port": 8000,
    "repo_paths": {
        "autotune_webllm": "../AutoTune-WebLLM",
        "episteme_os": "../EpistemeOS",
        "superpose": "../Superpose",
    },
    "agent": {"max_iterations": 3, "collapse_threshold": 0.75},
}


def load_config(path: Path | None = None) -> dict[str, Any]:
    """Load YAML configuration, filling optional values from safe defaults."""
    config_path = path or Path(__file__).with_name("mcp_config.yaml")
    if not config_path.is_file():
        return {**DEFAULT_CONFIG, "repo_paths": dict(DEFAULT_CONFIG["repo_paths"])}

    with config_path.open(encoding="utf-8") as config_file:
        loaded = yaml.safe_load(config_file) or {}
    if not isinstance(loaded, dict):
        raise TypeError(f"Configuration at {config_path} must be a YAML mapping")

    config = {**DEFAULT_CONFIG, **loaded}
    config["repo_paths"] = {
        **DEFAULT_CONFIG["repo_paths"],
        **(loaded.get("repo_paths") or {}),
    }
    config["agent"] = {**DEFAULT_CONFIG["agent"], **(loaded.get("agent") or {})}

    if config["transport"] not in {"stdio", "streamable-http"}:
        raise ValueError("transport must be 'stdio' or 'streamable-http'")
    if not isinstance(config["port"], int) or not 1 <= config["port"] <= 65535:
        raise ValueError("port must be an integer between 1 and 65535")
    if int(config["agent"]["max_iterations"]) < 1:
        raise ValueError("agent.max_iterations must be at least 1")
    threshold = float(config["agent"]["collapse_threshold"])
    if not 0 <= threshold <= 1:
        raise ValueError("agent.collapse_threshold must be between 0 and 1")
    config["agent"]["max_iterations"] = int(config["agent"]["max_iterations"])
    config["agent"]["collapse_threshold"] = threshold
    return config
