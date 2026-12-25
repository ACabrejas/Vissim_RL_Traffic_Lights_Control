"""Regenerate the held-out controller figure and its paired source rows."""

import csv
from pathlib import Path


def write_comparison(run: Path, manifest, evaluation):
    """Read evaluated checkpoints only. Model loading and simulation are unnecessary."""
    from matplotlib import rc_context
    from matplotlib.backends.backend_svg import FigureCanvasSVG
    from matplotlib.figure import Figure

    config = manifest["config"]
    pairs = evaluation["pairs"]
    groups = ("policies", "baselines")
    labels = {key: f"Learner {key}" for key in pairs[0]["policies"]}
    labels.update(fixed="Fixed", queue="Queue", webster="Webster",
                  detector_actuated="Detector-actuated", max_pressure="Max-pressure")
    rows = []
    for pair in pairs:
        conditions = [("clean", pair)]
        if "dropout" in pair:
            conditions.append(("dropout", pair["dropout"]))
        for condition, measured in conditions:
            interval = measured.get("interval_s", [])
            for group in groups:
                for key, data in measured[group].items():
                    bench = data.get("benchmark", {})
                    rows.append(dict(
                        condition=condition, traffic_seed=pair["traffic_seed"], controller=labels[key],
                        checkpoint=evaluation["checkpoints"].get(key, ""), routes_sha256=data["routes_sha256"],
                        source_commit=(manifest.get("source_revision") or {}).get("commit", ""),
                        scenario=config["environment"]["scenario"],
                        duration_s=config["environment"]["duration_s"],
                        fault_start_s=interval[0] if interval else "", fault_end_s=interval[1] if interval else "",
                        network_sha256=bench.get("source_net_sha256", ""),
                        demand_source_sha256=bench.get("source_routes_sha256", ""),
                        scheduled=data["scheduled"], entered=data["inserted"], arrived=data["arrived"],
                        mean_queue_vehicles=data["mean_queue_vehicles"],
                        in_network_loss_vehicle_seconds=data["vehicle_time_loss_s"],
                    ))
    csv_path = run / "comparison.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)

    controllers = list(dict.fromkeys(row["controller"] for row in rows))
    positions = {name: i for i, name in enumerate(controllers)}
    traffic = list(dict.fromkeys(row["traffic_seed"] for row in rows))
    with rc_context({"svg.hashsalt": "junctionrl-comparison-v1", "svg.fonttype": "none"}):
        figure = Figure(figsize=(9, 5.5), layout="constrained")
        FigureCanvasSVG(figure)
        axes = figure.subplots(2, 1, sharex=True)
        for axis, field, unit in zip(axes, ("mean_queue_vehicles", "arrived"),
                                     ("Mean queue (vehicles)", "Recorded arrivals (vehicles)"), strict=True):
            for condition, marker, offset, color in (("clean", "o", -.12, "#176072"),
                                                      ("dropout", "^", .12, "#a94622")):
                points = [row for row in rows if row["condition"] == condition]
                if points:
                    axis.scatter([positions[row["controller"]] + offset
                                  + .08 * (traffic.index(row["traffic_seed"]) / len(traffic) - .5)
                                  for row in points], [row[field] for row in points],
                                 marker=marker, color=color, label=condition.capitalize(), alpha=.78, s=24)
            axis.grid(axis="y", alpha=.2)
            axis.set_ylabel(unit)
        axes[0].legend(frameon=False, loc="best")
        axes[-1].set_xticks(range(len(controllers)), controllers, rotation=22, ha="right")
        scenario = config["environment"]["scenario"]
        figure.suptitle(f"Held-out controller comparison · {scenario}\n"
                        f"{len(traffic)} matched traffic window(s), {config['environment']['duration_s']} s each")
        svg_path = run / "comparison.svg"
        figure.savefig(svg_path, metadata={"Date": None})
    return [csv_path.name, svg_path.name]
