"""Build a self-contained experiment report from completed runs, without ML dependencies."""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean

from .storage import read_json, manifest, latest_checkpoint, policy_directory, validate_measurements


def columns(rows):
    keys = dict.fromkeys(k for row in rows for k, v in row.items() if type(v) in (int, float))
    return {k: [row.get(k) for row in rows] for k in keys}


def validate(policies):
    if not policies:
        raise ValueError("No complete policies found")
    identities = set()
    for policy in policies:
        identity = (policy.get("run"), policy["algorithm"], policy["scenario"], policy["reward"],
                    policy["hold"], policy["seed"])
        if identity in identities:
            raise ValueError("Duplicate learner identity. Give experiment directories distinct names.")
        identities.add(identity)
        episodes = policy["training"].get("episode", [])
        if not episodes or episodes != list(range(1, len(episodes)+1)):
            raise ValueError("Expected complete training history in episode order")
        seeds = policy["evaluation"].get("traffic_seed", [])
        if not seeds or len(set(seeds)) != len(seeds) or not policy["references"]:
            raise ValueError("Expected unique evaluation seeds")
        if set(seeds).intersection(policy["training"].get("traffic_seed", [])):
            raise ValueError("Training and evaluation traffic seeds overlap")
        for baseline in policy["references"].values():
            if baseline["traffic_seed"] != seeds or baseline.get("scheduled") != policy["evaluation"].get("scheduled"):
                raise ValueError("Unmatched evaluation traffic")


def read_run(path):
    config = manifest(path)["config"]
    result = read_json(path / "evaluation.json")
    if "evaluation" in config:
        validate_measurements(config, "evaluation", result)
    env = config["environment"]
    history_file = path / "checkpoint-validation.json"
    validation = {}
    if history_file.exists():
        history = read_json(history_file)
        if history["phase"] != "validation" or history["checkpoints"] != result["checkpoints"]:
            raise ValueError("Stale checkpoint measurements. Run validate-checkpoints again.")
        for row in history["pairs"]:
            if row["traffic_seed"] not in config["validation"]["traffic_seeds"]:
                raise ValueError("Unexpected checkpoint validation traffic")
            validation.setdefault(row["policy_seed"], []).append(row)
    references = {key: columns([dict(**p["baselines"][key], traffic_seed=p["traffic_seed"])
                                for p in result["pairs"]]) for key in result["pairs"][0]["baselines"]}
    for seed in config["training"]["policy_seeds"]:
        directory = policy_directory(path, seed)
        checkpoint, state = latest_checkpoint(directory)
        if not checkpoint or result["checkpoints"][str(seed)] != checkpoint.name:
            raise ValueError("Re-evaluate after updating checkpoints")
        diag = directory / "diagnostics.jsonl"
        logs = []
        if diag.exists():
            with diag.open("rb") as stream:
                raw = stream.read(state.get("diagnostic_bytes", -1))
            if len(raw) < state.get("diagnostic_bytes", 0):
                raise ValueError("Incomplete diagnostic history")
            for line in raw.decode("utf-8").splitlines():
                row = json.loads(line)
                if row["decisions"] <= state["decisions"]:
                    logs.append({**row, **row["metrics"]})
        history = [{**row, **row["traffic_metrics"]} for row in state["episodes"]]
        held = [dict(**p["policies"][str(seed)], traffic_seed=p["traffic_seed"]) for p in result["pairs"]]
        yield dict(run=path.resolve().name, resume_count=state.get("resume_count", 0),
                   discarded=state.get("discarded_decisions_on_resume", 0),
                   algorithm=config["algorithm"]["name"], seed=seed, scenario=env["scenario"],
                   reward=env.get("interval_reward", {}).get("objective", env.get("reward", "default")),
                   hold=env.get("decision_s"), checkpoint=checkpoint.name, training=columns(history),
                   checkpoints=validation.get(seed, []),
                   resources={k: state[k] for k in ("training_elapsed_s", "checkpoint_payload_bytes") if k in state},
                   diagnostics=columns(logs), evaluation=columns(held), references=references,
                   config=config, runtime=result.get("runtime", {}))


def differences(policies):
    for p in policies:
        for reference, rows in p["references"].items():
            for key, values in p["evaluation"].items():
                if key in ("traffic_seed", "scheduled") or key not in rows:
                    continue
                delta = [a-b for a, b in zip(values, rows[key], strict=True) if a is not None and b is not None]
                if delta:
                    yield (p["algorithm"], p["reward"], p["hold"], p["seed"], reference, key,
                           len(delta), mean(delta), min(delta), max(delta), p.get("run"), p["scenario"])


def build(policies, destination):
    policies = list(policies)
    validate(policies)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(dict(policies=policies), ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).replace("<", r"\u003c")
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    destination.write_text(template.replace("/*DATA*/", data), encoding="utf-8")
    with destination.with_suffix(".csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["algorithm", "reward", "hold_s", "seed", "reference", "metric",
                         "pairs", "mean_difference", "minimum", "maximum", "run", "scenario"])
        writer.writerows(differences(policies))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build((policy for run in args.runs for policy in read_run(run)), args.output)


if __name__ == "__main__":
    main()
