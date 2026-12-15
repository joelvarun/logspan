"""Policies to compare an exact allocation against.

Every policy returns {channel: chunk_count} for the same disk budget, so they
are scored with the same measured retention curves and the comparison is like
for like.

rate_proportional is the point of the exercise. It is what a competent operator
or a sizing script would actually do once rates are known: give each channel
disk in proportion to how fast it writes. Under a linear model that equalises
retention exactly, so beating it requires the real curves to be non-linear,
which is precisely what measuring chunk occupancy per channel reveals.
"""

from .retention import CHUNK_SIZE, MIN_CHUNKS


def windows_default(channels, budget_chunks):
    """What the machine is configured with today."""
    return {c.name: c.configured_chunks() for c in channels}


def equal_split(channels, budget_chunks):
    """Same MaxSize for every channel."""
    each = max(MIN_CHUNKS, budget_chunks // len(channels))
    return {c.name: each for c in channels}


def rate_proportional(channels, budget_chunks, mode="sustained"):
    """MaxSize in proportion to measured write rate."""
    rates = {}
    for channel in channels:
        rate = (channel.sustained_rate if mode == "sustained"
                else channel.mean_rate)
        rates[channel.name] = max(rate, 1e-9)
    total = sum(rates.values())
    floor_cost = MIN_CHUNKS * len(channels)
    spare = max(0, budget_chunks - floor_cost)
    sizes = {}
    for channel in channels:
        share = rates[channel.name] / total
        sizes[channel.name] = MIN_CHUNKS + int(spare * share)
    return sizes


def score(channels, sizes, mode="sustained"):
    """Evaluate a policy: worst-channel lookback and the full distribution."""
    retention = {c.name: c.retention_hours(sizes[c.name], mode)
                 for c in channels}
    return {
        "floor_hours": min(retention.values()),
        "median_hours": sorted(retention.values())[len(retention) // 2],
        "total_chunks": sum(sizes.values()),
        "total_bytes": sum(sizes.values()) * CHUNK_SIZE,
        "retention": retention,
    }
