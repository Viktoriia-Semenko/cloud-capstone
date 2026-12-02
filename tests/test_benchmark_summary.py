import importlib.util
from pathlib import Path

import pytest


MODULE = Path(__file__).resolve().parents[1] / "benchmark" / "summarise-m3.py"
SPEC = importlib.util.spec_from_file_location("summarise_m3", MODULE)
summary = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(summary)


def test_parse_and_convert_latency(tmp_path):
    (tmp_path / "a-load.txt").write_text("[INSERT], Operations, 3\n[INSERT], Return=OK, 3\n")
    lines = ["[OVERALL], Throughput(ops/sec), 2.5"]

    for group, count in (("READ", 2), ("UPDATE", 1)):
        lines.extend([f"[{group}], Operations, {count}", f"[{group}], Return=OK, {count}"])
        lines.extend(f"[{group}], {metric}, 2500" for metric in summary.METRICS)

    (tmp_path / "a-run.txt").write_text("\n".join(lines))

    assert summary.workload(tmp_path, "a", 3, 3) == [2.5] * 7


def test_failed_operation_rejected():
    data = {("READ", "Operations"): 2, ("READ", "Return=OK"): 1, ("READ", "Return=ERROR"): 1}

    with pytest.raises(ValueError):
        summary.validate_operations(data, ("READ",), 2)


def test_missing_operations_rejected():
    data = {("INSERT", "Operations"): 1, ("INSERT", "Return=OK"): 1}

    with pytest.raises(ValueError):
        summary.validate_operations(data, ("INSERT",), 2)


def test_relative_change():
    assert summary.delta(5, 4) == "+25.0%"
    assert summary.delta(3, 4) == "-25.0%"
