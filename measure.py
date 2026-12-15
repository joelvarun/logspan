"""Re-measure this Windows machine and write a fresh snapshot.

Reads every .evtx file under the event log directory, asks the Event Log
service for each channel's configured MaxSize, and writes data/channels.json.

Run from an elevated prompt: several channels, Security among them, are not
readable otherwise and would be silently skipped.
"""

import argparse
import glob
import os
import subprocess
import sys

from logspan.collect import collect
from logspan.evtx import channel_name
from logspan.snapshot import save

LOG_DIR = "C:/Windows/System32/winevt/Logs"


def query_max_sizes(log_dir, min_bytes=200000):
    """Ask wevtutil for the configured MaxSize of every sizable channel."""
    sizes = {}
    paths = [p for p in sorted(glob.glob(os.path.join(log_dir, "*.evtx")))
             if os.path.getsize(p) >= min_bytes]
    for index, path in enumerate(paths, 1):
        name = channel_name(path)
        try:
            out = subprocess.run(["wevtutil", "gl", name],
                                 capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if out.returncode != 0:
            continue
        for line in out.stdout.splitlines():
            if "maxSize:" in line:
                try:
                    sizes[name] = int(line.split(":", 1)[1].strip())
                except ValueError:
                    pass
                break
        if index % 25 == 0:
            print("  queried %d of %d channels" % (index, len(paths)))
    return sizes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-dir", default=LOG_DIR)
    parser.add_argument("--out", default=os.path.join("data", "channels.json"))
    parser.add_argument("--note", default="")
    args = parser.parse_args()

    if not os.path.isdir(args.log_dir):
        print("event log directory not found: %s" % args.log_dir)
        print("logspan measures a Windows machine; the analysis itself runs "
              "anywhere from the shipped snapshot.")
        return 2

    print("querying channel configuration")
    sizes = query_max_sizes(args.log_dir)
    print("  %d channels reported a MaxSize" % len(sizes))

    print("reading chunk layouts")
    channels, skipped = collect(log_dir=args.log_dir, max_sizes=sizes,
                                verbose=True)
    print("  %d channels usable, %d skipped" % (len(channels), len(skipped)))

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    save(channels, args.out, host_note=args.note or "measured by measure.py")
    print("wrote %s (%.0f KB)" % (args.out, os.path.getsize(args.out) / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())
