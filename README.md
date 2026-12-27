# EpistemeMCP

[![CI](https://github.com/shivamxjoshi/EpistemeMCP/actions/workflows/ci.yml/badge.svg)](https://github.com/shivamxjoshi/EpistemeMCP/actions/workflows/ci.yml)

An open-source MCP server that coordinates AutoTune-WebLLM, EpistemeOS, and
Superpose behind a bounded, auditable agent loop. It runs offline by default:
the standalone bridge never crawls the network or fabricates evidence.

## Architecture

```text
+-------------------+
|     MCP Host      |
+---------+---------+
          |
          v
+-------------------+
| EpistemeMCP Agent |
| Observe -> Reason |
| -> Gather -> Verify|
| -> Collapse       |
+----+------+-------+
     |      |
     v      v
+----------+ +-----------+ +-------------------+
| Superpose| |EpistemeOS | | AutoTune-WebLLM   |
| Layer 3  | | Layer 2   | | Layer 1           |
+----------+ +-----------+ +-------------------+
```

The three sibling repositories are optional. `mcp_config.yaml` points to their
local paths. To connect a repository, add an `epistememcp_adapter.py` file to
that repository exposing the corresponding typed hook:

```python
def crawl_and_moderate(topic_or_url: str) -> dict: ...
def verify_claim(claim: str, evidence: str) -> dict: ...
def evaluate_superposition(
    query: str, hypotheses: list[str], evidence: list[dict]
) -> dict: ...
```

Each hook is optional; missing repositories or hooks use the deterministic
standalone engine. Standalone claim verification recognizes only explicit
`supports: <claim>` / `refutes: <claim>` evidence labels.

## Quickstart

```bash
python -m pip install -r requirements.txt
python server.py
```

The default transport is `stdio`. For Streamable HTTP:

```bash
python server.py --transport streamable-http --host 127.0.0.1 --port 8000
```

Run the offline checks:

```bash
ruff check .
pytest
```

## MCP client configuration

Use the absolute path to `server.py` on your machine.

**VS Code / GitHub Copilot** (`.vscode/mcp.json`):

```json
{
  "servers": {
    "EpistemeMCP": {
      "type": "stdio",
      "command": "python",
      "args": ["/absolute/path/to/EpistemeMCP/server.py"]
    }
  }
}
```

**Claude Desktop** (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "EpistemeMCP": {
      "command": "python",
      "args": ["/absolute/path/to/EpistemeMCP/server.py"]
    }
  }
}
```

## Tools and resources

Tools: `crawl_and_moderate`, `verify_claim`, `evaluate_superposition`, and
`investigate_and_learn`. Resources: `episteme://status` and
`episteme://trace/latest`. The autonomous loop is bounded by the configured
`agent.max_iterations`; it returns a concise action trace and a decisive
follow-up question when evidence does not justify collapse.

## Configuration

Edit `mcp_config.yaml` to set the transport, local sibling repository paths,
agent iteration limit, and collapse threshold. HTTP binds to `127.0.0.1:8000`
by default. The `--host` and `--port` CLI flags override those values.
