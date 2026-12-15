"""Save and reload a measured snapshot.

Measuring requires a live Windows machine with readable event logs. Shipping the
snapshot means the analysis, the allocation and the chart reproduce exactly on
any machine, and that the numbers in the README can be checked rather than
taken on trust.
"""

import datetime
import json

from .evtx import Chunk
from .retention import Channel

EPOCH = datetime.datetime(1970, 1, 1)


def _to_epoch(stamp):
    return (stamp - EPOCH).total_seconds()


def _from_epoch(value):
    return EPOCH + datetime.timedelta(seconds=value)


def save(channels, path, host_note=""):
    """Write the measured channels to JSON."""
    payload = {
        "version": 1,
        "captured": datetime.datetime.now().replace(microsecond=0).isoformat(),
        "host_note": host_note,
        "channels": [],
    }
    for channel in channels:
        payload["channels"].append({
            "name": channel.name,
            "slots": channel.slots,
            "file_bytes": channel.file_bytes,
            "max_size": channel.max_size,
            # [first, last, record_bytes, records] per populated chunk
            "chunks": [
                [round(_to_epoch(c.first), 3), round(_to_epoch(c.last), 3),
                 c.record_bytes, c.records]
                for c in channel.chunks
            ],
        })
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, separators=(",", ":"))
    return payload


def load(path):
    """Rebuild Channel objects from a saved snapshot."""
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    channels = []
    for entry in payload["channels"]:
        chunks = [
            Chunk(_from_epoch(row[0]), _from_epoch(row[1]), row[2], row[3])
            for row in entry["chunks"]
        ]
        channels.append(Channel(entry["name"], chunks, entry["slots"],
                                entry["file_bytes"], entry["max_size"]))
    return channels, payload
