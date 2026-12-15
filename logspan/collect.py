"""Collect measured channels from a live Windows machine.

Pairs each .evtx file with the MaxSize the Event Log service reports for its
channel, reads the real chunk layout, and builds the retention curve.
"""

import glob
import json
import os

from .evtx import EvtxError, channel_name, read_chunks
from .retention import CHUNK_SIZE, MIN_CHUNKS, Channel

DEFAULT_LOG_DIR = "C:/Windows/System32/winevt/Logs"

# A channel needs enough chunks and enough elapsed time before its arrival
# pattern says anything useful about how it will fill.
MIN_RECORDS = 200
MIN_SPAN_HOURS = 1.0
MIN_OBSERVED_CHUNKS = 4
MIN_FILE_BYTES = 200000


def load_max_sizes(path):
    """Load the {channel: maxSize} map captured from the Event Log service."""
    with open(path, "r", encoding="utf-8-sig") as handle:
        raw = json.load(handle)
    sizes = {}
    for name, entry in raw.items():
        if isinstance(entry, dict):
            sizes[name] = int(entry["maxSize"])
        else:
            sizes[name] = int(entry)
    return sizes


def collect(log_dir=DEFAULT_LOG_DIR, max_sizes=None,
            min_bytes=MIN_FILE_BYTES, verbose=False):
    """Return (channels, skipped) for every usable channel on this machine."""
    max_sizes = max_sizes or {}
    channels = []
    skipped = []
    for path in sorted(glob.glob(os.path.join(log_dir, "*.evtx"))):
        try:
            if os.path.getsize(path) < min_bytes:
                continue
        except OSError:
            continue
        name = channel_name(path)
        try:
            chunks, slots, file_bytes = read_chunks(path)
        except (EvtxError, OSError, PermissionError) as exc:
            skipped.append((name, "unreadable (%s)" % type(exc).__name__))
            continue
        if len(chunks) < MIN_OBSERVED_CHUNKS:
            skipped.append((name, "only %d populated chunks" % len(chunks)))
            continue
        records = sum(c.records for c in chunks)
        if records < MIN_RECORDS:
            skipped.append((name, "only %d records" % records))
            continue
        max_size = max_sizes.get(name)
        inferred = False
        if max_size is None:
            max_size = max(CHUNK_SIZE * MIN_CHUNKS, slots * CHUNK_SIZE)
            inferred = True
        channel = Channel(name, chunks, slots, file_bytes, max_size)
        if channel.observed_hours < MIN_SPAN_HOURS:
            skipped.append((name, "span %.2f h" % channel.observed_hours))
            continue
        channel.max_size_inferred = inferred
        channels.append(channel)
        if verbose:
            print("  %-56s %6d rec %5d chk %9.1f h"
                  % (name[:56], channel.records, channel.observed_chunks,
                     channel.observed_hours))
    return channels, skipped
