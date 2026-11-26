"""CLI entrypoint for offline simulator evaluation."""

from __future__ import annotations

import argparse

from flagtrace_api.simulator.engine import format_evaluation_markdown, run_evaluation_suite


def main() -> None:
    parser = argparse.ArgumentParser(description="FlagTrace offline A/A and fault simulator")
    parser.add_argument("--aa", type=int, default=200, help="Number of A/A trials")
    parser.add_argument("--fault", type=int, default=100, help="Number of fault trials")
    parser.add_argument("--rps", type=int, default=40, help="Requests per second per variation")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    args = parser.parse_args()

    report = run_evaluation_suite(
        aa_trials=args.aa,
        fault_trials=args.fault,
        rps_per_variant=args.rps,
        seed=args.seed,
    )
    print(format_evaluation_markdown(report))


if __name__ == "__main__":
    main()
