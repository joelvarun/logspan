"""Exact retention curves for a Windows event log channel.

Windows does not drop individual events: when a channel is full it discards the
whole oldest 64 KiB chunk. So the lookback a channel provides is a step
function of its configured MaxSize, with one step per chunk, and the step
heights come from the real arrival pattern rather than from any average rate.

Inside the range the file can witness, this module reads that step function
straight off the real chunk layout. Past it, extra chunks are credited at a rate
measured from the same file, under either of two policies:

  mean      each extra chunk buys the channel's mean observed hours per chunk
  sustained each extra chunk buys occupancy / busiest-sustained-rate hours,
            which is pessimistic and therefore gives a lower bound on lookback
"""

import bisect

CHUNK_SIZE = 65536
CHUNK_CAPACITY = CHUNK_SIZE - 512
FILE_HEADER_SIZE = 4096

# Windows requires MaxSize to be a multiple of 64 KiB and the Event Log service
# rejects anything below 1 MiB.
MIN_CHUNKS = 16

# A sustained rate measured over too short a window is just a burst. Six hours
# is long enough to average out boot and logon storms.
SUSTAINED_WINDOW_HOURS = 6.0


def _hours(later, earlier):
    return (later - earlier).total_seconds() / 3600.0


class Channel:
    """One measured channel and the retention curve read off its chunks."""

    def __init__(self, name, chunks, slots, file_bytes, max_size):
        if not chunks:
            raise ValueError("channel %s has no populated chunks" % name)
        self.name = name
        self.chunks = chunks
        self.slots = slots
        self.file_bytes = file_bytes
        self.max_size = max_size
        self.observed_chunks = len(chunks)
        self.records = sum(c.records for c in chunks)
        self.record_bytes = sum(c.record_bytes for c in chunks)
        self.newest = chunks[-1].last
        self.oldest = chunks[0].first
        self.observed_hours = _hours(self.newest, self.oldest)
        # Measured, not assumed: the service closes chunks on a flush timer as
        # well as when they fill, so real occupancy is well under capacity.
        self.occupancy = self.record_bytes / self.observed_chunks
        self.mean_rate = (self.record_bytes / self.observed_hours
                          if self.observed_hours > 0 else 0.0)
        self.sustained_rate = self._sustained_rate()
        # hours_curve[k] is the lookback from keeping the newest k chunks.
        self.hours_curve = [0.0]
        for k in range(1, self.observed_chunks + 1):
            self.hours_curve.append(
                _hours(self.newest, chunks[self.observed_chunks - k].first)
            )

    def _sustained_rate(self):
        """Highest byte rate sustained over any window of >= 6 hours."""
        chunks = self.chunks
        if len(chunks) < 2:
            return self.mean_rate
        prefix = [0]
        for chunk in chunks:
            prefix.append(prefix[-1] + chunk.record_bytes)
        best = 0.0
        end = 0
        for start in range(len(chunks)):
            if end < start:
                end = start
            while (end < len(chunks) - 1
                   and _hours(chunks[end].last,
                              chunks[start].first) < SUSTAINED_WINDOW_HOURS):
                end += 1
            span = _hours(chunks[end].last, chunks[start].first)
            if span >= SUSTAINED_WINDOW_HOURS:
                best = max(best, (prefix[end + 1] - prefix[start]) / span)
        return best if best > 0 else self.mean_rate

    def configured_chunks(self):
        """Chunk count the service is configured to keep."""
        return max(MIN_CHUNKS, self.max_size // CHUNK_SIZE)

    def saturated(self):
        """True if the ring is actually cycling, so observed_hours is the real
        retention this channel delivers today.

        Both halves are needed. The file must have grown to MaxSize, because a
        file still growing has not discarded anything yet. And every slot must
        hold data, because an EVTX file never shrinks, so a channel that was
        cleared keeps a large, mostly empty file.
        """
        grown = self.file_bytes >= FILE_HEADER_SIZE + self.max_size - CHUNK_SIZE
        return grown and self.observed_chunks >= self.slots - 1

    def hours_per_extra_chunk(self, mode):
        """Lookback bought by one chunk past what the file can witness."""
        if mode == "mean":
            if self.observed_chunks == 0:
                return 0.0
            return self.observed_hours / self.observed_chunks
        if mode == "sustained":
            if self.sustained_rate <= 0:
                return 0.0
            return self.occupancy / self.sustained_rate
        raise ValueError("unknown extrapolation mode: %r" % mode)

    def retention_hours(self, chunks, mode="sustained"):
        """Lookback in hours when the channel is given `chunks` chunks."""
        if chunks <= 0:
            return 0.0
        if chunks <= self.observed_chunks:
            return self.hours_curve[chunks]
        step = self.hours_per_extra_chunk(mode)
        return (self.hours_curve[self.observed_chunks]
                + (chunks - self.observed_chunks) * step)

    def min_chunks_for(self, hours, mode="sustained"):
        """Smallest legal chunk count delivering at least `hours` of lookback.

        Exact inversion of a monotone non-decreasing step function: binary
        search inside the measured range, closed form past it. Returns None if
        the channel cannot reach the target at any size.
        """
        if hours <= 0:
            return MIN_CHUNKS
        measured_max = self.hours_curve[self.observed_chunks]
        if hours <= measured_max:
            return max(MIN_CHUNKS, bisect.bisect_left(self.hours_curve, hours))
        step = self.hours_per_extra_chunk(mode)
        if step <= 0:
            return None
        extra = -(-(hours - measured_max) // step)
        return max(MIN_CHUNKS, self.observed_chunks + int(extra))

    def extrapolated_at(self, chunks):
        """True if this size reaches past what the file can witness."""
        return chunks > self.observed_chunks
