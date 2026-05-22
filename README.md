# Hermes Test Rig

Throwaway test rig for validating a video processing pipeline:
download → scene split → loop detection → audio extraction.

See `HERMES.md` for the full project brief.

## Quickstart

```bash
# Activate the venv (already created by Warp setup)
source venv/bin/activate

# Fill in ground_truth.txt with your three test video URLs and expectations
$EDITOR ground_truth.txt

# Once Hermes builds the pipeline scripts:
./run_all.sh "https://www.youtube.com/watch?v=..."
```

## Status
- [x] Scaffold (Warp)
- [ ] Pipeline scripts (Hermes — Phase 2)
- [ ] Test videos chosen and ground truth recorded
- [ ] Pipeline validated against all three videos

## Directory Layout
- `videos/` — downloaded source videos
- `scenes/` — per-scene video clips
- `loops/` — detected loop cycle clips
- `audio/` — 90s audio samples per video
- `subtitles/` — VTT subtitle files
- `metadata/` — yt-dlp metadata JSON
- `logs/` — per-stage logs and HTML review indexes

## Cache Retention
The most recent 20 videos' artifacts are kept locally. Older artifacts are
evicted automatically at the end of each run.
