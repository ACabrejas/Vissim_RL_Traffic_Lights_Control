"""Plot recorded corridor results. No simulator or trained model is needed."""

from collections import defaultdict
from json import dumps
from statistics import mean

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection


def progression(run):
    """Overlay southbound trajectories on the signals vehicles encountered."""
    if not run.get("samples") or not run["stop_lines_m"]:
        raise ValueError("Record a corridor (two or more junctions) with trace=True.")
    samples = run["samples"]
    stops = run["stop_lines_m"]
    fig, (space, heat) = plt.subplots(2, 1, figsize=(10, 5.6), sharex=True,
                                      height_ratios=[3, 1], layout="constrained")
    fig.suptitle(f"{run['scenario']}  /  {run['policy']}  /  {run['demand']}  /  seed {run['seed']}",
                 ha="left", x=0.07, weight="bold")
    tracks = defaultdict(list)
    bands = defaultdict(list)
    for t, sample in enumerate(samples):
        for vehicle, distance in sample["positions"].items():
            tracks[vehicle].append((t + 1, distance))
        for y, signal in zip(stops, sample["signals"], strict=True):
            colour = {"G0": "#008365", "Y0": "#e49e20"}.get(signal, "#b55052")
            bands[colour].append([(t, y), (t + 1, y)])
    space.add_collection(LineCollection(list(tracks.values()), colors="#253f64",
                                        linewidths=0.9, alpha=0.65))
    for colour, segments in bands.items():
        space.add_collection(LineCollection(segments, colors=colour, linewidths=4))
    space.autoscale_view()
    space.set_xlim(0, len(samples))
    space.set_ylabel("Southbound distance (m)")
    space.set_title("Vehicle paths and stop lines   /   green, amber and red for southbound traffic",
                    loc="left", fontsize=10)
    grid = list(zip(*(sample["queues"] for sample in samples), strict=True))
    image = heat.imshow(grid, aspect="auto", interpolation="nearest", cmap="Blues", vmin=0,
                        extent=(0, len(samples), len(stops) - 0.5, -0.5))
    heat.set_yticks(range(len(stops)), [f"J{i + 1}" for i in range(len(stops))])
    heat.set_xlabel("Elapsed time (s)")
    heat.set_title("Halted vehicles on all approaches", loc="left", fontsize=10)
    fig.colorbar(image, ax=[space, heat], location="bottom", fraction=0.035, aspect=55)
    return fig


def queue_differences(runs, baseline="fixed"):
    """Show every matched difference and its mean, with one dot per traffic seed."""
    groups = defaultdict(dict)
    settings = set()
    plans = {}
    for run in runs:
        settings.add((run["scenario"], dumps(run["demand"], sort_keys=True), run["duration_s"],
                      run["spacing_m"], run["metrics"]["simulator_version"]))
        plan = dumps((run["offsets_s"], run["greens_s"]))
        if plans.setdefault(run["policy"], plan) != plan:
            raise ValueError("Keep offsets and green lengths constant within each policy.")
        values = groups[run["policy"]]
        if run["seed"] in values:
            raise ValueError("Duplicate policy and seed.")
        values[run["seed"]] = run["metrics"]["mean_queue_vehicles"]
    ref = groups.get(baseline)
    if len(settings) != 1 or not ref or len(groups) < 2 or any(g.keys() != ref.keys() for g in groups.values()):
        raise ValueError("Use identical conditions and seeds for the baseline and every comparison.")
    fig, ax = plt.subplots(figsize=(8, 3), layout="constrained")
    ax.axvline(0, color="#8593a4", lw=1)
    labels = [name for name in groups if name != baseline]
    for i, name in enumerate(labels):
        deltas = [groups[name][seed] - ref[seed] for seed in ref]
        ax.hlines(i, min(deltas), max(deltas), color="#9cbbce")
        ax.scatter(deltas, [i] * len(deltas), color="#375d87", alpha=0.65)
        ax.scatter(mean(deltas), i, color="#dd6c29", marker="D", zorder=3)
    ax.set_yticks(range(len(labels)), labels)
    ax.set_xlabel(f"Mean halted vehicles minus {baseline} (vehicles)")
    ax.set_title("Paired differences   /   dots show seeds, diamonds show means", loc="left")
    return fig


def training_curve(report):
    """Plot raw returns, including the effects of varying training traffic."""
    returns = report["training_returns"]
    if not returns:
        raise ValueError("Train for at least one complete episode.")
    fig, ax = plt.subplots(figsize=(8, 3), layout="constrained")
    ax.plot(range(1, len(returns) + 1), returns, ".-", color="#196b64")
    ax.set(xlabel="Completed training episode", ylabel="Episode return")
    return fig
