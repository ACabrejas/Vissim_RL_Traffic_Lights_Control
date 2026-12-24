"""Write a one-hertz queue trace to stdout for time-series analysis."""

import csv
import sys
from contextlib import redirect_stdout

from junctionrl.experiment import longest_queue
from junctionrl.sumo import Sample, SingleCross


def main():
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["time_s", "stage", "indication", "north", "east", "south", "west"])

    def record(sample: Sample):
        writer.writerow([sample.time, sample.stage, sample.indication, *sample.queues])

    with redirect_stdout(sys.stderr), SingleCross(seed=1001, on_sample=record) as env:
        while True:
            action = longest_queue(env.observe())
            if env.step(action).done:
                break


if __name__ == "__main__":
    main()
