"""Summarize raw held-out measurements as paired descriptive differences."""

from statistics import mean

from .evidence import accounting
from .storage import (
    SCHEMA_VERSION, latest_checkpoint, lock_run, manifest, policy_directory, read_json, validate_measurements, write_json,
)


METRICS = (
    "scheduled", "inserted", "arrived", "mean_queue_vehicles", "mean_side_queue_vehicles",
    "mean_arrival_time_loss_s", "mean_arrival_wait_s", "mean_arrival_travel_time_s",
    "vehicle_time_loss_s", "vehicle_wait_s", "stops", "teleports", "colliding_vehicles",
    "blocked_internal_link_seconds",
)


def _service(metrics):
    """Keep the service population beside measurements that exclude denied entry."""
    keys = ("scheduled", "inserted", "arrived", "vehicle_time_loss_s", "mean_queue_vehicles",
            "teleports", "colliding_vehicles", "inserted_departure_delay_vehicle_seconds",
            "pending_departure_delay_vehicle_seconds", "accrued_system_time_vehicle_seconds",
            "mean_arrival_time_loss_s", "recorded_removals_without_arrival",
            "accrued_system_time_per_scheduled_vehicle_seconds")
    return {**{key: metrics.get(key) for key in keys}, **accounting(metrics)}


def service_by_draw(pairs):
    return [
        {"traffic_seed": row["traffic_seed"], **{
            group: {key: _service(metrics) for key, metrics in row[group].items()}
            for group in ("policies", "baselines")
        }}
        for row in pairs
    ]


def dropout_by_draw(pairs):
    """Keep same-checkpoint fault contrasts separate from controller contrasts."""
    output = []
    for pair in pairs:
        if "dropout" not in pair:
            continue
        fault = pair["dropout"]
        groups = {}
        for group in ("policies", "baselines"):
            groups[group] = {}
            for name, measured in fault[group].items():
                clean = _service(pair[group][name])
                observed = _service(measured)
                delta = {metric: observed[metric] - value for metric, value in clean.items()
                         if value is not None and observed[metric] is not None}
                groups[group][name] = dict(clean=clean, dropout=observed, dropout_minus_clean=delta)
        output.append(dict(traffic_seed=pair["traffic_seed"], interval_s=fault["interval_s"], **groups))
    return output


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


def validate_contrasts(evaluation, report):
    """Check every claimed contrast, allowing older reports without summaries."""
    pairs = evaluation["pairs"]
    for item in report["policies"]:
        seed = str(item["policy_seed"])
        if "paired_differences" not in item and "evidence_version" not in report:
            continue
        expected = {key: _differences(pairs, seed, key) for key in pairs[0]["baselines"]}
        if (item["checkpoint"] != evaluation["checkpoints"][seed]
                or item.get("paired_differences") != expected):
            raise ValueError("Report summary disagrees with raw evaluation rows")


def validate_summary(config, evaluation, output):
    """Recompute the claims readers use, including after moving a run."""
    verified = validate_measurements(config, "evaluation", evaluation)
    pairs = evaluation["pairs"]
    learners = config["training"]["policy_seeds"]
    if (output["environment"] != config["environment"] or output["algorithm"] != config["algorithm"]["name"]
            or output["requested_episodes"] != config["training"]["episodes"]
            or output["routes_verified"] is not verified
            or output["evaluation_traffic_seeds"] != config["evaluation"]["traffic_seeds"]
            or [item["policy_seed"] for item in output["policies"]] != learners):
        raise ValueError("Report summary differs from the run definition")
    if output.get("evidence_version") == 1:
        if output["service_by_draw"] != service_by_draw(pairs) or output["independent_learner_seeds"] != len(learners):
            raise ValueError("Reported traffic service or learner count differs from raw evidence")
    protocol = evaluation.get("evaluation_protocol", {})
    if (output.get("evaluation_protocol", {}) != protocol
            or output.get("dropout_by_draw", []) != dropout_by_draw(pairs)):
        raise ValueError("Reported evaluation protocol or dropout contrasts differ from raw evidence")
    validate_contrasts(evaluation, output)


def report(run):
    with lock_run(run):
        config = manifest(run)["config"]
        source = run / "evaluation.json"
        if not source.is_file():
            raise ValueError("Run evaluate before generating a report")
        evaluation = read_json(source)
        verified = validate_measurements(config, "evaluation", evaluation)
        pairs = evaluation["pairs"]
        from .dashboard import build, read_run
        policies = list(read_run(run))
        summaries = []
        for policy_seed in config["training"]["policy_seeds"]:
            seed = str(policy_seed)
            path, state = latest_checkpoint(policy_directory(run, seed))
            if path is None or path.name != evaluation["checkpoints"][seed]:
                raise ValueError("The checkpoints changed. Run evaluate again before report.")
            summaries.append({
                "policy_seed": policy_seed, "checkpoint": path.name,
                "completed_episodes": state["completed_episodes"], "decisions": state["decisions"],
                "native_update_counter": state.get("optimizer_updates"),
                "overshoot_episodes": state["overshoot_episodes"],
                "partial_episode_decisions": state["partial_episode_decisions"],
                "discarded_decisions_on_resume": state["discarded_decisions_on_resume"],
                "paired_differences": {
                    baseline: _differences(pairs, seed, baseline) for baseline in pairs[0]["baselines"]
                },
            })
        output = {
            "schema_version": SCHEMA_VERSION,
            "evidence_version": 1,
            "environment": config["environment"],
            "algorithm": config["algorithm"]["name"],
            "requested_episodes": config["training"]["episodes"],
            # Retained for 0.3 readers. This boolean carries no scientific judgement.
            "all_policies_at_least_1500_episodes": all(item["completed_episodes"] >= 1500 for item in summaries),
            "independent_learner_seeds": len(summaries),
            "checkpoint_validation_rows": sum(len(p["checkpoints"]) for p in policies),
            "service_by_draw": service_by_draw(pairs),
            "evaluation_traffic_seeds": config["evaluation"]["traffic_seeds"],
            "routes_verified": verified,
            "policies": summaries,
            "raw_measurements": source.name,
        }
        if "evaluation_protocol" in evaluation:
            output["evaluation_protocol"] = evaluation["evaluation_protocol"]
        if contrasts := dropout_by_draw(pairs):
            output["dropout_by_draw"] = contrasts
        build(policies, run / "report.html")
        comparison = []
        if evaluation.get("evaluation_protocol"):
            try:
                from .comparison_figure import write_comparison

                comparison = write_comparison(run, manifest(run), evaluation)
            except ModuleNotFoundError as error:
                if error.name != "matplotlib":
                    raise
        output["figures"] = _summary(run, config, policies, output, comparison)
        write_json(run / "report.json", output)
        from .receipts import record_report
        record_report(run, output["figures"], evidence_version=output["evidence_version"])
    return output


def _summary(run, config, policies, output, comparison=()):
    files = list(comparison)
    lines = [f"# {config['algorithm']['name']} on {config['environment']['scenario']}", "",
             "[Interactive report](report.html) · [Paired data](report.csv) · [Configuration](manifest.json)",
             "", f"{len(policies)} learner seeds and {len(output['evaluation_traffic_seeds'])} matched traffic draws per learner.",
             ("Each comparison uses identical SUMO route files." if output["routes_verified"]
              else "Scheduled counts match. Route identity is unverified for this run."),
             "Differences subtract the reference from the learner. Vehicles that never enter contribute "
             "no in-network loss. A lower loss can accompany fewer admissions or arrivals.",
             "Each learner saw the same evaluation draws. Repeated draws measure traffic variability "
             "within a learner. Independent training seeds measure variation between learners.",
             "## Service at the episode boundary"]
    table = ["| Traffic seed | Controller | Scheduled | Entered | Arrived | Never entered | Entered without arrival | Mean queue (vehicles) | In-network loss (vehicle-seconds) |",
             "|---:|:---|---:|---:|---:|---:|---:|---:|---:|"]
    for draw in output["service_by_draw"]:
        for group in ("policies", "baselines"):
            for key, metrics in draw[group].items():
                label = f"Learner {key}" if group == "policies" else key
                values = [metrics[field] for field in ("scheduled", "inserted", "arrived", "not_inserted",
                          "inserted_without_arrival", "mean_queue_vehicles", "vehicle_time_loss_s")]
                cells = ["—" if value is None else f"{value:,.2f}" if isinstance(value, float)
                         else str(value) for value in values]
                table.append(f"| {draw['traffic_seed']} | {label} | " + " | ".join(cells) + " |")
    lines.append("\n".join(table))
    if faults := output.get("dropout_by_draw"):
        lines.append("## Detector dropout")
        lines.append("Dropout and clean cases use the same checkpoint, traffic and observation window. "
                     "The table reports dropout minus clean for controllers reading the affected lane queue. "
                     "Inspect `report.json` for the full paired counts and the reviewed fault schedule.")
        table = ["| Traffic seed | Controller | Fault interval (s) | Change in queue (vehicles) | Change in entered | Change in arrived |",
                 "|---:|:---|:---|---:|---:|---:|"]
        for draw in faults:
            start, end = draw["interval_s"]
            for group in ("policies", "baselines"):
                for key, row in draw[group].items():
                    label = f"Learner {key}" if group == "policies" else key
                    delta = row["dropout_minus_clean"]
                    cells = [f"{delta[field]:+,.2f}" if field in delta else "—"
                             for field in ("mean_queue_vehicles", "inserted", "arrived")]
                    table.append(f"| {draw['traffic_seed']} | {label} | {start}–{end} | " + " | ".join(cells) + " |")
        lines.append("\n".join(table))
    summaries = {s["policy_seed"]: s for s in output["policies"]}
    for p in policies:
        summary = summaries[p["seed"]]
        folder = f"policies/{p['seed']}"
        lines += [f"## Learner {p['seed']}", "",
                  f"{summary['completed_episodes']} episodes, {summary['decisions']} decisions and "
                  f"{len(p['checkpoints'])} retained checkpoint validation scores.",
                  f"[Checkpoint]({folder}/checkpoints/{p['checkpoint']}/model.zip)"]
        if (run / folder / "experience").is_dir():
            lines.append(f"[Experience]({folder}/experience/)")
        if p["resources"]:
            lines.append(" · ".join(f"{k.replace('_', ' ')} = {v:,.2f}" for k, v in p["resources"].items()))
        for key, values in summary["paired_differences"].items():
            delta = values.get("vehicle_time_loss_s", {}).get("mean_delta")
            if delta is not None:
                lines.append(f"Mean time loss difference against {key} was {delta:,.2f} vehicle-seconds.")
        updates = summary["native_update_counter"]
        if updates == 0:
            lines.append("The learner reported zero updates. Check the training budget and learning start.")
        elif updates is not None:
            lines.append(f"The algorithm’s native update counter reached {updates:,}. "
                         "Algorithms count updates differently. Inspect validation scores for evidence of learning.")
        if not p["diagnostics"]:
            lines.append("Optimisation history was unavailable.")
        for field, warning in (("teleports", "teleports"), ("colliding_vehicles", "collisions")):
            if any(p["evaluation"].get(field, [])):
                lines.append(f"Inspect the evaluation for {warning}.")
        lines.append("")
    try:
        from .figures import draw
        files.extend(draw(policies, run))
    except ModuleNotFoundError as error:
        if error.name != "matplotlib":
            raise
        lines.append("Install matplotlib for automatic SVG files. The HTML also exports SVG.")
    lines += [f"- [{file}]({file})" for file in files]
    (run / "summary.md").write_text("\n\n".join(filter(None, lines)) + "\n", encoding="utf-8")
    return files
