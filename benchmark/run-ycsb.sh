#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODULE="$ROOT/benchmark/ycsb-binding"

URL="${1:-http://localhost:8080}"
MODE="${2:-smoke}"
URL="${URL%/}"
LABEL="${3:-}"

if [[ -n "$LABEL" && "$LABEL" != w1-r3 && "$LABEL" != w2-r2 && "$LABEL" != w3-r1 ]]; then
    echo "Expected label such as w1-r3"
    exit 1
fi

if [[ "$MODE" == "smoke" ]]; then
    RECORDS=30
    OPERATIONS=20
elif [[ "$MODE" == "baseline" ]]; then
    RECORDS=1000
    OPERATIONS=1000
else
    echo "Usage: $0 <coordinator-url> <smoke|baseline> [w1-r3|w2-r2|w3-r1]"
    exit 1
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$ROOT/benchmark/results/${STAMP}_${MODE}${LABEL:+_$LABEL}"

mkdir -p "$OUT"

echo "Checking Coordinator..."
curl -fsS "$URL/health" >/dev/null

if [[ -n "$LABEL" ]]; then
    curl -fsS "$URL/ready" >/dev/null
    curl -fsS "$URL/quorum" > "$OUT/quorum.json"
    python3 - "$OUT/quorum.json" "$LABEL" <<'PYTHON'
import json
import sys
from pathlib import Path

actual = json.loads(Path(sys.argv[1]).read_text())
label = sys.argv[2]
expected = {"N": 3, "W": int(label[1]), "R": int(label[4])}
if actual != expected:
    raise SystemExit(f"Unexpected quorum: {actual}; expected {expected}")
print(f"Verified quorum: {actual}")
PYTHON
fi

echo "Building YCSB binding..."

mvn -q -f "$MODULE/pom.xml" \
    -DskipTests package dependency:build-classpath \
    -Dmdep.outputFile="$MODULE/target/classpath.txt"

CP="$MODULE/target/classes:$(cat "$MODULE/target/classpath.txt")"

{
    echo "UTC timestamp: $STAMP"
    echo "Coordinator: $URL"
    echo "Mode: $MODE"
    echo "Records per workload: $RECORDS"
    echo "Operations per workload: $OPERATIONS"
    echo "Threads: 1"
    echo "Target rate: unlimited"
    echo "YCSB version: 0.17.0"
    java -version 2>&1
} > "$OUT/environment.txt"

for WORKLOAD in a b; do
    UPPER=$(printf "%s" "$WORKLOAD" | tr "[:lower:]" "[:upper:]")
    TABLE="ycsb_${WORKLOAD}_$(date +%s)_$$"
    PROPERTIES="$MODULE/workloads/workload-${WORKLOAD}.properties"

    echo "Creating table: $TABLE"

    curl -fsS -X POST "$URL/tables" \
        -H "Content-Type: application/json" \
        -d "{\"name\":\"${TABLE}\",\"partition_key\":\"id\"}" \
        > "$OUT/${WORKLOAD}-table.json"

    cp "$PROPERTIES" "$OUT/${WORKLOAD}-configuration.properties"

    echo "Loading Workload $UPPER..."

    java -cp "$CP" site.ycsb.Client \
        -load \
        -db edu.kse.capstone.ycsb.CoordinatorDB \
        -P "$PROPERTIES" \
        -p "coordinator.url=$URL" \
        -p "table=$TABLE" \
        -p "recordcount=$RECORDS" \
        -p "operationcount=$OPERATIONS" \
        -threads 1 \
        > "$OUT/${WORKLOAD}-load.txt" 2>&1 || {
            tail -n 30 "$OUT/${WORKLOAD}-load.txt"
            exit 1
        }

    if ! python3 "$ROOT/benchmark/summarise-m3.py" \
        --validate-load "$OUT/${WORKLOAD}-load.txt" "$RECORDS"; then
        echo "Load validation failed. Benchmark stopped. Results: $OUT" >&2
        exit 1
    fi

    echo "Running Workload $UPPER..."

    java -cp "$CP" site.ycsb.Client \
        -t \
        -db edu.kse.capstone.ycsb.CoordinatorDB \
        -P "$PROPERTIES" \
        -p "coordinator.url=$URL" \
        -p "table=$TABLE" \
        -p "recordcount=$RECORDS" \
        -p "operationcount=$OPERATIONS" \
        -threads 1 \
        > "$OUT/${WORKLOAD}-run.txt" 2>&1 || {
            tail -n 30 "$OUT/${WORKLOAD}-run.txt"
            exit 1
        }

    if ! python3 "$ROOT/benchmark/summarise-m3.py" \
        --validate-workload "$OUT" "$WORKLOAD" "$RECORDS" "$OPERATIONS"; then
        echo "Run validation failed. Benchmark stopped. Results: $OUT" >&2
        exit 1
    fi

    echo "Workload $UPPER completed."

    grep -E '^\[(OVERALL|READ|UPDATE)\]' \
        "$OUT/${WORKLOAD}-run.txt" || true
done

echo ""
if [[ -n "$LABEL" ]]; then
    curl -fsS "$URL/quorum" > "$OUT/quorum-after.json"
    cmp "$OUT/quorum.json" "$OUT/quorum-after.json"
    python3 "$ROOT/benchmark/summarise-m3.py" --validate "$OUT" "$RECORDS" "$OPERATIONS"
fi

echo "Benchmark results saved in:"
echo "$OUT"
