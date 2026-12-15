"""Turn an allocation into the commands that apply it.

This module only prints. Resizing a channel is an administrative change to a
machine's audit configuration, and shrinking one discards events immediately, so
the decision to run these belongs to the operator and not to a planning tool.
"""

from .retention import CHUNK_SIZE


def plan_rows(channels, allocation):
    """Rows describing the change for each channel, largest change first."""
    rows = []
    for channel in channels:
        new_chunks = allocation.sizes[channel.name]
        new_bytes = new_chunks * CHUNK_SIZE
        rows.append({
            "name": channel.name,
            "old_bytes": channel.max_size,
            "new_bytes": new_bytes,
            "old_hours": channel.retention_hours(channel.configured_chunks(),
                                                 allocation.mode),
            "new_hours": allocation.retention[channel.name],
            "observed_hours": channel.observed_hours,
            "saturated": channel.saturated(),
            "extrapolated": allocation.extrapolated[channel.name],
            "shrinks": new_bytes < channel.max_size,
        })
    rows.sort(key=lambda row: row["new_bytes"] - row["old_bytes"])
    return rows


def commands(channels, allocation):
    """wevtutil command lines that apply the allocation."""
    lines = []
    for row in plan_rows(channels, allocation):
        if row["new_bytes"] == row["old_bytes"]:
            continue
        lines.append('wevtutil sl "%s" /ms:%d' % (row["name"], row["new_bytes"]))
    return lines


def render(channels, allocation, limit=12):
    """Human readable summary of the biggest moves in both directions."""
    rows = plan_rows(channels, allocation)
    out = []
    out.append("%-52s %10s %10s %11s %11s" % (
        "channel", "old MB", "new MB", "old hours", "new hours"))
    for row in rows[:limit]:
        out.append("%-52s %10.1f %10.1f %11.1f %11.1f" % (
            row["name"][:52], row["old_bytes"] / 1e6, row["new_bytes"] / 1e6,
            row["old_hours"], row["new_hours"]))
    out.append("  ...")
    for row in rows[-limit:]:
        out.append("%-52s %10.1f %10.1f %11.1f %11.1f" % (
            row["name"][:52], row["old_bytes"] / 1e6, row["new_bytes"] / 1e6,
            row["old_hours"], row["new_hours"]))
    shrunk = sum(1 for row in rows if row["shrinks"])
    out.append("")
    out.append("%d channels shrink, %d grow, %d unchanged"
               % (shrunk,
                  sum(1 for row in rows
                      if row["new_bytes"] > row["old_bytes"]),
                  sum(1 for row in rows
                      if row["new_bytes"] == row["old_bytes"])))
    return "\n".join(out)
