# Phase 2.7 — API Audit Report

**Date:** 2026-05-21
**Scripts audited:** `02_scenes.py`, `03_loops.py`, `04_audio.py`
**Python:** 3.10.12 (venv) | **System:** Linux 5.15.0

---

## Stage 04 — `04_audio.py`

### Library imports

| Import | Version | Methods called | Status |
|--------|---------|----------------|--------|
| `subprocess` | stdlib | `run()` | ✅ Confirmed — stdlib, no API risk |
| `json` | stdlib | `loads()` | ✅ Confirmed — stdlib |
| `logging` | stdlib | `getLogger()`, `FileHandler()`, `StreamHandler()` | ✅ Confirmed |
| `pathlib.Path` | stdlib | various | ✅ Confirmed |
| `ffmpeg` | external (system) | invoked as CLI subprocess | ✅ Uses CLI, not library binding |

**No third-party Python packages are imported in `04_audio.py`.** All audio work is done via subprocess calls to the `ffmpeg` and `ffprobe` system binaries. No API mismatch risk identified.

### Subprocess calls audit

| Call | Timeout | Fallback | Risk |
|------|---------|----------|------|
| `ffprobe -show_streams -show_format` | 30s | returns `{}` | None — ffprobe is stable |
| `ffmpeg` (primary, copy) | 120s | re-encode fallback | None — graceful fallback exists |
| `ffmpeg` (retry, AAC re-encode) | 120s | `sys.exit(1)` | None — terminal failure is correct |

**Stage 04: No mismatches found. No suspected issues.**

---

## Stage 02 — `02_scenes.py`

### Library imports

| Import | Version | Methods called | Status |
|--------|---------|----------------|--------|
| `scenedetect` | 0.6.4 | `open_video()`, `SceneManager()`, `ContentDetector()`, `sm.detect_scenes()`, `sm.get_scene_list()` | ✅ Confirmed (see below) |
| `subprocess` | stdlib | `run()` | ✅ |
| `logging` | stdlib | various | ✅ |
| `json` | stdlib | `dump()` | ✅ |

### Method-by-method audit

#### `open_video(path: str)` → `VideoStream`
- **Called as:** `open_video(str(video_path))` (line 81)
- **Signature:** `(path: str, framerate: Optional[float] = None, backend: str = 'opencv', **kwargs)`
- **Returns:** `scenedetect.video_stream.VideoStream`
- **Status:** ✅ Confirmed correct. Positional `str` argument matches.

#### `ContentDetector(threshold=..., min_scene_len=...)`
- **Called as:** `ContentDetector(threshold=threshold, min_scene_len=min_scene_len)` (line 87)
- **Signature:** `(threshold: float = 27.0, min_scene_len: int = 15, ...)`
- **Note:** Script passes `min_scene_len` as `float` (from argparse `type=float`). `ContentDetector` expects `int`. This is a **probable type mismatch** — Python will coerce `float` to `int` via truncation, which is the intended behavior (3.5 → 3), but it's implicit and not obviously intentional.
- **Status:** ⚠️ **Probable — works by coercion but semantically incorrect type**

#### `sm.detect_scenes(video, show_progress=False, callback=progress_callback)`
- **Called as:** `sm.detect_scenes(video, show_progress=False, callback=progress_callback)` (line 100)
- **Signature:** `(self, video=None, duration=None, end_time=None, frame_skip=0, show_progress=False, callback=None, frame_source=None)`
- **`callback` parameter type:** `Optional[Callable[[numpy.ndarray, int], NoneType]]`
  - The callback is called with `(frame: ndarray, frame_num: int)`, but the script's `progress_callback` has signature `(frame_num: int, total_frames: int)` — only 2 args, no `ndarray`.
  - However, `callback` is **not called** during `detect_scenes` in the current script because `show_progress=False` suppresses it. The callback reference is stored but never invoked.
  - **Status:** ⚠️ **Possible latent bug** — if `show_progress` were ever set to `True`, the callback signature mismatch would crash. Currently harmless since `show_progress=False`.

#### `sm.get_scene_list()` → `List[Tuple[FrameTimecode, FrameTimecode]]`
- **Called as:** `raw_scenes = sm.get_scene_list()` (line 101)
- **Returns:** List of `(start: FrameTimecode, end: FrameTimecode)` tuples
- **Status:** ✅ Confirmed correct

#### `start.get_seconds()`, `end.get_seconds()` — `FrameTimecode.get_seconds()`
- **Called as:** `start_sec = start.get_seconds()`, `end_sec = end.get_seconds()` (lines 111–112)
- **Signature:** `FrameTimecode.get_seconds() -> float` (returns seconds as float)
- **Note:** `FrameTimecode` also has `__float__()` which returns frame number (NOT seconds). The script correctly uses `.get_seconds()`, not `float()`.
- **Status:** ✅ Confirmed correct

#### `float(start)`, `float(end)` — line 132–133 in `extract_clips`
- **Called as:** `start_sec = float(start)` and `end_sec = float(end)` (lines 132–133)
- **Context:** These lines operate on already-converted floats from `detect_scenes()` which already returned plain Python `float` tuples (since `.get_seconds()` was called). Calling `float()` on a Python `float` is a no-op.
- **Status:** ✅ Harmless no-op, though redundant

#### `subprocess.run(cmd, ...)` — ffmpeg clip extraction (lines 156, 173)
- **Called with:** no explicit timeout (relies on default — unlimited)
- **Risk:** No timeout means a stuck encode runs forever. The script does have a retry path, but no overall timeout guard.
- **Status:** ⚠️ **Possible** — no timeout on clip extraction could hang on corrupted input

#### `scenedetect.__version__`
- **Called as:** `scenedetect.__version__` (line 70)
- **Status:** ✅ Available in 0.6.4

---

## Stage 03 — `03_loops.py`

### Library imports

| Import | Version | Methods called | Status |
|--------|---------|----------------|--------|
| `imagehash` | 4.3.1 | `phash(img, hash_size=8)`, `ImageHash` | ✅ Confirmed (fixed) |
| `PIL.Image` | 10.4.0 | `Image.open()` | ✅ Confirmed |
| `numpy` | 1.26.4 | `np.median()`, `np.array()`, `np.argmax()` | ✅ Confirmed |
| `scipy.signal.find_peaks` | 1.13.1 | `find_peaks()` | ✅ Confirmed |
| `subprocess` | stdlib | `run()` | ✅ |

### Method-by-method audit

#### `imagehash.phash(image, hash_size=8, highfreq_factor=4)`
- **Called as:** `imagehash.phash(img, hash_size=8)` (line 122)
- **Signature:** `phash(image, hash_size=8, highfreq_factor=4)` — `@image` must be a **PIL instance**
- **Script path:** Opens frame with `Image.open(str(frame_path))` → passes PIL `Image` object
- **Pre-fix (buggy):** Passed `str(frame_path)` directly — `imagehash` tried to call `.convert()` on the string, causing `AttributeError: 'str' object has no attribute 'convert'`
- **Post-fix (current):** `img = Image.open(str(frame_path)); h = imagehash.phash(img, hash_size=8)` — ✅ **Confirmed fixed**
- **Return type:** `imagehash.ImageHash` (not a string)

#### `imagehash.ImageHash` → `int` conversion (line 123–124)
- **Called as:**
  ```python
  h_str = str(h)
  hashes.append(int(h_str, 16) if isinstance(h, imagehash.ImageHash) else h)
  ```
- **What `str(ImageHash)` returns:** Hex string like `'8000000000000000'`
- **What `int(hex_str, 16)` does:** Converts to integer (e.g., `'8000000000000000'` → `0x8000000000000000`)
- **Note:** `ImageHash.hash` is a `(8,8)` numpy array. `__str__` flattens it to hex via `_binary_array_to_hex`. The conversion chain `ImageHash → str → int` is correct and was the fix applied for the `int() can't convert non-string` error.
- **Status:** ✅ **Confirmed fixed and correct**

#### `numpy.median(signal)` and `numpy.array()`
- **Called as:** `noise_floor = float(np.median(signal))` (line 155), `similarity_signal = 64.0 - signal` (line 160)
- **Status:** ✅ Standard numpy, no API risk

#### `scipy.signal.find_peaks(similarity_signal, prominence=margin)`
- **Called as:** `peaks, properties = find_peaks(similarity_signal, prominence=margin)` (line 168)
- **Signature:** `scipy.signal.find_peaks(x, height=None, threshold=None, distance=None, prominence=None, ...)`
- **Returns:** `(peaks: ndarray, properties: dict)`
- **Properties dict** accessed as `properties["prominences"]` (line 187) — correct, `properties` is a dict with `prominences` key
- **Status:** ✅ Confirmed correct

#### `subprocess.run(..., timeout=timeout_s)` — frame extraction (line 103)
- **Called with:** `timeout_s = max(300, min(3600, int(duration * 0.5) + 120))` (line 89)
- **For 5566s scene:** `max(300, min(3600, 2903))` = **2903s** — ✅ **Confirmed fixed** (was 300s before Phase 2.6)

#### `subprocess.run(..., timeout=60)` — loop clip extraction (line 292)
- **Called with:** fixed `timeout=60` for ffmpeg loop extraction (extracts a short clip)
- **For a 330s cycle from a 5566s scene:** 60s timeout. FFmpeg `copy` codec is fast — 60s is generous.
- **Status:** ✅ Adequate for copy-based extraction

#### `ffprobe -print_format json -show_format` (line 80–85)
- **Returns:** JSON with `"format": {"duration": "..."}` — script reads `data["format"]["duration"]`
- **Status:** ✅ Standard ffprobe JSON output format

---

## Summary

### Stage 04 (`04_audio.py`)
| Issue | Confidence | Detail |
|-------|------------|--------|
| None | — | No third-party Python imports; all operations via ffmpeg CLI |

### Stage 02 (`02_scenes.py`)
| Issue | Confidence | Detail |
|-------|------------|--------|
| `min_scene_len` type | **Probable** | `ContentDetector(min_scene_len=float)` receives Python `float` but expects `int`. Coerces via truncation — works but semantically wrong |
| `callback` signature | **Possible** | `progress_callback(frame_num, total_frames)` has wrong arity vs. expected `callback(frame: ndarray, frame_num: int)`. Currently harmless because `show_progress=False`; would crash if enabled |
| No timeout on ffmpeg | **Possible** | Clip extraction `subprocess.run` has no timeout — could hang |

### Stage 03 (`03_loops.py`)
| Issue | Confidence | Detail |
|-------|------------|--------|
| `phash(path_str)` | **Definite (fixed)** | Passed `str` path to `phash` — fixed in Phase 2.6 |
| `int(ImageHash, 16)` | **Definite (fixed)** | `ImageHash` not directly convertible — fixed via `str(h)` intermediary |
| FFmpeg hardcoded 300s timeout | **Definite (fixed)** | Replaced with `max(300, min(3600, int(duration * 0.5) + 120))` in Phase 2.6 |

### Latent bugs requiring attention before Phase 2.8 fixes

1. **Stage 02** — `ContentDetector(min_scene_len=float)` type coercion: should be `int(min_scene_len)`
2. **Stage 02** — callback signature mismatch: would crash if `show_progress=True`
3. **Stage 02** — no timeout on clip extraction ffmpeg subprocess
4. **Stage 04** — clean (no issues found)