import json


MAX_TIMESTAMP = 2**63 - 1  # SQLite signed INTEGER


def valid_origin(origin):
    return isinstance(origin, str) and bool(origin.strip()) and len(origin) <= 256


def validate_timestamp(state):
    timestamp = state.get("timestamp_ns")
    origin = state.get("origin")
    legacy = state.get("timestamp_legacy")
    if type(timestamp) is not int or not 0 <= timestamp <= MAX_TIMESTAMP:
        raise ValueError("Invalid timestamp")
    if type(legacy) is not bool:
        raise ValueError("Invalid legacy timestamp marker")
    if state["version"] == 0:
        if timestamp != 0 or origin != "" or legacy:
            raise ValueError("Invalid missing-state timestamp")
    elif timestamp == 0 or not valid_origin(origin):
        raise ValueError("Invalid timestamp or origin")
    elif legacy and timestamp != state["version"]:
        raise ValueError("Invalid synthetic legacy timestamp")
    return timestamp, origin, legacy


def version_order(state):
    timestamp, origin, _ = validate_timestamp(state)
    return timestamp, origin


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False)


def compare_states(candidate, current):
    left, right = version_order(candidate), version_order(current)
    if left == right:
        fields = ("key", "version", "deleted", "value", "timestamp_legacy")
        if canonical_json([candidate[f] for f in fields]) != canonical_json([current[f] for f in fields]):
            raise ValueError("Conflicting state for the same version identity")
        return 0
    return 1 if left > right else -1
