"""Run the repository's fixed-time single cross with UXsim."""

import argparse
import json

from junctionrl.demand import PROFILES
from junctionrl.simulators.uxsim import run


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1001)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--profile", choices=PROFILES, default="balanced")
    args = parser.parse_args(argv)
    if args.seconds < 1:
        parser.error("--seconds must be positive")
    print(json.dumps(run(seed=args.seed, duration=args.seconds, demand=PROFILES[args.profile]), indent=2))


if __name__ == "__main__":
    main()
