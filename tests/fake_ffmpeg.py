"""Ersatz für ffmpeg in den Tests: kopiert die Quelle, scheitert bei "kaputt"."""

import sys
from pathlib import Path

args = sys.argv[1:]
data = Path(args[args.index("-i") + 1]).read_bytes()
if b"kaputt" in data:
    sys.exit("Invalid data")
Path(args[-1]).write_bytes(b"umgewandelt:" + data)
