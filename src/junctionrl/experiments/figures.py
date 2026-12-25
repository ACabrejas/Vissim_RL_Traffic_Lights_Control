"""Static companions to the interactive report, using its validated records."""

from pathlib import Path


def draw(policies, destination: Path):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_svg import FigureCanvasSVG

    produced = []
    def plot(filename, title, xlabel, ylabel, series, paired=False):
        series = [(name, [(x, y) for x, y in zip(xs, ys, strict=True) if y is not None])
                  for name, xs, ys in series]
        series = [(name, points) for name, points in series if points]
        if not series:
            return
        fig = Figure(figsize=(9, 4.8), layout="constrained")
        FigureCanvasSVG(fig)
        ax = fig.subplots()
        for index, (name, points) in enumerate(series):
            xs, ys = zip(*points)
            ax.plot(xs, ys, label=name, linestyle="none" if paired else ("-", "--", "-.", ":")[index // 10 % 4],
                    marker="os^Dvx+"[index % 7] if paired or len(xs) < 35 else None, lw=1.1, ms=4)
        if paired:
            ax.axhline(0, ls="--", color="#435667", lw=1, label="No difference")
        ax.grid(axis="y", alpha=.2)
        ax.set(title=title, xlabel=xlabel, ylabel=ylabel)
        ax.legend(loc="upper left", bbox_to_anchor=(1, 1), frameon=False)
        file = destination / (filename + ".svg")
        fig.savefig(file, bbox_inches="tight")
        produced.append(file.name)

    first = policies[0]
    caption = f"{first['scenario']} · {first['algorithm']} · {first['reward']}"
    for metric, axis in (("return", "Return"), ("mean_queue_vehicles", "Mean queue (vehicles)"),
                         ("vehicle_time_loss_s", "In-network time loss (vehicle-seconds)"),
                         ("inserted", "Vehicles entered"), ("arrived", "Recorded arrivals"),
                         ("switches", "Stage changes")):
        plot("training-" + metric, caption, "Training episode", axis,
             [(f"Seed {p['seed']}", p["training"]["episode"], p["training"][metric])
              for p in policies if metric in p["training"]])
    for field in ("train/loss", "train/value_loss", "train/entropy_loss", "train/approx_kl",
                  "train/clip_fraction", "train/explained_variance", "train/actor_loss",
                  "train/critic_loss", "resource/decisions_per_s", "resource/peak_process_bytes"):
        plot(field.replace("/", "-"), caption, "Training decisions", field.replace("_", " "),
             [(f"Seed {p['seed']}", p["diagnostics"]["decisions"], p["diagnostics"][field])
              for p in policies if field in p["diagnostics"]])
    for reference in first["references"]:
        for metric, suffix, axis in (
            ("vehicle_time_loss_s", "", "In-network time loss difference (vehicle-seconds)"),
            ("inserted", "-entered", "Difference in vehicles entered"),
            ("arrived", "-arrived", "Difference in recorded arrivals"),
        ):
            pairs = []
            for p in policies:
                ev, base = p["evaluation"], p["references"][reference]
                if metric in ev and metric in base:
                    diff = [a-b if a is not None and b is not None else None
                            for a, b in zip(ev[metric], base[metric], strict=True)]
                    pairs.append((f"Seed {p['seed']}", range(1, len(diff)+1), diff))
            plot("paired-" + reference + suffix, caption + " vs " + reference,
                 "Traffic draw (evaluation order)", axis, pairs, True)
    return produced
