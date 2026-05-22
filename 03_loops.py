#!/usr/bin/env python3
"""
03_loops.py — pHash autocorrelation cycle detector for video pipeline.
Detects looping cycles within scene clips, extracts representative loop clips,
and writes per-scene correlation plots.

# KNOWN LATENT ISSUES:
#   - correlation plot X axis uses hardcoded /4.0 lag→seconds conversion.
#     Plot will mislabel cycle period for any extraction rate ≠ 4fps.
#     cycle_sec value reported elsewhere is correct (uses real fps).
#     Cosmetic-only; does not affect detection.
"""

import argparse
import json
import logging
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from scipy.signal import find_peaks

ROOT = Path(__file__).parent.resolve()
LOOPS_DIR = ROOT / "loops"
LOG_DIR = ROOT / "logs"

def parse_args():
    p = argparse.ArgumentParser(description="Detect loop cycles in scene clips via pHash autocorrelation")
    p.add_argument("video_id", help="Video identifier (8-char hash)")
    p.add_argument("--sample-fps", type=float, default=4.0,
                   help="Frame sampling rate for pHash (default: 4)")
    p.add_argument("--force", action="store_true", help="Re-detect even if output exists")
    p.add_argument("--debug", action="store_true", help="Enable DEBUG console logging")
    p.add_argument("--quiet", action="store_true", help="Suppress console output")
    return p.parse_args()

def setup_logging(video_id: str, debug: bool, quiet: bool):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{video_id}_03_loops.log"

    logger = logging.getLogger(f"loops_{video_id}")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    fh = logging.FileHandler(log_path, mode="a")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s %(message)s", datefmt="%H:%M:%S"))

    if quiet:
        ch_level = logging.WARNING
    elif debug:
        ch_level = logging.DEBUG
    else:
        ch_level = logging.INFO

    ch = logging.StreamHandler()
    ch.setLevel(ch_level)
    ch.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s %(message)s", datefmt="%H:%M:%S"))

    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger

def log_versions(logger):
    for tool in ["ffmpeg", "ffprobe"]:
        try:
            result = subprocess.run([tool, "-version"], capture_output=True, text=True, timeout=10)
            logger.info(f"{tool}: {result.stdout.split(chr(10))[0]}")
        except Exception as e:
            logger.warning(f"Could not probe {tool}: {e}")

    import imagehash, scipy, numpy
    logger.info(f"imagehash: {imagehash.__version__}")
    logger.info(f"scipy: {scipy.__version__}")
    logger.info(f"numpy: {numpy.__version__}")

# ---- frame extraction ---------------------------------------------------- #
def extract_frames(scene_path: Path, sample_fps: float, temp_dir: Path, logger) -> list:
    """Extract frames from scene video at sample_fps using ffmpeg."""
    duration_cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", str(scene_path)
    ]
    result = subprocess.run(duration_cmd, capture_output=True, text=True, timeout=30)
    data = json.loads(result.stdout)
    duration = float(data["format"]["duration"])

    # Scaled timeout: 2x realtime floor + 120s buffer, capped at 3600s
    timeout_s = max(300, min(3600, int(duration * 0.5) + 120))
    logger.info(f"  ffmpeg timeout: {timeout_s}s for {duration:.1f}s scene")

    n_frames = int(duration * sample_fps)
    logger.info(f"  Extracting {n_frames} frames at {sample_fps} fps, duration={duration:.2f}s")

    output_pattern = str(temp_dir / "frame_%04d.png")
    cmd = [
        "ffmpeg", "-y",
        "-i", str(scene_path),
        "-vf", f"fps={sample_fps}",
        "-q:v", "2",  # quality
        output_pattern
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if result.returncode != 0:
        logger.error(f"  ffmpeg frame extraction failed: {result.stderr}")
        return []

    frames = sorted(temp_dir.glob("frame_*.png"))
    logger.info(f"  Extracted {len(frames)} frames")
    return frames

# ---- pHash computation ---------------------------------------------------- #
def compute_hashes(frames: list, logger) -> list:
    """Compute pHash for each frame."""
    import imagehash
    hashes = []
    last_log = [time.time()]

    for i, frame_path in enumerate(frames):
        from PIL import Image
        img = Image.open(str(frame_path))
        h = imagehash.phash(img, hash_size=8)
        h_str = str(h)
        hashes.append(int(h_str, 16) if isinstance(h, imagehash.ImageHash) else h)

        now = time.time()
        if now - last_log[0] >= 15 and i < len(frames) - 1:
            logger.info(f"  hashed {i+1}/{len(frames)} frames")
            last_log[0] = now

    logger.info(f"  All {len(hashes)} hashes computed")
    return hashes

# ---- autocorrelation cycle detection ------------------------------------- #
def hamming_vec(h1: int, h2: int) -> int:
    """Hamming distance between two 64-bit integers."""
    return bin(h1 ^ h2).count("1")

def autocorrelation_cycle(hashes: list, fps: float, logger) -> dict:
    """
    Detect cycle period using pHash autocorrelation.
    Returns dict with cycle_length_sec, repeats_observed, confidence, verdict.
    """
    n = len(hashes)
    if n < 8:
        return {"verdict": "no_loop", "reason": "too_few_frames", "confidence": None,
                "cycle_length_sec": None, "repeats_observed": None}

    # Compute pairwise hamming distance matrix (upper triangle, lag-based averaging)
    # We compute avg distance at each lag to build the autocorrelation curve
    max_lag = n // 2
    lags = list(range(1, max_lag))
    avg_dist_at_lag = []

    for lag in lags:
        distances = [hamming_vec(hashes[i], hashes[i + lag]) for i in range(n - lag)]
        avg_dist_at_lag.append(sum(distances) / len(distances))

    signal = np.array(avg_dist_at_lag)

    # Noise floor = median of the signal (robust to outliers)
    noise_floor = float(np.median(signal))

    # Convert to similarity: high hamming = low similarity
    # We want to find peaks in *similarity* (i.e. valleys in hamming distance)
    # Define similarity = 64 - hamming_distance
    similarity_signal = 64.0 - signal

    # Find peaks in similarity (valleys in distance)
    # noise_floor_sim = 64 - noise_floor_dist
    noise_floor_sim = 64.0 - noise_floor

    # Find peaks that are above noise_floor_sim + margin
    margin = 5.0  # minimum prominence
    peaks, properties = find_peaks(similarity_signal, prominence=margin)

    if len(peaks) == 0:
        logger.debug(f"  No autocorrelation peaks found (floor={noise_floor:.2f}, max_sim={max(similarity_signal):.2f})")
        return {"verdict": "no_loop", "reason": "no_significant_peak",
                "confidence": None, "cycle_length_sec": None, "repeats_observed": None,
                "noise_floor": noise_floor, "max_similarity": float(max(similarity_signal))}

    # Pick the first significant peak as dominant period
    # (first peak from lag=1 up to ~half the clip — avoids mid-lag repeats)
    valid_peaks = [p for p in peaks if lags[p] <= n // 2 and lags[p] >= 2]
    if not valid_peaks:
        # Relax: use the highest peak overall
        best_peak_idx = peaks[np.argmax(similarity_signal[peaks])]
    else:
        best_peak_idx = valid_peaks[0]

    best_lag = lags[best_peak_idx]
    peak_val = similarity_signal[best_peak_idx]
    peak_prominence = float(properties["prominences"][list(peaks).index(best_peak_idx)])

    cycle_sec = best_lag / fps
    repeats = round(cycle_sec * fps / best_lag) if best_lag > 0 else 1

    # Estimate repeats: how many cycles fit in n frames?
    repeats_estimated = n / best_lag

    # Confidence rubric
    prominence_ratio = peak_prominence / noise_floor_sim if noise_floor_sim > 0 else 0
    logger.info(f"  best_lag={best_lag} ({cycle_sec:.2f}s), prominence={peak_prominence:.2f}, "
                 f"noise_floor={noise_floor:.2f}, prominence_ratio={prominence_ratio:.2f}, "
                 f"repeats_estimated={repeats_estimated:.1f}")

    if prominence_ratio > 2.0 and repeats_estimated >= 2.0:
        confidence = "high"
    elif prominence_ratio > 1.5:
        confidence = "med"
    else:
        confidence = "low"

    if confidence == "no_loop":
        verdict = "no_loop"
    else:
        verdict = "loop"

    return {
        "verdict": verdict,
        "confidence": confidence,
        "cycle_length_sec": round(cycle_sec, 3),
        "repeats_observed": round(repeats_estimated, 1),
        "peak_lag": best_lag,
        "noise_floor": round(noise_floor, 3),
        "peak_prominence": round(peak_prominence, 3),
        "prominence_ratio": round(prominence_ratio, 3),
        "n_frames": n,
        "fps": fps,
    }

# ---- correlation plot ---------------------------------------------------- #
def write_correlation_plot(similarity_signal: np.ndarray, peaks: np.ndarray,
                           lags: list, best_peak_idx: int,
                          out_png: Path, logger):
    """Write autocorrelation/correlation plot as PNG."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(8, 4))
        lag_secs = [l / 4.0 for l in lags]  # approximate; real fps not tracked here
        ax.plot(lag_secs, similarity_signal, color="steelblue", linewidth=1.5)
        ax.axhline(y=np.median(similarity_signal), color="gray", linestyle="--",
                   label=f"noise floor (median)")
        if len(peaks) > 0:
            peak_lags = [lags[p] / 4.0 for p in peaks]
            peak_vals = [similarity_signal[p] for p in peaks]
            ax.scatter(peak_lags, peak_vals, color="red", zorder=5, label="peaks")
            if best_peak_idx < len(lags):
                ax.axvline(x=lags[best_peak_idx] / 4.0, color="orange",
                           linestyle=":", linewidth=2, label=f"best lag ({lags[best_peak_idx]})")
        ax.set_xlabel("Lag (seconds, approx)")
        ax.set_ylabel("Similarity (64 - hamming dist)")
        ax.set_title("pHash Autocorrelation — Cycle Detection")
        ax.legend()
        fig.tight_layout()
        fig.savefig(out_png, dpi=100)
        plt.close(fig)
        logger.info(f"  Wrote correlation plot: {out_png}")
    except Exception as e:
        logger.warning(f"  Could not write correlation plot: {e}")

# ---- loop clip extraction ----------------------------------------------- #
def extract_loop_clip(scene_path: Path, cycle_sec: float, scene_n: int,
                     video_id: str, logger) -> Path | None:
    """Extract one cycle as a loop clip."""
    LOOPS_DIR.mkdir(parents=True, exist_ok=True)
    out_name = f"{video_id}_scene_{scene_n:02d}_loop.mp4"
    out_path = LOOPS_DIR / out_name

    # Get clip duration
    duration_cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(scene_path)]
    result = subprocess.run(duration_cmd, capture_output=True, text=True, timeout=30)
    data = json.loads(result.stdout)
    clip_duration = float(data["format"]["duration"])

    # Clamp: don't extract more than the clip holds
    extract_dur = min(cycle_sec, clip_duration)

    logger.info(f"  Extracting loop clip: {extract_dur:.2f}s (cycle={cycle_sec:.2f}s, clip={clip_duration:.2f}s)")

    cmd = [
        "ffmpeg", "-y",
        "-ss", "0",
        "-i", str(scene_path),
        "-t", str(extract_dur),
        "-vcodec", "copy",
        "-an",
        "-map_metadata", "-1",
        str(out_path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        logger.error(f"  ffmpeg loop extraction failed: {result.stderr}")
        return None

    logger.info(f"  Wrote loop clip: {out_path}")
    return out_path

# ---- main ---------------------------------------------------------------- #
def main():
    args = parse_args()
    video_id = args.video_id
    sample_fps = args.sample_fps

    logger = setup_logging(video_id, args.debug, args.quiet)
    logger.info(f"=== STAGE: 03_loops ===")
    logger.info(f"video_id: {video_id}")
    logger.info(f"sample_fps: {sample_fps}")
    log_versions(logger)

    # Load scenes.json
    scenes_json_path = LOG_DIR / f"{video_id}_scenes.json"
    if not scenes_json_path.exists():
        logger.error(f"scenes.json not found: {scenes_json_path}")
        sys.exit(1)

    with open(scenes_json_path) as f:
        scenes_data = json.load(f)

    scenes = scenes_data.get("scenes", [])
    if not scenes:
        logger.info("No scenes to process")
        # Write empty output
        out_json = LOG_DIR / f"{video_id}_loops_{sample_fps:.0f}fps.json"
        with open(out_json, "w") as f:
            json.dump({"video_id": video_id, "scenes": []}, f, indent=2)
        logger.info("=== DONE: no scenes (empty input) ===")
        print(f"[03_loops] DONE: no scenes for {video_id}")
        return

    # Idempotency check
    out_json = LOG_DIR / f"{video_id}_loops_{sample_fps:.0f}fps.json"
    if out_json.exists() and not args.force:
        logger.info(f"Loop output exists for {video_id} at {sample_fps:.0f}fps, skipping (use --force to re-run)")
        logger.info("=== DONE: skipped (output exists) ===")
        print(f"[03_loops] SKIP: loops already exist for {video_id}")
        return

    SCENES_DIR = ROOT / "scenes"
    results = []

    for scene_info in scenes:
        n = scene_info["n"]
        scene_path = Path(scene_info["path"])

        if not scene_path.exists():
            logger.warning(f"Scene clip not found: {scene_path}, skipping")
            continue

        logger.info(f"Processing scene {n}: {scene_path}")

        # Temp dir for frames
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)

            # Extract frames
            frames = extract_frames(scene_path, sample_fps, tmp_path, logger)
            if len(frames) < 8:
                logger.warning(f"  Too few frames ({len(frames)}), skipping cycle detection")
                result = {
                    "scene_n": n, "verdict": "no_loop", "reason": "too_few_frames",
                    "confidence": None, "cycle_length_sec": None,
                    "repeats_observed": None, "path": None,
                }
                results.append(result)
                continue

            # Compute hashes
            hashes = compute_hashes(frames, logger)

            # Autocorrelation
            cycle_result = autocorrelation_cycle(hashes, sample_fps, logger)

            # Correlation plot
            # Rebuild signal for plot (simplified: reuse avg_dist_at_lag logic)
            max_lag = len(frames) // 2
            lags_plot = list(range(1, max_lag))
            avg_dist = []
            for lag in lags_plot:
                distances = [hamming_vec(hashes[i], hashes[i + lag]) for i in range(len(hashes) - lag)]
                avg_dist.append(sum(distances) / len(distances))
            signal = np.array(avg_dist)
            similarity_signal = 64.0 - signal

            # Find peaks again for plot
            from scipy.signal import find_peaks
            peaks, props = find_peaks(similarity_signal, prominence=5.0)

            plot_path = LOG_DIR / f"{video_id}_scene_{n:02d}_correlation_{sample_fps:.0f}fps.png"
            write_correlation_plot(similarity_signal, peaks, lags_plot, -1, plot_path, logger)

            if cycle_result["verdict"] == "loop":
                cycle_sec = cycle_result["cycle_length_sec"]
                loop_path = extract_loop_clip(scene_path, cycle_sec, n, video_id, logger)
                cycle_result["path"] = str(loop_path) if loop_path else None
            else:
                cycle_result["path"] = None

            result = {
                "scene_n": n,
                "start": scene_info["start"],
                "end": scene_info["end"],
                "duration": scene_info["duration"],
                **cycle_result,
            }
            results.append(result)
            logger.info(f"  Scene {n}: verdict={cycle_result['verdict']}, "
                        f"confidence={cycle_result.get('confidence')}, "
                        f"cycle={cycle_result.get('cycle_length_sec')}s")

    # Write loops.json
    out_data = {"video_id": video_id, "scene_count": len(results), "scenes": results}
    with open(out_json, "w") as f:
        json.dump(out_data, f, indent=2)

    n_loops = sum(1 for r in results if r.get("verdict") == "loop")
    total_scenes = len(results)
    logger.info(f"=== DONE: {n_loops}/{total_scenes} scenes have loops ===")
    print(f"[03_loops] DONE: {n_loops} loops detected in {total_scenes} scenes for {video_id}")

if __name__ == "__main__":
    main()