"""Compare fixed and actuated signals across four isolated SUMO layouts."""

import argparse
import json
import os
import sys
from contextlib import redirect_stdout
from dataclasses import asdict
from html import escape
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from statistics import mean

from junctionrl.control import TwoStageTiming
from junctionrl.demand import APPROACHES, PROFILES
from junctionrl.experiment import actuated, evaluate
from junctionrl.scenarios import SCENARIOS
from junctionrl.sumo import MAX_SEED


DURATION_S = 1200
EVALUATION_SEEDS = (2401, 2402, 2403)
REGIMES = ("arterial", "near_saturation")
TIMING = TwoStageTiming(maximum_green_s=45)
LABELS = {
    "single_cross": "Straight cross",
    "short_blocks": "Short blocks",
    "right_turns": "Right turns",
    "arterial_lanes": "Two N/S lanes",
}
METRICS = (
    "mean_queue_vehicles", "vehicle_time_loss_s", "arrived", "uninserted",
    "unfinished_in_network", "clearance_s", "stage_switches", "max_occupied_red_s",
)


def measure(policy, *, scenario, regime, seed, duration):
    metrics = evaluate(policy, seed=seed, duration=duration, timing=TIMING,
                       demand=PROFILES[regime], scenario=scenario, detailed=True)
    return {
        **metrics,
        "uninserted": metrics["scheduled"] - metrics["inserted"],
        "unfinished_in_network": metrics["inserted"] - metrics["arrived"],
        "clearance_s": duration - sum(metrics["green_seconds_by_axis"].values()),
        "max_occupied_red_s": max(metrics["max_occupied_red_s_by_axis"].values()),
    }


def compare_layouts(*, scenarios=tuple(LABELS), regimes=REGIMES,
                    evaluation_seeds=EVALUATION_SEEDS, duration=DURATION_S):
    seeds = tuple(evaluation_seeds)
    if not seeds or any(type(seed) is not int or not 0 <= seed <= MAX_SEED for seed in seeds):
        raise ValueError(f"Provide seeds that are integers between 0 and {MAX_SEED}.")
    if len(set(seeds)) != len(seeds):
        raise ValueError("Provide distinct evaluation seeds.")
    if type(duration) is not int or duration < 1:
        raise ValueError("Duration must be a positive integer number of seconds.")

    backend = os.environ.get("RL_TSC_BACKEND", "libsumo" if os.name == "nt" else "traci")
    cells = []
    layouts = {}
    for scenario in scenarios:
        layout = SCENARIOS[scenario]
        layouts[scenario] = {
            "label": LABELS[scenario],
            "arm_length_m": layout.arm_length_m,
            "inbound_lane_counts": dict(zip(APPROACHES, map(len, layout.lanes_by_approach), strict=True)),
            "right_turn_share": layout.right_turn_share,
        }
        for regime in regimes:
            pairs = []
            for seed in seeds:
                fixed = measure(None, scenario=scenario, regime=regime, seed=seed, duration=duration)
                adaptive = measure(actuated, scenario=scenario, regime=regime, seed=seed, duration=duration)
                pairs.append({
                    "seed": seed,
                    "fixed": fixed,
                    "actuated": adaptive,
                    "actuated_minus_fixed": {key: adaptive[key] - fixed[key] for key in METRICS},
                })
            summary = {}
            for key in METRICS:
                values = [pair["actuated_minus_fixed"][key] for pair in pairs]
                summary[key] = {"mean": mean(values), "min": min(values), "max": max(values)}
            cells.append({"scenario": scenario, "regime": regime, "pairs": pairs,
                          "actuated_minus_fixed": summary})

    try:
        sumo_version = version("eclipse-sumo")
    except PackageNotFoundError:
        sumo_version = None
    return {
        "schema_version": 1,
        "backend": backend,
        "backend_package_version": version(backend),
        "eclipse_sumo_package_version": sumo_version,
        "episode_duration_s": duration,
        "time_to_teleport_s": -1,
        "timing": asdict(TIMING),
        "evaluation_seeds": list(seeds),
        "layouts": layouts,
        "demand_hourly_rates_by_approach": {
            regime: PROFILES[regime].hourly_rates_by_approach for regime in regimes
        },
        "cells": cells,
    }


def queue_chart(result):
    """Draw paired queue means and observed seed ranges on a common scale."""
    cells = result["cells"]
    regimes = tuple(result["demand_hourly_rates_by_approach"])
    ranges = [cell["actuated_minus_fixed"]["mean_queue_vehicles"] for cell in cells]
    low = min(0, *(values["min"] for values in ranges))
    high = max(0, *(values["max"] for values in ranges))
    padding = max((high - low) * 0.05, 0.01)
    low, high = low - padding, high + padding
    plot_left, plot_right = 164, 605

    def x(value):
        return plot_left + (value - low) / (high - low) * (plot_right - plot_left)

    height = 112 + 26 * len(cells) + 33 * len(regimes)
    title = "Mean queue difference across layouts"
    description = (
        "Actuated minus fixed in vehicles. Each dot is the mean across evaluation seeds. "
        "Each line shows the observed minimum to maximum. Values below zero favor actuated control."
    )
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 {height}" role="img"'
        ' aria-labelledby="title description">',
        f'<title id="title">{title}</title>',
        f'<desc id="description">{description}</desc>',
        f'<rect width="800" height="{height}" fill="#fff"/>',
        '<g font-family="Arial, sans-serif" fill="#17242c">',
        f'<text x="20" y="32" font-size="23" font-weight="bold">{title}</text>',
        '<text x="20" y="58" font-size="14">Actuated minus fixed in vehicles · '
        'dot shows the mean · line shows the seed range</text>',
        f'<path d="M{x(0):.2f} 98 V{height - 35}" stroke="#677786" stroke-dasharray="4 3"/>',
        f'<text x="{x(0):.2f}" y="90" text-anchor="middle" font-size="13">0</text>',
        '<text x="627" y="90" font-size="13" font-weight="bold">Mean [min, max]</text>',
    ]
    y = 105
    for regime in regimes:
        svg.append(f'<text x="20" y="{y}" font-size="15" font-weight="bold">'
                   f'{escape(regime.replace("_", " ").capitalize())}</text>')
        y += 25
        for cell, values in zip(cells, ranges, strict=True):
            if cell["regime"] != regime:
                continue
            label = result["layouts"][cell["scenario"]]["label"]
            lower, upper = x(values["min"]), x(values["max"])
            formatted = f'{values["mean"]:+.2f} [{values["min"]:+.2f}, {values["max"]:+.2f}]'
            svg.extend([
                f'<text x="20" y="{y + 5}" font-size="14">{escape(label)}</text>',
                f'<path d="M{lower:.2f} {y} H{upper:.2f}" stroke="#366c83" stroke-width="3"/>',
                f'<circle cx="{x(values["mean"]):.2f}" cy="{y}" r="5" fill="#153e54"/>',
                f'<text x="627" y="{y + 5}" font-size="13">{formatted}</text>',
            ])
            y += 26
        y += 8
    svg.extend([
        f'<text x="20" y="{height - 14}" font-size="13">'
        'Negative values indicate fewer queued vehicles with actuated control.</text>',
        '</g></svg>',
    ])
    return "\n".join(svg) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=LABELS, help="run only this layout")
    parser.add_argument("--regime", choices=REGIMES, help="run only this demand regime")
    parser.add_argument("--duration", type=int, default=DURATION_S, help="episode length in seconds")
    parser.add_argument("--eval-seeds", type=int, nargs="+", default=EVALUATION_SEEDS)
    parser.add_argument("--output", type=Path, help="write JSON here instead of stdout")
    parser.add_argument("--chart", type=Path, help="write an SVG of the queue differences")
    args = parser.parse_args(argv)
    try:
        with redirect_stdout(sys.stderr):
            result = compare_layouts(
                scenarios=(args.scenario,) if args.scenario else tuple(LABELS),
                regimes=(args.regime,) if args.regime else REGIMES,
                evaluation_seeds=args.eval_seeds,
                duration=args.duration,
            )
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    payload = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output is None:
        sys.stdout.write(payload)
    else:
        args.output.write_text(payload, encoding="utf-8")
    if args.chart is not None:
        args.chart.write_text(queue_chart(result), encoding="utf-8")


if __name__ == "__main__":
    main()
