# Hermes Project Brief — Video Pipeline Test Rig

## Purpose
A throwaway test rig to validate the mechanical pipeline:
download → scene split → loop (cycle) detection → audio extraction.
This is **not** production. Production runs on Botman/MaxClaw infrastructure.

## Vision Constraint
The test machine has **no vision model**. The test rig validates only the
mechanical pipeline. Visual quality judgments are made by the human operator AFTER the
pipeline runs, by reviewing the generated scene clips, loop clips, and
HTML review index. The operator does not pre-watch source videos.
MaxClaw vision integration is Phase B, not part of this test.

## Pipeline Stages
1. `01_download.py` — yt-dlp, 1080p where available, h264+aac
2. `02_scenes.py` — PySceneDetect, scene clips (video-only)
3. `03_loops.py` — pHash periodicity estimation per scene (see Loop Definition)
4. `04_audio.py` — single 90s audio sample per video (60s–150s window)

## Loop Definition (Important)
A "loop" in this project means the **cycle period** of the animation within
a scene. Loops are typically NOT seamless — visible wraps are expected and
acceptable. The detector estimates periodicity, not seamlessness.

- Typical scene: 5–15 seconds of animation
- Within a scene: may cycle back to start (imperfectly) one or more times,
  or play once before a cut
- Detector outputs: cycle length, number of repeats, confidence score, OR
  "no detectable cycle" verdict

Algorithm: compute pHash for all sampled frames, run autocorrelation across
the hash distance sequence, identify dominant period if peak strength exceeds
threshold. No fixed Hamming-distance threshold — confidence is from
peak prominence relative to noise floor.

## What This Test Validates (Phase A)
- Scene boundaries match human judgment within ~10%
- Detected loop cycles, when watched, match observed animation periodicity
- "No loop" verdict correctly issued for non-cycling scenes
- Audio sample is clean, correctly windowed, correctly synced
- Each stage completes within expected wall-clock budget
- Pipeline runs end-to-end without manual intervention

## What This Test Does NOT Validate (Phase B, later)
- Description generation (requires MaxClaw vision)
- Description quality
- Sheets/R2 integration
- Production retry / queueing logic
- End-to-end latency including vision

## Test Exit Criteria
The test is complete when ALL of the following hold for all 3 test videos:
- [ ] Pipeline runs end-to-end without manual intervention
- [ ] Scene clips, when reviewed, show clean cuts at sensible boundaries
- [ ] Detected loop clips, when reviewed, show clear animation cycles
- [ ] "No loop" verdicts issued correctly for non-cycling scenes
- [ ] Audio extracted cleanly with correct timing
- [ ] No stage exceeds 3x expected wall-clock budget
- [ ] All artifacts produced in expected paths with expected naming
- [ ] HTML review index renders all clips for each video

## Conventions

### File Layout
```
videos/{video_id}.mp4
scenes/{video_id}_scene_{NN}.mp4
loops/{video_id}_scene_{NN}_loop.mp4   (only if loop detected)
audio/{video_id}_sample.m4a
subtitles/{video_id}.{lang}.vtt        (if available)
metadata/{video_id}.json               (yt-dlp metadata, chapters, etc.)
logs/{video_id}_{stage}.log
logs/{video_id}_index.html             (review page)
ground_truth.txt                        (operator's expected outputs and judgments)
```

### Idempotency
- All stages: skip if output exists. Use `--force` to overwrite.
- 01_download.py: skip if videos/{video_id}.mp4 exists.
- 02_scenes.py: skip if scenes/{video_id}_scene_01.mp4 exists.
- 03_loops.py: skip if logs/{video_id}_loops.json exists.
- 04_audio.py: skip if audio/{video_id}_sample.m4a exists.

### Local Cache Retention
Keep the most recent 20 video_id artifact sets locally. When a 21st video is
processed, evict the oldest by mtime (across videos/, scenes/, loops/, audio/,
subtitles/, metadata/, logs/). Implement as `cleanup.py --keep 20` and call
it at the end of run_all.sh.

### Logging
- Python `logging` module, dual handlers
- Console: StreamHandler at INFO (--debug for DEBUG, --quiet for WARNING)
- File: FileHandler to logs/{video_id}_{stage}.log at DEBUG
- Format: [%(asctime)s] %(levelname)s %(message)s, time format %H:%M:%S
- Stage headers: === STAGE NAME ===
- Stage footers: === DONE: <summary> ===
- Long ops: progress at least every 15 seconds
- Errors: log attempted action, command, tool stderr, suggested next step

### Determinism
- Pin all dependencies in requirements.txt with == (except yt-dlp, which uses >=)
- ffmpeg: -map_metadata -1, fixed encoder settings
- Log ffmpeg --version and library versions at start of each run

### Subtitles & Metadata
- yt-dlp: download auto and manual subs (en preferred), write VTT
- yt-dlp: write info.json with full metadata including chapters
- Files: subtitles/{video_id}.{lang}.vtt, metadata/{video_id}.json
- These are passed to MaxClaw downstream; not used for test validation

### Audio Scope
- One 90s audio sample per video (60s–150s window), not per scene
- Scene clips are video-only

## Wall-Clock Budgets (rough)
For a 2-hour 1080p video:
- Download: 5–10 min depending on connection
- Scene detection: 5–10 min
- Loop detection (all scenes): 10–20 min
- Audio extraction: <1 min
- Total: ~30 min per video, ~90 min for 3 videos

If a stage exceeds 3x its budget, abort and investigate.

## Test Videos
Three videos chosen for coverage of EASY / HARD / WEIRD pipeline behavior.
URLs recorded in ground_truth.txt. Operator records pass/fail verdict
per video AFTER reviewing pipeline output via the HTML review index.

## Scripts to Build (Hermes — Phase 2)

### 01_download.py
Args: <youtube_url> [--force] [--debug] [--quiet]
- Generate video_id as 8-char hash of canonical URL
- Skip if videos/{video_id}.mp4 exists (unless --force)
- yt-dlp: 1080p preferred, h264+aac, single mp4 file
- Also fetch: auto+manual subtitles (VTT, en preferred) → subtitles/
- Also fetch: full metadata including chapters → metadata/{video_id}.json
- After download: ffprobe the file, log resolution/fps/codec/duration
- Log download progress via yt-dlp's progress hook every 15s minimum

### 02_scenes.py
Args: <video_id> [--threshold 27.0] [--min-scene-len 3.0] [--force] [--debug] [--quiet]
- Skip if scenes/{video_id}_scene_01.mp4 exists (unless --force)
- PySceneDetect ContentDetector with given threshold
- Filter scenes shorter than --min-scene-len (default 3.0s)
- Extract scene clips: video-only (no audio), copy codec where possible
- Naming: scenes/{video_id}_scene_{NN}.mp4 (zero-padded)
- Write logs/{video_id}_scenes.json with: scene_count, list of {n, start, end, duration, path}
- Log progress: every 10% of frames scanned, or every 15s minimum

### 03_loops.py
Args: <video_id> [--sample-fps 4] [--force] [--debug] [--quiet]
- Skip if logs/{video_id}_loops.json exists (unless --force)
- For each scene clip:
  1. Extract frames at sample-fps via ffmpeg (CFR), to tempdir (auto-cleaned)
  2. Compute pHash for each frame (imagehash.phash)
  3. Build self-similarity / autocorrelation of hash distances
  4. Find dominant period:
     - If clear autocorrelation peak (prominence > noise floor by configured margin):
       record cycle_length_seconds, repeats_observed, confidence (high/med/low)
     - Else: verdict = "no_loop" (scene is single play-through)
  5. If loop detected: extract one cycle as loops/{video_id}_scene_{NN}_loop.mp4
  6. Write logs/{video_id}_scene_{NN}_correlation.png (autocorrelation plot)
- Aggregate output: logs/{video_id}_loops.json with per-scene results
- Confidence rubric (initial heuristic; tune during testing):
  - high: peak prominence >2x noise floor AND >=2 repeats observed
  - med:  peak prominence >1.5x noise floor
  - low:  detectable but weak peak
  - no_loop: no peak above threshold
- Log per-scene progress; pHash phase should report every 15s

### 04_audio.py
Args: <video_id> [--start 60] [--duration 90] [--force] [--debug] [--quiet]
- Skip if audio/{video_id}_sample.m4a exists (unless --force)
- ffmpeg: extract <duration>s starting at <start>s, copy aac codec
- Probe output and log codec/bitrate/channels/duration

### run_all.sh (or run_all.py)
- Args: <youtube_url>
- Runs 01 → 02 → 03 → 04 in sequence for one video
- Streams all output to console AND tees to logs/master.log
- After all stages: generate logs/{video_id}_index.html
- After index: run cleanup.py --keep 20

### cleanup.py
- Args: --keep N
- Lists all video_ids by mtime of videos/{id}.mp4
- For any beyond top N: delete all artifacts across all directories
- Log what was evicted

### review.py (generates HTML index)
- Args: <video_id>
- Output: logs/{video_id}_index.html, self-contained
- Sections:
  1. Header: video_id, source URL, duration, resolution, run timestamp
  2. Scene clips: <video controls> for each, with start/end/duration
  3. Loop clips: <video controls> for each detected loop, with cycle_length,
     repeats, confidence; plus inline correlation plot image
  4. Audio sample: <audio controls>
  5. Subtitle preview: first ~50 lines of VTT in <pre>
  6. Metadata table: chapters, tags, description (truncated)
- Open in any browser, no server needed

## Logging Requirements (All Scripts)
- Python `logging`, dual handlers (console INFO, file DEBUG)
- Format: [%(asctime)s] %(levelname)s %(message)s, %H:%M:%S
- Each stage starts with === STAGE NAME === and ends with === DONE: <summary> ===
- Log all input parameters and probed file properties at start
- Long operations (>30s expected): progress every 15s minimum
- All threshold checks: log values and outcomes
- Errors: include attempted action, command, tool stderr, suggested next step
- --debug enables DEBUG on console; --quiet drops console to WARNING
- Each script logs its ffmpeg --version and library versions at startup

## Out of Scope for This Test Rig
Do NOT implement: MaxClaw integration, description generation, Sheets, R2,
production retry logic, queueing, or any vision-dependent step.
