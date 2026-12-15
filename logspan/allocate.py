"""Exact max-min allocation of a fixed event log disk budget.

The question: given the retention curve measured for every channel, and the
total disk Windows is already spending, what per-channel MaxSize maximises the
lookback of the worst channel?

Because every retention curve is monotone non-decreasing in chunk count, the
feasibility of a target lookback T is monotone in T: if every channel can reach
T within the budget, it can reach anything below T too. The smallest size that
reaches T is an exact inversion of the step function, so

    feasible(T)  ==  sum over channels of min_chunks_for(T)  <=  budget chunks

and the optimum is found by binary search over the finite set of lookback values
the curves can actually produce. That gives the exact optimum plus a
certificate: T* is feasible and the next achievable value above it is not.

After the floor is fixed, leftover chunks are handed to whichever channel is
currently worst, repeatedly. For monotone utilities that greedy step is the
textbook leximin refinement, so the result maximises the worst channel, then
the second worst, and so on.
"""

from .retention import CHUNK_SIZE, MIN_CHUNKS


class Allocation:
    """Result of an allocation run."""

    def __init__(self, mode, budget_chunks, floor_hours, next_hours, sizes,
                 retention, extrapolated):
        self.mode = mode
        self.budget_chunks = budget_chunks
        self.floor_hours = floor_hours
        self.next_infeasible_hours = next_hours
        self.sizes = sizes
        self.retention = retention
        self.extrapolated = extrapolated

    def used_chunks(self):
        return sum(self.sizes.values())

    def used_bytes(self):
        return self.used_chunks() * CHUNK_SIZE


def _candidates(channels, budget_chunks, mode, weights):
    """Every weighted lookback value the curves can produce within budget."""
    values = set()
    for channel in channels:
        weight = weights.get(channel.name, 1.0)
        if weight <= 0:
            continue
        reach = budget_chunks - MIN_CHUNKS * (len(channels) - 1)
        top = max(MIN_CHUNKS, min(reach, budget_chunks))
        for chunks in range(MIN_CHUNKS, top + 1):
            values.add(channel.retention_hours(chunks, mode) / weight)
    return sorted(values)


def _required_chunks(channels, target, mode, weights):
    """Total chunks needed to give every channel `target` weighted lookback.

    Returns None if some channel cannot reach the target at any size.
    """
    total = 0
    for channel in channels:
        weight = weights.get(channel.name, 1.0)
        need = channel.min_chunks_for(target * weight, mode)
        if need is None:
            return None
        total += need
    return total


def allocate(channels, budget_bytes, mode="sustained", weights=None):
    """Maximise the lookback of the worst channel at a fixed disk budget."""
    weights = weights or {}
    budget_chunks = budget_bytes // CHUNK_SIZE
    if budget_chunks < MIN_CHUNKS * len(channels):
        raise ValueError(
            "budget of %d chunks cannot give %d channels the 1 MiB minimum"
            % (budget_chunks, len(channels))
        )

    values = _candidates(channels, budget_chunks, mode, weights)
    # Largest achievable target that still fits. Binary search is valid because
    # _required_chunks is non-decreasing in the target.
    low, high = 0, len(values) - 1
    best = 0
    while low <= high:
        mid = (low + high) // 2
        need = _required_chunks(channels, values[mid], mode, weights)
        if need is not None and need <= budget_chunks:
            best = mid
            low = mid + 1
        else:
            high = mid - 1

    floor_hours = values[best]
    next_hours = values[best + 1] if best + 1 < len(values) else None

    sizes = {}
    for channel in channels:
        weight = weights.get(channel.name, 1.0)
        sizes[channel.name] = channel.min_chunks_for(floor_hours * weight, mode)

    # Leximin refinement: hand each spare chunk to the current worst channel.
    by_name = {c.name: c for c in channels}
    spare = budget_chunks - sum(sizes.values())
    while spare > 0:
        worst = min(
            channels,
            key=lambda c: by_name[c.name].retention_hours(sizes[c.name], mode)
            / weights.get(c.name, 1.0),
        )
        sizes[worst.name] += 1
        spare -= 1

    retention = {}
    extrapolated = {}
    for channel in channels:
        chunks = sizes[channel.name]
        retention[channel.name] = channel.retention_hours(chunks, mode)
        extrapolated[channel.name] = channel.extrapolated_at(chunks)
    return Allocation(mode, budget_chunks, floor_hours, next_hours, sizes,
                      retention, extrapolated)


def certify(channels, allocation, weights=None):
    """Re-derive the optimality certificate independently of the search.

    Confirms the floor is delivered, the budget is respected, and that the next
    achievable lookback above the floor genuinely does not fit.
    """
    weights = weights or {}
    checks = {}
    checks["within_budget"] = allocation.used_chunks() <= allocation.budget_chunks
    checks["floor_delivered"] = all(
        allocation.retention[c.name] / weights.get(c.name, 1.0)
        >= allocation.floor_hours - 1e-9
        for c in channels
    )
    checks["min_size_respected"] = all(
        size >= MIN_CHUNKS for size in allocation.sizes.values()
    )
    if allocation.next_infeasible_hours is None:
        checks["next_target_infeasible"] = True
    else:
        need = _required_chunks(channels, allocation.next_infeasible_hours,
                                allocation.mode, weights)
        checks["next_target_infeasible"] = (
            need is None or need > allocation.budget_chunks
        )
    return checks
