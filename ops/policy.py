from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Config:
    high: float = 500
    low: float = 250
    up_seconds: float = 30
    down_seconds: float = 300
    cooldown: float = 120
    min_samples: int = 20
    interval: float = 5

    def __post_init__(self):
        values = (self.high, self.low, self.up_seconds, self.down_seconds, self.cooldown, self.interval)
        if not all(math.isfinite(x) and x > 0 for x in values) or not 0 < self.low < self.high or self.min_samples < 20:
            raise ValueError('invalid scaling policy')
        if not 1 <= self.interval <= 10:
            raise ValueError('poll interval must be 1–10 seconds')


def eligible(e, cfg):
    return (e.active in (['shard-1', 'shard-2'], ['shard-1', 'shard-2', 'shard-3'])
            and e.fresh and e.healthy and e.migration in {'idle', 'committed', 'aborted'}
            and e.p99_ms is not None and math.isfinite(e.p99_ms) and e.p99_ms >= 0
            and math.isfinite(e.samples) and e.samples >= cfg.min_samples)


class Policy:
    def __init__(self, cfg, now):
        self.cfg = cfg
        self.until = now + cfg.cooldown
        self.reset()

    def reset(self):
        self.direction = None
        self.since = self.last = self.generation = None

    def completed(self, now):
        self.until = now + self.cfg.cooldown
        self.reset()

    def evaluate(self, e, now, capacity):
        cfg = self.cfg
        if not eligible(e, cfg):
            self.reset()
            return 'no_action', 'ineligible_telemetry_or_migration', 0
        if now < self.until:
            self.reset()
            return 'no_action', 'cooldown', 0
        direction = ('scale_up' if e.p99_ms > cfg.high and len(e.active) == 2 and capacity else
                     'scale_down' if e.p99_ms < cfg.low and len(e.active) == 3 else None)
        if direction is None:
            self.reset()
            return 'no_action', 'threshold_bound_or_capacity', 0
        if (direction != self.direction or e.generation != self.generation or self.last is None
                or now - self.last > cfg.interval * 2 + 1 or now < self.last):
            self.direction, self.since, self.generation = direction, now, e.generation
        self.last = now
        elapsed = now - self.since
        needed = cfg.up_seconds if direction == 'scale_up' else cfg.down_seconds
        return (direction if elapsed >= needed else 'no_action', 'sustained_threshold' if elapsed >= needed else direction + '_pending', round(elapsed, 2))
