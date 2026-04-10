"""CLI entry: run the launch war room and emit structured JSON."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PurpleMerit launch war room (multi-agent simulation).")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directory containing metrics.csv, feedback.json, release_notes.md (default: ./data next to CWD).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("output/launch_decision.json"),
        help="Write final JSON to this path (default: output/launch_decision.json).",
    )
    parser.add_argument("--stdout-json", action="store_true", help="Also print final JSON to stdout.")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    _setup_logging(args.verbose)
    log = logging.getLogger("war_room")

    # Optional: document env var pattern for LLM integrations (no key required for default run)
    _ = os.environ.get("OPENAI_API_KEY")
    if _:
        log.debug("OPENAI_API_KEY is set (optional integrations may use it; default pipeline is deterministic).")

    root = Path.cwd()
    data_dir = args.data_dir or (root / "data")
    if not data_dir.is_dir():
        log.error("Data directory not found: %s", data_dir)
        return 2

    from war_room.orchestrator import LaunchOrchestrator, write_output

    orch = LaunchOrchestrator(data_dir, log=log)
    result = orch.run()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_output(args.out, result)
    log.info("Wrote structured output to %s", args.out.resolve())

    if args.stdout_json:
        print(json.dumps(result, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
