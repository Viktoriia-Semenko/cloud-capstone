import argparse
import json
import math
import re
from pathlib import Path


METRICS = (
    "AverageLatency(us)",
    "95thPercentileLatency(us)",
    "99thPercentileLatency(us)",
)

BASELINE = {
    "a": (3.99, 254.90, 496.13, 867.33, 245.71, 469.50, 864.26),
    "b": (3.26, 306.75, 704.51, 1047.55, 300.15, 829.95, 905.73),
}


def parse(path):
    result = {}

    for line in path.read_text().splitlines():
        match = re.match(r"^\[([^]]+)\],\s*([^,]+),\s*(\S+)\s*$", line)
        if match:
            group, metric, value = match.groups()
            try:
                result[group, metric] = float(value)
            except ValueError:
                continue

    return result


def validate_operations(data, groups, expected):
    total = 0

    for group in groups:
        count = data.get((group, "Operations"), 0)
        success = data.get((group, "Return=OK"), 0)
        failures = sum(
            value
            for (name, metric), value in data.items()
            if name == group and metric.startswith("Return=") and metric != "Return=OK"
        )

        if count != success or failures:
            raise ValueError(f"{group}: operations={count}, OK={success}, failures={failures}")

        total += count

    if total != expected:
        raise ValueError(f"Expected {expected} operations, received {total}")


def workload(folder, name, records, operations):
    load = parse(folder / f"{name}-load.txt")
    run = parse(folder / f"{name}-run.txt")

    validate_operations(load, ("INSERT",), records)
    validate_operations(run, ("READ", "UPDATE"), operations)

    throughput = run["OVERALL", "Throughput(ops/sec)"]
    if not math.isfinite(throughput) or throughput <= 0:
        raise ValueError("Invalid throughput")

    values = [throughput]

    for group in ("READ", "UPDATE"):
        for metric in METRICS:
            value = run.get((group, metric))
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError(f"Invalid latency: {group} {metric}")
            values.append(None if value is None else value / 1000)

    return values


def verify_folder(folder, records, operations):
    return {name: workload(folder, name, records, operations) for name in ("a", "b")}


def format_number(value):
    return "n/a" if value is None else f"{value:.2f}"


def delta(value, baseline):
    return "n/a" if value is None else f"{(value / baseline - 1) * 100:+.1f}%"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate", nargs=3, metavar=("FOLDER", "RECORDS", "OPERATIONS"))
    parser.add_argument("--validate-load", nargs=2, metavar=("FILE", "RECORDS"))
    parser.add_argument("--validate-workload", nargs=4, metavar=("FOLDER", "NAME", "RECORDS", "OPERATIONS"))
    parser.add_argument("--runs", nargs=3, type=Path, metavar=("W1R3", "W2R2", "W3R1"))
    args = parser.parse_args()

    if args.validate_load:
        filename, records = args.validate_load
        validate_operations(parse(Path(filename)), ("INSERT",), int(records))
        print(f"PASS: all {records} records loaded")
        return

    if args.validate_workload:
        folder, name, records, operations = args.validate_workload
        workload(Path(folder), name, int(records), int(operations))
        print(f"PASS: Workload {name.upper()} completed without failures")
        return

    if args.validate:
        folder, records, operations = args.validate
        verify_folder(Path(folder), int(records), int(operations))
        print("PASS: both workloads completed all load and measured operations with zero failures")
        return

    if not args.runs:
        parser.error("Provide --validate-load, --validate-workload, --validate or --runs")

    modes = [(1, 3), (2, 2), (3, 1)]
    results = []

    for folder, (w, r) in zip(args.runs, modes):
        expected = {"N": 3, "W": w, "R": r}
        for filename in ("quorum.json", "quorum-after.json"):
            if json.loads((folder / filename).read_text()) != expected:
                raise ValueError(f"Unexpected quorum in {folder / filename}")
        data = verify_folder(folder, 1000, 1000)
        if any(value is None for row in data.values() for value in row):
            raise ValueError(f"Missing baseline latency metric in {folder}")
        results.append(data)

    print("# Milestone 3 — YCSB performance comparison\n")
    print("## Environment\n")
    print("YCSB 0.17.0, 1 thread, 1,000 records and 1,000 measured operations per workload; unlimited target rate.\n")
    print("Server and client conditions must be verified against the M2 baseline in `docs/m2-ycsb-baseline.md`.\n")
    for folder, (w, r) in zip(args.runs, modes):
        print(f"- W={w}, R={r}: `benchmark/results/{folder.name}/`")
    print()

    labels = ("Throughput (ops/s)", "READ avg (ms)", "READ p95 (ms)", "READ p99 (ms)", "UPDATE avg (ms)", "UPDATE p95 (ms)", "UPDATE p99 (ms)")
    for name in ("a", "b"):
        print(f"## Workload {name.upper()}\n")
        print("| Metric | M2 | W1/R3 | W2/R2 | W3/R1 |")
        print("|---|---:|---:|---:|---:|")
        for i, label in enumerate(labels):
            base = BASELINE[name][i]
            cells = [f"{format_number(data[name][i])} ({delta(data[name][i], base)})" for data in results]
            print(f"| {label} | {base:.2f} | " + " | ".join(cells) + " |")
        print("| Failed measured operations | 0 | 0 | 0 | 0 |\n")
    print("Percentage changes are relative to the M2 baseline. Negative latency changes and positive throughput changes indicate improvement.\n")
    print("## Interpretation\n\nAdd observations from the measured results, including p99, throughput and the cost of waiting for follower acknowledgements. Note that M2 was in-memory while M3 includes SQLite durability and replication; differences are not attributable to quorum alone.\n")


if __name__ == "__main__":
    main()
