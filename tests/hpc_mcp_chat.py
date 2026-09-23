"""Interactive chatbot version of test_hpc_mcp_runner.py.

Builds a ScienceHandsAgent with the cosolver 'with_hpc_no_docker' profile
(launches thes_mcp/third_party/hpc/mcp_server.py in-process, materialized by a team install
from sciencehands-awesome-contrib — no Docker) and drops into
a chat loop so you can iterate on NERSC MCP tool calls without re-launching.

Usage:
    cd /Users/pana982/theseus/sh2
    source .venv/bin/activate
    source secrets.env
    python tests/agents/hpc_mcp_chat.py [--llm MODEL] [--dry-run]

    printf '%s\n' 'Call hpc_user_info and report my $SCRATCH path.' | python tests/agents/hpc_mcp_chat.py

Type 'exit', 'quit', or Ctrl+C to leave.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import select
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule

from openhands.sdk import LLM, Conversation
from openhands.sdk.conversation.visualizer import DefaultConversationVisualizer
from openhands.sdk.event.base import Event

from sciencehands.common import load_yaml
from sciencehands.agents import ScienceHandsAgent

# ── Paths ─────────────────────────────────────────────────────────────────────
_HERE = Path(__file__).resolve().parent
PROJECT_ROOT = _HERE.parent.parent  # sh2/
SECRETS_PATH = PROJECT_ROOT / "secrets.env"

# ── Args ──────────────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser(description="Interactive HPC MCP chat")
parser.add_argument("--llm", default="", help="LLM model string (overrides LLM_MODEL env var)")
parser.add_argument("--role", default="cosolver", help="Agent role (default: cosolver)")
parser.add_argument("--config", default="default.yaml", help="Config filename under sciencehands/agents/config/<role>/")
parser.add_argument("--profile", default="with_hpc_no_docker", help="MCP profile inside the config YAML")
parser.add_argument("--dry-run", action="store_true", help="Init agent and print MCP config; exit without chatting.")
args = parser.parse_args()

# ── Credentials & logging ─────────────────────────────────────────────────────
#load_dotenv(SECRETS_PATH if SECRETS_PATH.exists() else None)

LOGS_DIR = PROJECT_ROOT / "logs"
LOGS_DIR.mkdir(exist_ok=True)
RUN_ID = datetime.now().strftime("%Y%m%d_%H%M%S")
LOG_FILE = LOGS_DIR / f"{RUN_ID}_hpc_mcp_chat.log"
STEPS_LOG = LOGS_DIR / f"{RUN_ID}_hpc_mcp_steps.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_FILE), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

console = Console()


class FileLoggingVisualizer(DefaultConversationVisualizer):
    def __init__(self, log_file: str, **kwargs):
        super().__init__(**kwargs)
        self.file_console = Console(file=open(log_file, "w"), width=120, force_terminal=False)

    def on_event(self, event: Event) -> None:
        super().on_event(event)
        output = self._create_event_block(event)
        if output:
            self.file_console.print(output)


# ── Load config and build agent ───────────────────────────────────────────────
config_path = PROJECT_ROOT / "sciencehands" / "agents" / "config" / args.role / args.config
logger.info(f"loading config: {config_path}")
agent_config = load_yaml(config_path)
if not isinstance(agent_config, dict) or not agent_config:
    raise RuntimeError(f"Empty or invalid config at {config_path}")

agent_builder = ScienceHandsAgent(
    role=args.role,
    execution_environment=args.profile,
    project_root=str(PROJECT_ROOT),
    agent_config=agent_config,
)

mcp = agent_builder.build_mcp_config(execution_environment=args.profile)
logger.info(f"MCP config for execution_environment '{args.profile}':\n{json.dumps(mcp, indent=2)}")

llm_model = args.llm or os.getenv("LLM_MODEL", "bedrock/us.anthropic.claude-sonnet-4-5-20250929-v1:0")
logger.info(f"LLM model: {llm_model}")
llm = LLM(
    model=llm_model,
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL"),
)

agent = agent_builder.create(llm=llm)
logger.info(f"Agent tools: {[t.name for t in agent.tools]}")

if args.dry_run:
    console.print("[green]Dry run OK.[/green]")
    console.print(f"  Role    : {args.role}")
    console.print(f"  Profile : {args.profile}")
    console.print(f"  Tools   : {[t.name for t in agent.tools]}")
    console.print(f"  MCP     : {list((mcp or {}).get('mcpServers', {}).keys())}")
    sys.exit(0)

# ── Conversation ──────────────────────────────────────────────────────────────
visualizer = FileLoggingVisualizer(log_file=str(STEPS_LOG))
conversation = Conversation(agent=agent, workspace=str(PROJECT_ROOT), visualizer=visualizer)

logger.info(f"Run ID: {RUN_ID}  |  Logs: {LOGS_DIR}")

console.print(Rule("[bold cyan]NERSC MCP Chat[/bold cyan]"))
console.print(
    Panel(
        "[dim]Chat with the cosolver agent wired to the NERSC MCP server.\n"
        "Tools available: hpc_user_info, hpc_module_avail, hpc_write_file,\n"
        "slurm_submit, slurm_status, slurm_command.\n\n"
        "Try:  [bold]Call hpc_user_info and report my $SCRATCH path.[/bold]\n\n"
        "Type [bold]exit[/bold] / [bold]quit[/bold] or press [bold]Ctrl+C[/bold] to end.[/dim]",
        border_style="cyan",
    )
)


def _next_line() -> str:
    sys.stdout.write("\n\033[1;32mYou:\033[0m ")
    sys.stdout.flush()
    ready, _, _ = select.select([sys.stdin], [], [], 600)
    if ready:
        line = sys.stdin.readline()
        if not line:
            raise EOFError
        return line.strip()
    return ""


try:
    while True:
        try:
            user_input = _next_line()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Session ended.[/dim]")
            break

        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit"):
            console.print("[dim]Goodbye![/dim]")
            break

        logger.info(f"User: {user_input}")
        console.print(Rule("[dim]Agent thinking…[/dim]", style="dim"))
        conversation.send_message(user_input)
        conversation.run()
        console.print(Rule("[dim]Agent done[/dim]", style="dim"))

except Exception as e:
    logger.exception(f"Unexpected error: {e}")
    console.print(f"[bold red]Error:[/bold red] {e}")

finally:
    console.print(f"\n[dim]Steps log → {STEPS_LOG}[/dim]")
    console.print(f"[dim]Chat log  → {LOG_FILE}[/dim]")
    logger.info("NERSC MCP chat session completed")
