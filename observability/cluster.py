import sqlite3
from contextlib import contextmanager

from prometheus_client.core import GaugeMetricFamily


@contextmanager
def registered_collector(registry, collector):
    registry.register(collector)
    try:
        yield
    finally:
        registry.unregister(collector)


def gauge(name, description, value):
    return GaugeMetricFamily(name, description, value=float("nan") if value is None else value)


class CoordinatorCollector:
    def __init__(self, topology_ready, distribution=None):
        self.topology_ready = topology_ready
        self.distribution = distribution

    def collect(self):
        yield gauge("capstone_node_ready", "Coordinator topology registered; not a quorum probe", int(self.topology_ready()))
        snapshot = self.distribution() if self.distribution else None
        owned = GaugeMetricFamily("capstone_shard_owned_live_records", "Non-atomic sampled live keys on their current owners", labels=["logical_shard"])
        if snapshot is not None:
            counts, generation, age = snapshot
            for shard_id, count in sorted(counts.items()):
                owned.add_metric([shard_id], count)
            yield gauge("capstone_distribution_generation", "Generation of logical distribution sample", generation)
            yield gauge("capstone_distribution_sample_age_seconds", "Age of logical distribution sample", age)
        yield owned


class ShardCollector:
    def __init__(self, store, role, replication=None):
        self.store = store
        self.role = role
        self.replication = replication

    def collect(self):
        # Leader-only count excludes tombstones and duplicate follower copies.
        count = None
        try:
            self.store.check_storage()
            if self.role == "leader":
                count = self.store.live_record_count()
            storage_ready = 1
        except sqlite3.Error:
            storage_ready = 0
        yield gauge("capstone_node_ready", "Local replica storage accessible", storage_ready)
        if self.role == "leader":
            yield gauge("capstone_shard_live_records", "Physical live records on the leader (including retained migration copies)", count)
        else:
            events, seconds = self.replication.lag_snapshot() if self.replication else (None, None)
            yield gauge("capstone_replication_lag_events", "Unapplied leader events after last durable batch", events)
            yield gauge("capstone_replication_lag_seconds", "Age of oldest unapplied event at last successful poll", seconds)
            yield gauge("capstone_replication_telemetry_valid", "Fresh known event count and age", int(events is not None and seconds is not None))
