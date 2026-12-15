"""Self-tests for logspan.

The one that matters is test_allocation_is_optimal: it enumerates every legal
allocation of a small budget across a few real channels and checks that the
exhaustive best floor equals the one the allocator reports. That turns the word
"exact" into something checked rather than claimed.
"""

import itertools
import random
import sys

from logspan.allocate import allocate, certify
from logspan.retention import MIN_CHUNKS, CHUNK_SIZE
from logspan.snapshot import load

FAILURES = []


def check(name, condition, detail=""):
    if condition:
        print("  pass  %s" % name)
    else:
        print("  FAIL  %s  %s" % (name, detail))
        FAILURES.append(name)


def test_curves_monotone(channels):
    """Lookback must never fall when a channel is given more disk."""
    bad = 0
    for channel in channels:
        previous = -1.0
        for chunks in range(MIN_CHUNKS, channel.observed_chunks + 40):
            value = channel.retention_hours(chunks, "sustained")
            if value < previous - 1e-9:
                bad += 1
                break
            previous = value
    check("retention curves are monotone", bad == 0, "%d non-monotone" % bad)


def test_inversion_is_tight(channels):
    """min_chunks_for must return the smallest size that reaches the target."""
    random.seed(7)
    bad = 0
    for channel in random.sample(channels, min(40, len(channels))):
        top = channel.hours_curve[channel.observed_chunks]
        for _ in range(20):
            target = random.uniform(0.01, max(top, 1.0) * 1.5)
            chunks = channel.min_chunks_for(target, "sustained")
            if chunks is None:
                continue
            if channel.retention_hours(chunks, "sustained") < target - 1e-6:
                bad += 1
            elif (chunks > MIN_CHUNKS
                  and channel.retention_hours(chunks - 1, "sustained")
                  >= target + 1e-6):
                bad += 1
    check("size inversion is tight", bad == 0, "%d loose or short" % bad)


def test_allocation_is_optimal(channels):
    """Brute force a small instance and compare floors."""
    subset = sorted(channels, key=lambda c: c.observed_hours)[:4]
    budget_chunks = MIN_CHUNKS * len(subset) + 24
    budget = budget_chunks * CHUNK_SIZE
    result = allocate(subset, budget, mode="sustained")

    best = 0.0
    spare = budget_chunks - MIN_CHUNKS * len(subset)
    for split in itertools.product(range(spare + 1), repeat=len(subset) - 1):
        if sum(split) > spare:
            continue
        counts = list(split) + [spare - sum(split)]
        floor = min(
            channel.retention_hours(MIN_CHUNKS + extra, "sustained")
            for channel, extra in zip(subset, counts)
        )
        best = max(best, floor)
    achieved = min(result.retention.values())
    check("allocation matches brute force",
          abs(achieved - best) < 1e-6,
          "allocator %.6f vs brute force %.6f" % (achieved, best))


def test_certificate(channels):
    budget = sum(c.max_size for c in channels)
    result = allocate(channels, budget, mode="sustained")
    checks = certify(channels, result)
    check("optimality certificate passes", all(checks.values()), str(checks))
    check("budget respected", result.used_bytes() <= budget,
          "%d > %d" % (result.used_bytes(), budget))


def test_snapshot_consistency(channels):
    check("every channel has a populated curve",
          all(len(c.hours_curve) == c.observed_chunks + 1 for c in channels))
    check("occupancy within chunk capacity",
          all(c.occupancy <= 65024 + 1 for c in channels))


def main():
    channels, meta = load("data/channels.json")
    print("logspan self-tests on %d measured channels" % len(channels))
    test_curves_monotone(channels)
    test_inversion_is_tight(channels)
    test_snapshot_consistency(channels)
    test_allocation_is_optimal(channels)
    test_certificate(channels)
    print()
    if FAILURES:
        print("%d test(s) failed: %s" % (len(FAILURES), ", ".join(FAILURES)))
        return 1
    print("all tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
