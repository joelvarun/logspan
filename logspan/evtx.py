"""Minimal EVTX reader.

Recovers the real chunk layout of a Windows event log channel. A channel is a
ring of 64 KiB chunks and Windows discards a whole chunk at a time, so the
chunk is the unit that decides how much lookback a channel provides.

Two details make it worth reading the real layout instead of modelling it:

  - The record magic also occurs inside BinXml payloads, so the reader walks the
    container structure (file header, then 64 KiB chunks, each with a 512 byte
    header and records laid end to end) and validates every record against the
    trailing copy of its own size that EVTX stores.
  - The service closes a chunk on a flush timer as well as when it fills, so
    real chunks on a low rate channel are often nowhere near full. Measuring
    the occupancy rather than assuming it keeps the retention curve honest.
"""

import datetime
import os
import struct

FILE_MAGIC = b"ElfFile" + bytes([0])
CHUNK_MAGIC = b"ElfChnk" + bytes([0])
RECORD_MAGIC = bytes([0x2A, 0x2A, 0x00, 0x00])

FILE_HEADER_SIZE = 4096
CHUNK_SIZE = 65536
CHUNK_HEADER_SIZE = 512
CHUNK_CAPACITY = CHUNK_SIZE - CHUNK_HEADER_SIZE
RECORD_HEADER_SIZE = 24

FILETIME_EPOCH = datetime.datetime(1601, 1, 1)
MIN_YEAR = 2000
MAX_YEAR = 2100


class EvtxError(Exception):
    pass


class Chunk:
    """One populated 64 KiB chunk: the unit Windows discards."""

    __slots__ = ("first", "last", "record_bytes", "records")

    def __init__(self, first, last, record_bytes, records):
        self.first = first
        self.last = last
        self.record_bytes = record_bytes
        self.records = records


def filetime_to_datetime(value):
    """Convert a Windows FILETIME to a datetime, or None if implausible."""
    if value <= 0:
        return None
    try:
        stamp = FILETIME_EPOCH + datetime.timedelta(microseconds=value // 10)
    except OverflowError:
        return None
    if stamp.year < MIN_YEAR or stamp.year > MAX_YEAR:
        return None
    return stamp


def _read_chunk(blob, base):
    """Parse one chunk slot. Returns a Chunk, or None if empty or absent."""
    if blob[base:base + len(CHUNK_MAGIC)] != CHUNK_MAGIC:
        return None
    pos = base + CHUNK_HEADER_SIZE
    limit = min(base + CHUNK_SIZE, len(blob))
    stamps = []
    total = 0
    while pos + RECORD_HEADER_SIZE <= limit:
        if blob[pos:pos + 4] != RECORD_MAGIC:
            break
        size, _record_id, written = struct.unpack_from("<IQQ", blob, pos + 4)
        if size < RECORD_HEADER_SIZE + 4 or pos + size > limit:
            break
        # EVTX repeats the record size in the last four bytes. A mismatch means
        # the walk has lost alignment, so stop rather than emit junk.
        (trailer,) = struct.unpack_from("<I", blob, pos + size - 4)
        if trailer != size:
            break
        stamp = filetime_to_datetime(written)
        if stamp is not None:
            stamps.append(stamp)
            total += size
        pos += size
    if not stamps:
        return None
    return Chunk(min(stamps), max(stamps), total, len(stamps))


def read_chunks(path):
    """Return (chunks, slots, file_bytes) for one .evtx file.

    chunks are the populated chunks sorted by time, which is not file order:
    an EVTX file is a ring, so once a channel wraps the oldest surviving chunk
    is no longer the first chunk in the file. slots is the number of 64 KiB
    chunk slots the file currently occupies on disk.
    """
    file_bytes = os.path.getsize(path)
    with open(path, "rb") as handle:
        blob = handle.read()
    if blob[:len(FILE_MAGIC)] != FILE_MAGIC:
        raise EvtxError("not an EVTX file: %s" % path)
    chunks = []
    slots = 0
    base = FILE_HEADER_SIZE
    while base + CHUNK_HEADER_SIZE <= len(blob):
        slots += 1
        chunk = _read_chunk(blob, base)
        if chunk is not None:
            chunks.append(chunk)
        base += CHUNK_SIZE
    chunks.sort(key=lambda item: item.first)
    return chunks, slots, file_bytes


def channel_name(path):
    """Recover the channel name from an EVTX filename.

    Windows escapes the '/' in a channel name as '%4' on disk.
    """
    stem = os.path.basename(path)
    if stem.lower().endswith(".evtx"):
        stem = stem[:-5]
    return stem.replace("%4", "/")
