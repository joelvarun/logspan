"""Run the full logspan analysis and produce the before/after chart.

By default this reads the measured snapshot in data/channels.json, so the run is
reproducible on any machine and the numbers in the README can be checked. Pass
--live to re-measure the Windows machine you are on instead.
"""

import argparse
import json
import os
import sys

from logspan.allocate import allocate, certify
from logspan.apply import commands, render
from logspan.baselines import (equal_split, rate_proportional, score,
                               windows_default)
from logspan.chart import build_chart
from logspan.retention import CHUNK_SIZE
from logspan.snapshot import load, save

CHART_PATH = os.path.join("docs", "before_after.png")
RESULTS_PATH = os.path.join("docs", "results.json")
SNAPSHOT_PATH = os.path.join("data", "channels.json")


def measure_live(max_size_path):
    from logspan.collect import collect, load_max_sizes
    sizes = load_max_sizes(max_size_path) if os.path.exists(max_size_path) else {}
    channels, skipped = collect(max_sizes=sizes)
    print("measured %d channels live (%d skipped)" % (len(channels), len(skipped)))
    return channels


def report_verification(channels):
    """Show that the retention curves come from the real artifact."""
    saturated = [c for c in channels if c.saturated()]
    exact = sum(1 for c in saturated
                if c.observed_chunks == c.configured_chunks())
    print("Verification")
    print("  channels analysed              %d" % len(channels))
    print("  saturated (already discarding) %d" % len(saturated))
    print("  chunk count recovered exactly  %d of %d saturated channels"
          % (exact, len(saturated)))
    occupancy = sum(c.occupancy for c in channels) / len(channels)
    print("  mean measured chunk occupancy  %.1f KiB of 63.5 KiB capacity"
          % (occupancy / 1024))
    worst = min(saturated, key=lambda c: c.observed_hours)
    print("  shortest real lookback today   %.1f h  (%s)"
          % (worst.observed_hours, worst.name))
    return saturated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="re-measure this Windows machine")
    parser.add_argument("--mode", default="sustained",
                        choices=("sustained", "mean"),
                        help="extrapolation policy past the measured range")
    parser.add_argument("--snapshot", default=SNAPSHOT_PATH)
    parser.add_argument("--save-snapshot", default=None)
    args = parser.parse_args()

    if args.live:
        channels = measure_live("data_channels.json")
        if args.save_snapshot:
            save(channels, args.save_snapshot)
            print("wrote %s" % args.save_snapshot)
    else:
        channels, meta = load(args.snapshot)
        print("loaded snapshot captured %s (%s)"
              % (meta["captured"], meta["host_note"]))
    print()

    saturated = report_verification(channels)
    print()

    budget = sum(c.max_size for c in channels)
    budget_chunks = budget // CHUNK_SIZE
    mode = args.mode

    policies = {
        "Windows default": windows_default(channels, budget_chunks),
        "Equal split": equal_split(channels, budget_chunks),
        "Rate proportional": rate_proportional(channels, budget_chunks, mode),
    }
    result = allocate(channels, budget, mode=mode)
    policies["logspan exact"] = result.sizes
    checks = certify(channels, result)

    print("Allocation  (budget %.1f MB, %d chunks, mode=%s)"
          % (budget / 1e6, budget_chunks, mode))
    print("  %-20s %12s %13s %11s" % ("policy", "floor (h)", "median (h)",
                                      "disk MB"))
    scores = {}
    for name, sizes in policies.items():
        scored = score(channels, sizes, mode)
        scores[name] = scored
        print("  %-20s %12.1f %13.1f %11.1f"
              % (name, scored["floor_hours"], scored["median_hours"],
                 scored["total_bytes"] / 1e6))
    base = scores["Windows default"]["floor_hours"]
    best = scores["logspan exact"]["floor_hours"]
    print()
    print("  floor x%.2f versus Windows default, x%.2f versus the best heuristic"
          % (best / base, best / scores["Rate proportional"]["floor_hours"]))
    print("  optimality certificate: %s"
          % ("all checks pass" if all(checks.values()) else checks))
    extrapolated = sum(1 for v in result.extrapolated.values() if v)
    print("  channels sized past the measured range: %d of %d"
          % (extrapolated, len(channels)))
    print()

    print("Plan")
    print(render(channels, result, limit=8))
    print()
    lines = commands(channels, result)
    print("Commands to apply (%d channels change, not run by this tool):" % len(lines))
    for line in lines[:4]:
        print("  " + line)
    print("  ... %d more" % max(0, len(lines) - 4))
    print()

    os.makedirs("docs", exist_ok=True)
    floors = {name: scores[name]["floor_hours"] for name in policies}
    distributions = {
        name: sorted(scores[name]["retention"].values())
        for name in ("Windows default", "logspan exact")
    }
    build_chart(floors, distributions, budget / 1e6, len(channels), mode,
                CHART_PATH)
    print("wrote %s" % CHART_PATH)

    with open(RESULTS_PATH, "w", encoding="utf-8") as handle:
        json.dump({
            "mode": mode,
            "channels": len(channels),
            "saturated": len(saturated),
            "budget_bytes": budget,
            "floor_hours": floors,
            "gain_vs_windows": best / base,
            "gain_vs_best_heuristic": best / scores["Rate proportional"]["floor_hours"],
            "certificate": checks,
            "extrapolated_channels": extrapolated,
            "sizes": {k: v * CHUNK_SIZE for k, v in result.sizes.items()},
        }, handle, indent=1)
    print("wrote %s" % RESULTS_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
