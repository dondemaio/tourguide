#!/bin/sh
set -eu

# The native server keeps its normal lifecycle, health check and signal handler.
# The optional bulk worker exits independently, and resumes from the persistent
# cache on the next container start.
python3 -u /pre-render-tiles.py &
exec /run.sh run
