"""Train and evaluate signal controllers in SUMO or inspect recorded decisions offline."""

import argparse
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        if self.prog.startswith("junctionrl study"):
            print(json.dumps({"schemaVersion": 1, "error": message}))
            raise SystemExit(2)
        super().error(message)


class _Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f"Specify {option_string} only once.")
        setattr(namespace, self.dest, values)


def _study_commands(commands):
    parser = commands.add_parser("study", help="preview, approve and inspect studies as JSON", allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("discover", "preview", "run", "plan", "status", "logs", "cancel", "recover", "results",
                 "copy-without-cap", "batch"):
        command = actions.add_parser(name, allow_abbrev=False)
        if name == "discover":
            continue
        command.add_argument("--workspace", action=_Once, required=True, type=Path, help="Workbench workspace directory")
        if name == "batch":
            command.add_argument("operation", choices=("budget", "prepare", "list", "current", "history",
                                                       "submit", "refresh", "cancel", "retry", "retrieve", "reconcile"))
        if name in ("preview", "run", "batch"):
            command.add_argument("--request", action=_Once, required=name != "batch", help="UTF-8 JSON file or - for stdin")
        else:
            command.add_argument("--job", action=_Once, required=True, help="local jobId")
        if name in ("cancel", "recover"):
            command.add_argument("--attempt", action=_Once, required=True, help="current attemptId")
        if name in ("run", "recover"):
            command.add_argument("--approve", action=_Once, required=True, help="exact studyId approved by the operator")
    return parser


def _study_request(path):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate field in study request.")
        return result

    source = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8-sig")
    data = json.loads(source, object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    return data


def _study(args):
    from . import study
    if args.action == "discover":
        return study.discover()
    if args.action == "batch":
        data = _study_request(args.request) if args.request is not None else {}
        return study.batch(args.workspace, args.operation, data)
    values = [args.workspace, _study_request(args.request) if hasattr(args, "request") else args.job]
    if hasattr(args, "attempt"):
        values.append(args.attempt)
    if hasattr(args, "approve"):
        values.append(args.approve)
    return getattr(study, args.action.replace("-", "_"))(*values)


def main(argv=None):
    parser = _Parser(
        prog="junctionrl", description=__doc__,
        epilog="Start with junctionrl algorithms. For a training run, use train, "
        "validate-checkpoints, evaluate and report with the same --run directory. "
        "Use junctionrl COMMAND --help for arguments.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    study_parser = _study_commands(commands)

    commands.add_parser("algorithms", help="list online methods, supported environments and parameters")
    preset = commands.add_parser("preset", help="list named presets or print an editable training YAML")
    preset.add_argument("name", nargs="?", help="preset name from the list")
    preset.add_argument("--overrides", type=Path, help="nested JSON overrides, or - for stdin")
    preset.add_argument("--output", type=Path, help="write UTF-8 YAML to a new file")
    storage = commands.add_parser("storage", help="inspect a run or review removal of expendable logs",
                                  allow_abbrev=False)
    storage.add_argument("--run", type=Path, required=True)
    storage.add_argument("--select", nargs="+", help="exact relative paths from the inspection")
    storage.add_argument("--approve", action=_Once, help="digest of the reviewed selection")
    storage.add_argument("--confirm-delete", action="store_true", help="delete the approved selection")
    check = commands.add_parser("check-config", help="normalize training YAML without starting SUMO")
    check.add_argument("--config", type=Path, required=True, help="path to the training YAML file")
    check.add_argument("--preview", action="store_true", help="include training and evaluation exposure")
    train = commands.add_parser(
        "train", help="start training from a YAML configuration",
        description="Create a run and train the learners listed in the configuration. "
        "Use resume to continue an interrupted run.",
    )
    train.add_argument("--config", type=Path, required=True, help="path to the training YAML file")
    train.add_argument("--run", type=Path, help="experiment directory (default: runs/<config name>)")
    train.add_argument("--workers", type=int, default=1, help="maximum simultaneous CPU learners (default: 1)")
    for name, description in (
        ("resume", "continue training from the latest checkpoints"),
        ("validate-checkpoints", "score saved policies on validation traffic only"),
        ("evaluate", "evaluate the final policies and matched baselines"),
        ("report", "write a report comparing policies on matched traffic"),
        ("verify-report", "check saved report files and measurements without loading models"),
    ):
        command = commands.add_parser(name, help=description, description=description.capitalize() + ".")
        command.add_argument("--run", type=Path, required=True, help="experiment directory created by train")
        if name == "resume":
            command.add_argument("--workers", type=int, default=1, help="maximum simultaneous CPU learners (default: 1)")
        elif name == "validate-checkpoints":
            command.add_argument("--refresh-final-validation", action="store_true",
                                 help="preserve previous validation files and refresh final validation from these scores")
    record = commands.add_parser("collect", help="record complete SUMO episodes")
    record.add_argument("--config", type=Path, required=True, help="JSON collection settings")
    record.add_argument("--run", type=Path, required=True, help="dataset directory")
    record.add_argument("--checkpoint-run", type=Path, help="trusted local training run for policy collection")
    record.add_argument("--policy-seed", type=int, help="select a learner in the checkpoint run")
    record.add_argument("--checkpoint", default="latest", help="checkpoint directory name or latest")
    branch = commands.add_parser("branch", help="verify and branch a recorded junction episode")
    branch.add_argument("--source", required=True, type=Path, help="source dataset directory")
    branch.add_argument("--episode-id", required=True, help="identifier of the recorded source episode")
    branch.add_argument("--decision", type=int, required=True, help="zero-based decision index")
    branch.add_argument("--horizon", type=int, required=True, help="simulated seconds")
    branch.add_argument("--run", type=Path, required=True, help="output dataset directory")
    branch.add_argument("--byte-limit", type=int, default=1_000_000_000, help="output budget in bytes (default: %(default)s)")
    choices = branch.add_mutually_exclusive_group(required=True)
    choices.add_argument("--all-distinct", action="store_true", help="one request per distinct clock trajectory")
    choices.add_argument("--requests", type=int, nargs="+", help="explicit request IDs")
    inspect = commands.add_parser("inspect", help="verify a dataset offline")
    inspect.add_argument("--run", type=Path, required=True, help="dataset directory, such as runs/lesson/policies/15/experience")
    args, extra = parser.parse_known_args(argv)
    if extra:
        target = study_parser if args.command == "study" else parser
        target.error("unrecognized arguments: " + " ".join(extra))
    if args.command == "study":
        try:
            with redirect_stdout(sys.stderr):
                result = json.dumps(_study(args), allow_nan=False)
        except (ImportError, OSError, RuntimeError, TypeError, ValueError, LookupError, OverflowError) as exc:
            study_parser.error(str(exc))
        print(result)
        return
    if args.command == "algorithms":
        from .experiments.algorithms import capabilities
        print(json.dumps(capabilities(), indent=2))
        return
    try:
        if args.command == "preset":
            from .experiments.presets import dump_config, get_preset, list_presets

            if args.name is None:
                if args.overrides or args.output:
                    parser.error("Name a preset before supplying overrides or an output file.")
                print(json.dumps(list_presets(), indent=2))
            else:
                overrides = _study_request(args.overrides) if args.overrides else None
                content = dump_config(get_preset(args.name, overrides))
                if args.output:
                    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
                        handle.write(content)
                else:
                    print(content, end="")
            return
        if args.command == "storage":
            from .experiments.housekeeping import apply_cleanup, inspect_storage, preview_cleanup

            if args.approve is not None or args.confirm_delete:
                if not (args.approve and args.confirm_delete and args.select):
                    parser.error("Deletion requires --select, --approve and --confirm-delete together.")
                result = apply_cleanup(args.run, args.select, args.approve, confirmed=True)
            elif args.select:
                result = preview_cleanup(args.run, args.select)
            else:
                result = inspect_storage(args.run)
            print(json.dumps(result, indent=2, allow_nan=False))
            return
        if args.command == "check-config":
            from importlib.metadata import version
            from .experiments.config import load_config

            result = {"version": version("junctionrl"), "config": load_config(args.config)}
            if args.preview:
                from .experiments.exposure import exposure

                result["exposure"] = exposure(result["config"])
            print(json.dumps(result, indent=2, allow_nan=False))
            return

        run = args.run
        if run is None:
            run = Path("runs") / args.config.stem
        run = run.expanduser().resolve()

        with redirect_stdout(sys.stderr):
            if args.command == "collect":
                from .collection import collect
                from .experiments.storage import read_json

                settings = read_json(args.config)
                if not isinstance(settings, dict):
                    raise ValueError("Collection settings must be a JSON object")
                if args.checkpoint_run:
                    from .collection import collect_checkpoint
                    result = collect_checkpoint(run, args.checkpoint_run, policy_seed=args.policy_seed,
                                                checkpoint=args.checkpoint, **settings)
                elif args.policy_seed is not None or args.checkpoint != "latest":
                    raise ValueError("Use --checkpoint-run to select a saved policy")
                else:
                    result = collect(run, **settings)
            elif args.command == "branch":
                from .counterfactual import branch_recording
                result = branch_recording(run, args.source, args.episode_id, args.decision,
                                          requests=args.requests, horizon_s=args.horizon,
                                          byte_limit=args.byte_limit)
            elif args.command == "inspect":
                from .dataset import Dataset

                data = Dataset(run)
                result = dict(data.validate(), metadata=data.metadata)
            elif args.command == "verify-report":
                from .experiments.receipts import verify_report

                result = verify_report(run)
            elif args.command == "report":
                from .experiments.reporting import report

                result = report(run)
            else:
                from .experiments import runner

                if args.command == "train":
                    from .experiments.config import load_config

                    config = load_config(args.config)
                    result = (runner.train(run, config, workers=args.workers) if args.workers != 1
                              else runner.train(run, config))
                elif args.command == "validate-checkpoints":
                    result = (runner.validate_checkpoints(run, refresh_final_validation=True)
                              if args.refresh_final_validation else runner.validate_checkpoints(run))
                elif args.command == "resume":
                    result = (runner.resume(run, workers=args.workers) if args.workers != 1
                              else runner.resume(run))
                else:
                    result = runner.evaluate(run)
    except ModuleNotFoundError as error:
        if error.name in {"traci", "sumolib"}:
            parser.error("Install the SUMO dependencies from the source directory with python -m pip install '.[sumo]'")
        if error.name in {"gymnasium", "numpy", "stable_baselines3", "torch", "yaml", "tensorboard"}:
            parser.error("Install the experiment dependencies from the source directory with python -m pip install '.[experiment]'")
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
