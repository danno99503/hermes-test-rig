#!/usr/bin/env bash
#
# run_all.sh — run the full video pipeline: download → scenes → loops → audio
# Then generate review HTML and evict old artifacts.
#
# Usage: ./run_all.sh <youtube_url> [--force]
#
# All output is streamed to console AND tee'd to logs/master.log.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV="$ROOT/venv/bin"
LOG_DIR="$ROOT/logs"

FORCE_FLAG=""
if [[ "${2:-}" == "--force" ]]; then
    FORCE_FLAG="--force"
fi

# ---- ensure log dir exists ---------------------------------------------- #
mkdir -p "$LOG_DIR"

# ---- log with tee ------------------------------------------------------- #
LOGFILE="$LOG_DIR/master.log"
exec > >(tee -a "$LOGFILE") 2>&1

# ---- helpers ------------------------------------------------------------ #
info() { echo "[$(date '+%H:%M:%S')] INFO  $*"; }
error() { echo "[$(date '+%H:%M:%S')] ERROR $*" >&2; }

# Compute video_id (same scheme as 01_download.py)
compute_video_id() {
    local url="$1"
    # yt-dlp canonicalises URLs; do the same here
    # Strip &t= param, keep only ?v=id
    local canon
    canon=$(echo "$url" | python3 -c "
import sys, urllib.parse, hashlib
url = sys.stdin.read().strip()
parsed = urllib.parse.urlparse(url)
qs = urllib.parse.parse_qs(parsed.query)
for k in ('v', 'video_id'):
    if k in qs:
        print(f'https://www.youtube.com/watch?v={qs[k][0]}')
        break
else:
    print(url.strip())
")
    echo "$canon" | python3 -c "
import sys, hashlib
canon = sys.stdin.read().strip().encode()
print(hashlib.md5(canon).hexdigest()[:8])
"
}

# ---- main --------------------------------------------------------------- #
URL="$1"

echo "============================================================"
echo "HERMES VIDEO PIPELINE"
echo "URL: $URL"
echo "Force: ${FORCE_FLAG:-no}"
echo "============================================================"

info "Computing video_id..."
VIDEO_ID=$(compute_video_id "$URL")
info "video_id: $VIDEO_ID"

# Record versions
info "=== Environment ==="
$VENV/python --version
ffmpeg -version 2>&1 | head -1
$VENV/python -c "import yt_dlp, scenedetect, imagehash, scipy, numpy; print(f'yt-dlp={yt_dlp.version.__version__}, scenedetect={scenedetect.__version__}, imagehash={imagehash.__version__}, scipy={scipy.__version__}, numpy={numpy.__version__}')"

# ---- stage 01: download ----------------------------------------------- #
echo ""
info "=== STAGE 01: download ==="
if ! $VENV/python "$ROOT/01_download.py" "$URL" $FORCE_FLAG; then
    error "01_download.py failed"
    exit 1
fi

# ---- stage 02: scenes ------------------------------------------------- #
echo ""
info "=== STAGE 02: scenes ==="
if ! $VENV/python "$ROOT/02_scenes.py" "$VIDEO_ID" $FORCE_FLAG; then
    error "02_scenes.py failed"
    exit 1
fi

# ---- stage 03: loops -------------------------------------------------- #
echo ""
info "=== STAGE 03: loops ==="
if ! $VENV/python "$ROOT/03_loops.py" "$VIDEO_ID" $FORCE_FLAG; then
    error "03_loops.py failed"
    exit 1
fi

# ---- stage 04: audio ------------------------------------------------- #
echo ""
info "=== STAGE 04: audio ==="
if ! $VENV/python "$ROOT/04_audio.py" "$VIDEO_ID" $FORCE_FLAG; then
    error "04_audio.py failed"
    exit 1
fi

# ---- generate review -------------------------------------------------- #
echo ""
info "=== Generating review HTML ==="
$VENV/python "$ROOT/review.py" "$VIDEO_ID"

# ---- cleanup ---------------------------------------------------------- #
echo ""
info "=== Running cleanup (keep 20) ==="
$VENV/python "$ROOT/cleanup.py" --keep 20

info "=== DONE: pipeline complete for $VIDEO_ID ==="
echo ""
echo "Review HTML: $LOG_DIR/${VIDEO_ID}_index.html"