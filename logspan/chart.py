"""Before/after chart for an allocation run.

Left panel is the headline: the lookback of the worst channel under each
policy, at the same disk. Right panel shows what the headline costs, by drawing
the whole sorted retention distribution so the trade (surplus lookback on idle
diagnostic channels, spent on the channels that actually roll over) is visible
rather than hidden behind one number.
"""

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
GRID = "#e8e7e3"
SERIES_BLUE = "#2a78d6"
SERIES_ORANGE = "#eb6834"
RECESSIVE = "#b8b7ae"

SUBJECT = "logspan exact"


def build_chart(policy_floors, distributions, budget_mb, channel_count,
                mode, path):
    """Render the before/after figure to `path`."""
    fig, (left, right) = plt.subplots(
        1, 2, figsize=(13.0, 5.4), dpi=160,
        gridspec_kw={"width_ratios": [1.0, 1.25], "wspace": 0.28},
    )
    fig.patch.set_facecolor(SURFACE)
    for axis in (left, right):
        axis.set_facecolor(SURFACE)
        for side in ("top", "right"):
            axis.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            axis.spines[side].set_color(GRID)
            axis.spines[side].set_linewidth(1.0)
        axis.tick_params(colors=INK_SECONDARY, labelsize=9, length=3,
                         width=1.0)

    # ---- left: worst-channel lookback by policy -------------------------
    names = list(policy_floors.keys())
    values = [policy_floors[n] for n in names]
    positions = range(len(names))
    colors = [SERIES_BLUE if n == SUBJECT else RECESSIVE for n in names]
    left.barh(list(positions), values, height=0.62, color=colors, zorder=3)
    left.set_yticks(list(positions))
    left.set_yticklabels(names, fontsize=10, color=INK)
    left.invert_yaxis()
    left.xaxis.grid(True, color=GRID, linewidth=1.0, zorder=0)
    left.set_axisbelow(True)
    left.set_xlabel("lookback of the worst channel (hours)", fontsize=9.5,
                    color=INK_SECONDARY)
    span = max(values)
    left.set_xlim(0, span * 1.26)
    for pos, value, name in zip(positions, values, names):
        weight = "bold" if name == SUBJECT else "normal"
        left.text(value + span * 0.022, pos,
                  "%.1f h  (%.1f d)" % (value, value / 24.0),
                  va="center", ha="left", fontsize=9.5, color=INK,
                  fontweight=weight)
    base = policy_floors.get("Windows default", values[0])
    left.set_title(
        "Worst-channel lookback at identical disk\n"
        "%d channels, %.0f MB total, %s extrapolation"
        % (channel_count, budget_mb, mode),
        fontsize=11.5, color=INK, loc="left", pad=12)

    # ---- right: full sorted retention distribution -----------------------
    series = [
        ("Windows default", distributions["Windows default"], SERIES_ORANGE),
        (SUBJECT, distributions[SUBJECT], SERIES_BLUE),
    ]
    for label, values_sorted, color in series:
        right.plot(range(1, len(values_sorted) + 1), values_sorted,
                   color=color, linewidth=2.0, label=label, zorder=3)
    right.set_yscale("log")
    right.yaxis.grid(True, color=GRID, linewidth=1.0, zorder=0)
    right.set_axisbelow(True)
    right.set_xlabel("channels, sorted by their own lookback", fontsize=9.5,
                     color=INK_SECONDARY)
    right.set_ylabel("lookback (hours, log scale)", fontsize=9.5,
                     color=INK_SECONDARY)
    right.set_title(
        "What the floor costs: the whole distribution\n"
        "the left tail rises, surplus on idle channels pays for it",
        fontsize=11.5, color=INK, loc="left", pad=12)
    legend = right.legend(frameon=False, fontsize=9.5, loc="lower right")
    for text in legend.get_texts():
        text.set_color(INK)
    # Direct-label the endpoints that carry the story: the two floors. The
    # offsets push each label clear of its own line rather than onto it.
    offsets = {"Windows default": (9, -13), SUBJECT: (9, 10)}
    for label, values_sorted, color in series:
        right.annotate("%.0f h" % values_sorted[0], xy=(1, values_sorted[0]),
                       xytext=offsets[label], textcoords="offset points",
                       fontsize=9.5, color=color, fontweight="bold",
                       va="center")

    fig.text(0.008, 0.015,
             "Measured on a live Windows 11 machine. Lookback is read off the "
             "real 64 KiB chunk layout of each channel; sizes past the measured "
             "range are credited at the channel's busiest sustained rate.",
             fontsize=8.0, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.045, 1, 1))
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return path, base
