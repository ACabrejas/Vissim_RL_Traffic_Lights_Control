"""Exercise six batch methods on invented records or fit one on a local collection."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from junctionrl.batch_learning import METHODS, fit, load
from junctionrl.dataset import DatasetWriter
from junctionrl.offline import OfflineData


def fixture(path):
    """Make a one-decision classification problem, without running a simulator."""
    writer = DatasetWriter(path, {"scenario": "illustration", "reward": "correct_choice"})
    for seed in range(40):
        # Alternate which of two counts is larger. The demonstrator errs every fifth visit.
        larger = seed % 2
        request = 1 - larger if seed % 5 == 0 else larger
        row = dict(time_s=0, duration_s=1, observation=[1 - larger, larger],
                   next_observation=[0, 0], action=request, executed=[],
                   reward=float(request == larger), terminated=True, truncated=False)
        writer.write_episode(f"visit-{seed}", [row], seed=seed)
    return OfflineData([path])


def run(data, method, actions, output, epochs):
    # Fit the cloning target on exactly the same training families as the estimator.
    options = dict(n_actions=actions, seed=7, epochs=epochs, validation=0.2)
    if method == "fqe":
        policy = fit(data, "bc", **options)
        options.update(target_policy=policy, target_name="bc-seed-7")
    model = fit(data, method, **options)
    model.save(output)
    restored = load(output)
    example = next(data.transitions(families=model.split.evaluation))
    observation = example["observation"]
    if method == "fqe":
        result = {"estimated_q_at_first_held_out_visit": restored.action_values(observation)[policy(observation)]}
    else:
        result = {"request_at_first_held_out_visit": restored(observation)}
    return {"method": method, "training_rows": model.config["rows"],
            "last_epoch": model.history[-1], **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("datasets", nargs="*", type=Path)
    parser.add_argument("--actions", type=int, help="Number of possible requests in the task")
    parser.add_argument("--method", choices=METHODS)
    parser.add_argument("--output", type=Path, help="New file for the fitted model")
    parser.add_argument("--epochs", type=int, default=10)
    args = parser.parse_args()
    if args.datasets:
        if not (args.actions and args.method and args.output):
            parser.error("With real datasets specify --actions, --method and --output")
        if args.output.exists():
            parser.error("Choose a new output file")
        report = run(OfflineData(args.datasets), args.method, args.actions, args.output, args.epochs)
        print(json.dumps(report, indent=2))
    else:
        if args.actions or args.output:
            parser.error("Supply a dataset directory or omit --actions and --output")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data = fixture(root / "records")
            for method in (args.method,) if args.method else METHODS:
                print(json.dumps(run(data, method, 2, root / method, args.epochs)))


if __name__ == "__main__":
    main()
