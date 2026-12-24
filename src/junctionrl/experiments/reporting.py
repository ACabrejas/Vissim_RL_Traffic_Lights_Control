"""Summarize raw held-out measurements as paired descriptive differences."""

from statistics import mean

from .storage import (
    SCHEMA_VERSION, latest_checkpoint, lock_run, manifest, policy_directory, read_json, validate_measurements, write_json,
)


METRICS = (
    "scheduled", "inserted", "arrived", "mean_queue_vehicles", "mean_side_queue_vehicles",
    "mean_arrival_time_loss_s", "mean_arrival_wait_s", "mean_arrival_travel_time_s",
    "vehicle_time_loss_s", "vehicle_wait_s", "stops", "teleports", "colliding_vehicles",
    "blocked_internal_link_seconds",
)


def _summarize(values):
    if not values:
        return {"pairs": 0, "mean_delta": None, "min_delta": None, "max_delta": None}
    return {
        "pairs": len(values), "mean_delta": mean(values),
        "min_delta": min(values), "max_delta": max(values),
    }


def _differences(pairs, seed, baseline):
    deltas = {}
    for metric in METRICS:
        values = []
        present = False
        for pair in pairs:
            learned = pair["policies"][seed]
            reference = pair["baselines"][baseline]
            if metric in learned and metric in reference:
                present = True
                if learned[metric] is not None and reference[metric] is not None:
                    values.append(learned[metric] - reference[metric])
        if present:
            deltas[metric] = _summarize(values)
    return deltas


def report(run):
    with lock_run(run):
        config = manifest(run)["config"]
        source = run / "evaluation.json"
        if not source.is_file():
            raise ValueError("Run evaluate before generating a report")
        evaluation = read_json(source)
        verified = validate_measurements(config, "evaluation", evaluation)
        pairs = evaluation["pairs"]
        summaries = []
        for policy_seed in config["training"]["policy_seeds"]:
            seed = str(policy_seed)
            path, state = latest_checkpoint(policy_directory(run, seed))
            if path is None or path.name != evaluation["checkpoints"][seed]:
                raise ValueError("The checkpoints changed. Run evaluate again before report.")
            summaries.append({
                "policy_seed": policy_seed, "checkpoint": path.name,
                "completed_episodes": state["completed_episodes"], "decisions": state["decisions"],
                "overshoot_episodes": state["overshoot_episodes"],
                "partial_episode_decisions": state["partial_episode_decisions"],
                "discarded_decisions_on_resume": state["discarded_decisions_on_resume"],
                "paired_differences": {
                    baseline: _differences(pairs, seed, baseline) for baseline in ("fixed", "queue")
                },
            })
        output = {
            "schema_version": SCHEMA_VERSION,
            "environment": config["environment"],
            "algorithm": config["algorithm"]["name"],
            "requested_episodes": config["training"]["episodes"],
            "all_policies_at_least_1500_episodes": all(item["completed_episodes"] >= 1500 for item in summaries),
            "evaluation_traffic_seeds": config["evaluation"]["traffic_seeds"],
            "routes_verified": verified,
            "policies": summaries,
            "raw_measurements": str(source),
        }
        from .dashboard import build, read_run
        policies = list(read_run(run))
        build(policies, run / "report.html")
        output["figures"] = _summary(run, config, policies, output)
        write_json(run / "report.json", output)
        from .receipts import record_report
        record_report(run, output["figures"])
    return output


def _summary(run, config, policies, output):
    files = []
    lines = [f"# {config['algorithm']['name']} on {config['environment']['scenario']}", "",
             "[Interactive report](report.html) · [Paired data](report.csv) · [Configuration](manifest.json)",
             "", f"{len(policies)} learner seeds and {len(output['evaluation_traffic_seeds'])} matched traffic draws per learner.",
             ("Each comparison uses identical SUMO route files." if output["routes_verified"]
              else "Scheduled counts match. Route identity is unverified for this run."),
             "A negative time loss difference favours the learner.",
             "Inspect unfinished trips and admission before comparing travel times.", ""]
    summaries = {s["policy_seed"]: s for s in output["policies"]}
    for p in policies:
        summary = summaries[p["seed"]]
        folder = f"policies/{p['seed']}"
        lines += [f"## Learner {p['seed']}", "",
                  f"[Checkpoint]({folder}/checkpoints/{p['checkpoint']}/model.zip)"]
        if (run / folder / "experience").is_dir():
            lines.append(f"[Experience]({folder}/experience/)")
        if p["resources"]:
            lines.append(" · ".join(f"{k.replace('_', ' ')} = {v:,.2f}" for k, v in p["resources"].items()))
        for key, values in summary["paired_differences"].items():
            delta = values.get("vehicle_time_loss_s", {}).get("mean_delta")
            if delta is not None:
                lines.append(f"Mean time loss difference against {key} was {delta:,.2f} vehicle-seconds.")
        if not p["diagnostics"]:
            lines.append("No optimiser updates were recorded. Check the training budget and learning start.")
        for field, warning in (("teleports", "teleports"), ("colliding_vehicles", "collisions")):
            if any(p["evaluation"].get(field, [])):
                lines.append(f"Inspect the evaluation for {warning}.")
        lines.append("")
    try:
        from .figures import draw
        files = draw(policies, run)
    except ModuleNotFoundError as error:
        if error.name != "matplotlib":
            raise
        lines.append("Install matplotlib for automatic SVG files. The HTML also exports SVG.")
    lines += [f"- [{file}]({file})" for file in files]
    (run / "summary.md").write_text("\n\n".join(filter(None, lines)) + "\n", encoding="utf-8")
    return files
