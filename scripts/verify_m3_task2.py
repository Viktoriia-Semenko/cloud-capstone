import argparse
import os
import time

import httpx


LEADERS = (
    os.getenv("TASK2_LEADER1_URL", "http://127.0.0.1:18001"),
    os.getenv("TASK2_LEADER2_URL", "http://127.0.0.1:18002"),
)
COORDINATOR = os.getenv("TASK2_COORDINATOR_URL", "http://127.0.0.1:8080")


def request(client, method, url, status, **kwargs):
    response = client.request(method, url, **kwargs)

    assert response.status_code == status, (
        f"{method} {url}: expected {status}, "
        f"got {response.status_code}: {response.text}"
    )

    return response.json() if response.content else None


def wait_for_leaders(client):
    deadline = time.monotonic() + 30

    while time.monotonic() < deadline:
        try:
            if (
                all(client.get(url + "/health").status_code == 200 for url in LEADERS)
                and client.get(COORDINATOR + "/ready").status_code == 200
            ):
                return
        except httpx.RequestError:
            pass
        time.sleep(1)

    raise RuntimeError("Leaders or Coordinator did not become ready")


def events_for_table(client, leader, table):
    offset = 0
    events = []

    while True:
        page = request(
            client,
            "GET",
            leader + "/internal/replication/log",
            200,
            params={"after": offset, "limit": 2},
        )

        if not page["events"]:
            return events

        assert page["next_offset"] > offset
        assert [event["sequence"] for event in page["events"]] == sorted(
            event["sequence"] for event in page["events"]
        )

        events.extend(event for event in page["events"] if event["table"] == table)
        offset = page["next_offset"]


def verify_state(client, leader, table):
    path = f"{leader}/internal/tables/{table}/records"

    live = request(client, "GET", path + "/101/state", 200)
    gone = request(client, "GET", path + "/102/state", 200)
    fields = ("key", "value", "version", "deleted")
    assert {field: live[field] for field in fields} == {
        "key": "101",
        "value": {"name": "Kate"},
        "version": 4,
        "deleted": False,
    }
    assert {field: gone[field] for field in fields} == {
        "key": "102",
        "value": None,
        "version": 2,
        "deleted": True,
    }

    request(client, "GET", path + "/102", 404)
    assert request(client, "GET", path + "/102/exists", 200) == {"exists": False}

    events = events_for_table(client, leader, table)
    assert [(e["key"], e["operation"], e["version"]) for e in events] == [
        ("101", "CREATE", 1),
        ("101", "UPDATE", 2),
        ("101", "DELETE", 3),
        ("101", "CREATE", 4),
        ("102", "CREATE", 1),
        ("102", "DELETE", 2),
    ]

    assert events[2]["deleted"] and events[2]["value"] is None
    assert events[5]["deleted"] and events[5]["value"] is None

    for state, event in ((live, events[3]), (gone, events[5])):
        for field in ("timestamp_ns", "origin", "timestamp_legacy"):
            assert state[field] == event[field]
        assert state["timestamp_ns"] > 0 and state["origin"]
        assert state["timestamp_legacy"] is False
    for key in ("101", "102"):
        timestamps = [e["timestamp_ns"] for e in events if e["key"] == key]
        assert timestamps == sorted(set(timestamps))

    seq = [e["sequence"] for e in events]
    assert seq == sorted(set(seq))

    params = {"after": seq[1], "limit": 2}
    first = request(client, "GET", leader + "/internal/replication/log", 200, params=params)
    second = request(client, "GET", leader + "/internal/replication/log", 200, params=params)
    assert first == second and first["next_offset"] > seq[1]

    print(
        f"PASS {leader}: ordered log, versions, tombstones, "
        f"independent reads (sequences {seq})"
    )
    return seq[-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("before", "after"))
    parser.add_argument("--table", required=True)
    args = parser.parse_args()
    table = args.table

    with httpx.Client(timeout=5, trust_env=False) as client:
        wait_for_leaders(client)

        if args.phase == "before":
            for leader in LEADERS:
                path = f"{leader}/internal/tables/{table}/records"

                request(
                    client,
                    "POST",
                    path,
                    201,
                    json={"key": "101", "value": {"name": "Anna"}},
                )
                request(
                    client,
                    "PUT",
                    path + "/101",
                    200,
                    json={"value": {"name": "Maria"}},
                )
                request(client, "DELETE", path + "/101", 204)
                request(
                    client,
                    "POST",
                    path,
                    201,
                    json={"key": "101", "value": {"name": "Kate"}},
                )

                request(client, "POST", path, 201, json={"key": "102", "value": {}})
                request(client, "DELETE", path + "/102", 204)

                request(client, "POST", path, 409, json={"key": "101", "value": {}})
                request(client, "DELETE", path + "/102", 404)

        for leader in LEADERS:
            last = verify_state(client, leader, table)

            if args.phase == "after":
                path = f"{leader}/internal/tables/{table}/records/101"
                request(
                    client,
                    "PUT",
                    path,
                    200,
                    json={"value": {"name": "After restart"}},
                )

                state = request(client, "GET", path + "/state", 200)
                event = events_for_table(client, leader, table)[-1]

                assert (
                    state["version"] == 5
                    and event["version"] == 5
                    and event["sequence"] > last
                )
                print(f"PASS {leader}: version and sequence continue after restart")

        public_table = table + "_public"
        public_path = f"{COORDINATOR}/tables/{public_table}/records"

        if args.phase == "before":
            request(
                client,
                "POST",
                COORDINATOR + "/tables",
                201,
                json={"name": public_table, "partition_key": "id"},
            )
            request(
                client,
                "POST",
                public_path,
                201,
                json={"key": "101", "value": {"name": "Public API"}},
            )

        assert request(client, "GET", public_path + "/101", 200) == {
            "key": "101",
            "value": {"name": "Public API"},
        }

        print("PASS Coordinator: public CRUD response contract preserved")

    print(f"Task 2 {args.phase}: ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
