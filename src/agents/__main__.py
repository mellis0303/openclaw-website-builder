"""Unified OpenClaw agent runner."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import logging

from src.config import settings

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)

AGENTS = {
    "scout": "src.agents.scout:ScoutAgent",
    "intel": "src.agents.intel:IntelAgent",
    "builder": "src.agents.builder:BuilderAgent",
    "outreach": "src.agents.outreach:OutreachAgent",
    "closer": "src.agents.closer:CloserAgent",
    "payments": "src.agents.payments:PaymentsAgent",
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an OpenClaw agent")
    parser.add_argument("--agent", required=True, choices=sorted(AGENTS.keys()))
    args = parser.parse_args()

    module_path, class_name = AGENTS[args.agent].rsplit(":", 1)
    module = importlib.import_module(module_path)
    agent_class = getattr(module, class_name)
    agent = agent_class()
    asyncio.run(agent.start())


if __name__ == "__main__":
    main()
