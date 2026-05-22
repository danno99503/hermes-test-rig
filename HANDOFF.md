# Phase 2.9 → Phase 3 Handoff

## What's fixed

**scenedetect 0.6.4 callback crash (IndexError: list index out of range)**
- Root cause: `_process_frame` accesses `self._frame_buffer[buffer_index]` before invoking callback. `buffer_index = cut_frame_num - (frame_num + 1)` goes out of range. Bug is in the buffer-index computation, not the callback invocation or signature.
- Any non-None `callback` crashes identically regardless of arity. `callback=None` is the workaround.
- **02_scenes.py**: `callback=None` hardcoded. Progress reporting removed. Full scene list read from `SceneManager.get_scene_list()` post-detection.
- Upstream issue draft filed at `logs/upstream_issue_draft.md`.

**Filter threshold changed: ≥3s → ≥1s (post-detection, Python-side)**
- The ≥3s check is in `detect_scenes()` post-processing (`duration >= min_scene_len`), NOT in ContentDetector's `min_scene_len` (which operates in frames internally).
- Rationale: V1 (6fa1129f) raw histogram at threshold=27 showed 89 flicker scenes (<0.5s) and a 69-scene cluster at 2–2.5s (real content rhythm). The ≥3s filter discarded the 2–2.5s cluster. ≥1s retains it.
- V1 result: 179 raw → 83 kept (expected ~85 per ground truth). V3 result: 5 → 5 (unchanged, all ≥1s).

**DONE line disambiguated**
- `total duration Xs` → `clip_duration_sum=Xs` (sum of extracted clip durations, not wall-clock runtime).

## What's deferred

**Per-video threshold tuning**
- V1 at threshold=27 still has slight overcount (83 vs ~85 expected). V3 is within range at 5 vs 1–5 expected.
- If future videos show systematic over/undercounting, threshold may need per-content-type adjustment (e.g., different values for V1-type vs V3-type content).
- Flag as first item in Phase 3 prep; do not change default=27.0 yet.

**Upstream scenedetect issue**
- Not filed: no GitHub auth on this machine. Draft exists at `logs/upstream_issue_draft.md` with full repro, stack trace, and workaround.

## Phase 3 Findings — Loop Detection (03_loops.py)

**Headline: 0/85 loops detected. Signal-absent verdict.**

The autocorrelation detector is functioning correctly. The content has no sub-scene cycles at the current sample rate and hash granularity.

---

### Signal-strength table

| Video | Scene | n (frames) | noise_floor | max_similarity | peak @ lag | prominence | prom_ratio | verdict |
|---|---|---|---|---|---|---|---|---|
| V3 | 1 | 114 | ~63 | 63.01 | none | — | — | no_significant_peak |
| V3 | 2 | 38 | ~54 | 54.65 | none | — | — | no_significant_peak |
| V3 | 3 | 527 | ~31.6 | 35.43 | **130.0s** | 6.43 | **0.19** | no_loop |
| V3 | 4 | 78 | ~57 | 57.84 | none | — | — | no_significant_peak |
| V3 | 5 | 277 | ~39.2 | 43.91 | **63.75s** | 11.91 | **0.32** | no_loop |
| V1 | longest (s80) | 15 | ~64 | 64.00 | none | — | — | no_significant_peak |
| V1 | 2–2.5s cluster (s20) | 8 | ~62.6 | 63.71 | none | — | — | no_significant_peak |
| V1 | 1–1.5s cluster (s50) | 8 | ~52.9 | 54.00 | none | — | — | no_significant_peak |

**03_loops.py parameters (confirmed):**
- Sample rate: 4fps (`--sample-fps`, configurable)
- Verdict threshold: `prominence_ratio > 1.5` → loop; `> 1.0` → no loop
- Confidence: high (ratio > 2.0 AND repeats ≥ 2), med (ratio > 1.5), low (ratio > 1.0)
- `find_peaks`: `prominence=5.0` (margin=5.0 in code)
- Min cycle length: encoded in `max_lag = n // 2`

---

### Conclusions

- **V1 scenes (8–15 frames)**: noise_floor ≈ max_similarity ≈ 64 — all frames hash nearly identically. Near-static/fade content, no exploitable structure. Autocorrelation cannot find cycles in uniform content regardless of threshold.
- **V3 scenes 1, 2, 4**: no significant peaks at all.
- **V3 scenes 3 & 5**: real peaks exist (prominences 6.43, 11.91), but prom_ratios of 0.19 and 0.32 are 5–8× below the 1.5 threshold. Not a calibration gap — the signal is genuinely weak.
- **V3 scene 3 peak at lag=130s / 131.7s scene**: at the structural boundary; one near-full-length match is an edge artifact, not a cycle.

**The detector is working. The content lacks sub-scene cycles at 4fps pHash granularity.**

---

### Open question — answered, closed

Would a higher sample rate (8fps, 16fps) or a different frame descriptor surface cycles? **8fps re-run completed. Answer: no.** Prom_ratio flat across 4fps→8fps (0.19→0.16 for V3 s3, 0.32→0.34 for V3 s5). Peak lags stable. 16fps skipped — would raise noise floor without sharpening cycle signal. See "Phase 3 follow-up: 8fps re-run" below.

---

## Phase 3 Follow-up: 8fps Re-run

### What was tested

Re-ran 03_loops.py on V1 and V3 at `--sample-fps 8.0` to resolve the "signal-absent vs granularity-limited" question.

### Comparison table

**V3 Scene 3 (131.7s)**

| fps | n frames | max_sim | peak @ lag | prominence | prom_ratio | verdict |
|---|---|---|---|---|---|---|
| 4 | 527 | 35.43 | 35.43 @ 130.0s | 6.43 | 0.19 | no_loop |
| 8 | 1054 | 59.00 | 35.38 @ 130.1s | 5.20 | 0.16 | no_loop |

**V3 Scene 5 (69.3s)**

| fps | n frames | max_sim | peak @ lag | prominence | prom_ratio | verdict |
|---|---|---|---|---|---|---|
| 4 | 277 | 43.91 | 43.91 @ 63.75s | 11.91 | 0.32 | no_loop |
| 8 | 554 | 62.67 | 44.04 @ 57.38s | 12.73 | 0.34 | no_loop |

**V1 representative scenes @ 8fps**

| Scene | n @ 8fps | max_sim | verdict |
|---|---|---|---|
| s80 longest | 29 | 64.00 | no_peaks (near-uniform hashes) |
| s20 2–2.5s cluster | 17 | 63.88 | no_peaks |
| s50 ~2s | 17 | 52.40 | no_peaks |

### Conclusions

- Prom_ratio is **flat across sample rates** (0.19→0.16 and 0.32→0.34). Higher sample rate does not sharpen cycle signal.
- Peak lags are **stable** (130.0s→130.1s, 63.75s→57.38s), consistent with real peaks, but still far below the 1.5 verdict threshold.
- V1 scenes: still no peaks. Near-uniform hashes at any sample rate.
- **Signal-absent confirmed.** The content lacks sub-scene cycles at pHash granularity regardless of 4fps vs 8fps.
- 16fps skipped — would add more near-uniform frames, raising noise floor without improving cycle detectability.

### Artifact overwrite incident

**Bug: 03_loops.py does not parameterize output filenames by sample rate.** Running with `--sample-fps 8.0 --force` overwrote `logs/<id>_loops.json` and `logs/<id>_scene_NN_correlation.png` in-place, destroying the original 4fps artifacts.

4fps artifacts are **not recoverable** (no git, no backup). The 4fps results are partially recoverable from the log file (`logs/67ec9978_03_loops.log` contains both run entries for each scene), but the structured JSON is gone.

**Script fix needed (deferred):** `logs/<id>_loops_<fps>fps.json` and `logs/<id>_scene_NN_correlation_<fps>fps.png`.

**Fixed May 22, 2026.** Existing 8fps artifacts retained at legacy filenames; future runs use `_<fps>fps` suffix.

---

## Phase 3 Artifact provenance

**V1 scenes JSON (`logs/6fa1129f_scenes.json`, 80 scenes):**
- Produced by 02_scenes.py run at **12:43:52** (third run log entry) with `min_scene_len: 1.0s` — i.e., **post-patch default**.
- This is the run that generated the 80-scene JSON used as input to 03_loops.py.
- Result: 80 scenes, all ≥ 1s, with a prominent 69-scene cluster in the 2–2.5s range.
- **Accept as Phase 3 artifact** — no re-run needed.

## Phase 4 Summary — Audio Extraction (04_audio.py)

NEW CONVENTION: `logs/{id}_04_audio.json` is written ONLY on failure/skip.
Success cases write log + m4a only, as before. Presence of the JSON indicates
the audio stage did not produce a sample for that video, with structured reason
in the file. Absence of JSON + presence of {id}_sample.m4a = success.
V1 (6fa1129f) and V3 (67ec9978) will not have this JSON; that is correct.

| Video | Source duration | Audio window | Result |
|---|---|---|---|
| V1 (6fa1129f) | 222s | 60–150s | ✓ 90.0s AAC, 2ch, 1518604 bytes |
| V2 (052e9e16) | 30s | 60–150s | ✗ skipped — window doesn't fit. JSON stub at `logs/052e9e16_04_audio.json` |
| V3 (67ec9978) | 259s | 60–150s | ✓ 90.0s AAC, 2ch, 1526400 bytes |

**Decisions logged:**
- V1 scenes JSON is **post-patch** (min_scene_len=1.0s, 12:43:52 run). Accepted as Phase 3 artifact.
- V2 audio handled via **option (a)** — skip with stub record. V2 is the "expected empty" case from Phase 2, audio treated consistently.

---

## Phase 4 Artifact provenance

- V1: `audio/6fa1129f_sample.m4a` — 90s AAC, 2ch, from t=60s
- V3: `audio/67ec9978_sample.m4a` — 90s AAC, 2ch, from t=60s
- V2: `logs/052e9e16_04_audio.json` — stub record, audio not extracted (video too short for window)

**04_audio.py stub fix (Amendment 1):**
- Added write_stub() function inside main() for "video_not_found" and "audio_extraction_failed" cases
- Replaces sys.exit(1) with stub-writing + clean return
- Stub written to logs/{video_id}_04_audio.json
- V1/V3 success path unchanged (log + m4a only, no JSON)

---

## Pipeline Status Summary

### Artifact inventory by video

**Note on metadata file sizes:** 052e9e16's metadata is 491 KB; 53e0cf5d's metadata is 66 KB. 052e9e16 is 7.4× larger despite being a 30s loop vs a 962s video — opposite of what duration would predict, likely because the loop has richer descriptor/format data from yt-dlp. The real reason the original artifact inventory missed metadata/53e0cf5d.json is that the inventory didn't enumerate the `metadata/{id}.json` pattern for any video. Caught here via exhaustive find.

| Artifact | V1 (6fa1129f) | V2 (052e9e16) | V3 (67ec9978) |
|---|---|---|---|
| source video | ✓ videos/6fa1129f.mp4 | ✓ videos/052e9e16.mp4 | ✓ videos/67ec9978.mp4 |
| metadata | ✓ metadata/6fa1129f.json | ✓ metadata/052e9e16.json (491 KB) | ✓ metadata/67ec9978.json |
| scene clips | ✓ scenes/scene_01–80.mp4 | ✗ none (0 scenes) | ✓ scenes/scene_01–05.mp4 |
| scenes.json | ✓ 80 scenes | ✓ 0 scenes | ✓ 5 scenes |
| loop clips | ✗ none (0/80 loops) | ✗ none (0/0) | ✗ none (0/5 loops) |
| loops.json | ✓ 80 no-loop verdicts | ✓ 0 scenes (empty input) | ✓ 5 no-loop verdicts |
| correlation plots | ✓ 80 PNGs | ✗ N/A (0 scenes) | ✓ 5 PNGs |
| audio sample | ✓ audio/6fa1129f_sample.m4a | ✗ skipped (window 60–150s doesn't fit 30s) | ✓ audio/67ec9978_sample.m4a |
| audio stub JSON | ✗ not present (success) | ✓ logs/052e9e16_04_audio.json (future) | ✗ not present (success) |
| per-stage logs | ✓ 01–04 all present | ✓ 01–03 present; 04 pending (stub) | ✓ 01–04 all present |

### Phase-by-phase outcomes

| Phase | V1 | V2 | V3 |
|---|---|---|---|
| 01_download | ✓ 222s, 1080p | ✓ 30s, 60fps | ✓ 259s, 1080p |
| 02_scenes | ✓ 80 scenes (179 raw @ thresh=27, ≥1s filter) | ✓ 0 scenes (animated loop, no cuts) | ✓ 5 scenes |
| 03_loops | ✗ 0/80 loops — signal absent | N/A (0 scenes) | ✗ 0/5 loops — signal absent |
| 04_audio | ✓ 90s AAC extracted | ✗ skipped (window 60–150s doesn't fit 30s) | ✓ 90s AAC extracted |

### Known issues carried forward

**scenedetect 0.6.4 callback buffer-index bug**
- File: `logs/upstream_issue_draft.md`
- Status: workaround applied (`callback=None` in 02_scenes.py). Draft needs filing — no GitHub auth on this machine.
- Action needed: file upstream when auth is available.

**4fps pHash loop detection — signal-absent**
- No cycles found in any of 85 scenes across V1 and V3.
- V3 scenes 3 & 5 have real peaks but prom_ratios of 0.19 and 0.32 vs threshold 1.5 — genuinely weak signal, not threshold miscalibration.
- V1 scenes too short and near-static for autocorrelation.
- Open question: would higher sample rate (8fps, 16fps) or different descriptor (dhash, color histogram) surface cycles? Not investigated.

### Open items for future runs

- **V2 source data gap**: V2 (052e9e16, animated fireplace loop) had its video downloaded (30s, 60fps). 02_scenes correctly identified 0 scenes (seamless loop). Audio stage requires window 60–150s which doesn't fit 30s video — handled via stub. V2 is complete except for correlation PNGs (0 scenes = nothing to correlate).
- **Per-video threshold tuning**: V1 overcounts slightly (80 scenes vs ~85 expected) at threshold=27. Could be tuned separately from V3.
- **03_loops.py output filename bug**: artifacts are overwritten when re-running at a different sample rate. Needs `logs/<id>_loops_<fps>fps.json` and `logs/<id>_scene_NN_correlation_<fps>fps.png`. Not critical for single-rate runs, but breaks reproducibility for comparative testing.

---

## V2 Cleanup — May 22, 2026

**YUngJAyt4dg detour (reverted same day):**
- URL swapped into slot 2 ad-hoc (not from manifest/validation) at 05:20 May 22
- 01_download: downloaded as 53e0cf5d, 962s, 1920×1080, 30fps
- 02_scenes: 2 scenes detected (937s + 25s) — not the 0-scene loop slot 2 expected
- 03_loops / 04_audio: not run
- Reverted: URL restored to Ldjwl3h0EQE, V2 restored to fireplace (052e9e16)
- Detour artifacts (53e0cf5d.*, metadata/53e0cf5d.json) deleted from disk

**Phantom local ID bug (f37de07d):**
- Root cause is human error in Phase 4, not a script defect. 04_audio.py behaved correctly given the wrong input. Amendment 1's patch is a hardening change to make future failures self-documenting via JSON stub, not a fix for the phantom itself.
- f37de07d never had a video downloaded — 04_audio exited with "Video not found"
- Stub record was intended for f37de07d_audio.json but never persisted to disk
- V1 and V3 not affected (run through run_all.sh with correct IDs)
- **04_audio.py stub fix:** Added write_stub() function inside main() for "video_not_found" and "audio_extraction_failed" cases. Replaces sys.exit(1) with stub-writing + clean return. V1/V3 success path unchanged (log + m4a only, no JSON).

**V2 state after cleanup:**
- URL: Ldjwl3h0EQE (→ video_id: 052e9e16)
- video: 30s fireplace loop, 12.3 MB, 60fps ✓
- 02_scenes: 0 scenes ✓
- 03_loops: empty input ✓
- 04_audio: skipped + JSON stub at logs/052e9e16_04_audio.json ✓

**Note on metadata file sizes:** 052e9e16's metadata is 491 KB; 53e0cf5d's metadata is 66 KB. 052e9e16 is 7.4× larger despite being a 30s loop vs a 962s video — opposite of what duration would predict, likely because the loop has richer descriptor/format data from yt-dlp. The real reason the original artifact inventory missed metadata/53e0cf5d.json is that the inventory didn't enumerate the `metadata/{id}.json` pattern for any video. Caught here via exhaustive find.

**Usable as-is:**
- ✓ Title, repo, version, platform
- ✓ Minimal repro with precondition
- ✓ Full stack trace
- ✓ Root cause analysis (buffer_index computation)
- ✓ Workaround with code sample

**Missing / needs attention before filing:**
- Nothing critical. The draft is complete and accurate.

**Nice-to-have (not blockers):**
- No GitHub auth on this machine — needs to be filed from a machine with GH credentials
- Could add a comment that the workaround is applied in our pipeline (not needed for the issue report itself, useful context for us)