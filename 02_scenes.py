#!/usr/bin/env python3
"""
02_scenes.py — PySceneDetect wrapper for video pipeline.
Detects scene boundaries, extracts video-only clips.
"""

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
SCENES_DIR = ROOT / "scenes"
LOG_DIR = ROOT / "logs"

def parse_args():
    p = argparse.ArgumentParser(description="Detect scenes and extract video clips")
    p.add_argument("video_id", help="Video identifier (8-char hash)")
    p.add_argument("--threshold", type=float, default=27.0,
                   help="ContentDetector threshold (default: 27.0)")
    p.add_argument("--min-scene-len", type=float, default=1.0,
                   help="Minimum scene length in seconds (default: 1.0)")
    p.add_argument("--force", action="store_true", help="Overwrite existing clips")
    p.add_argument("--debug", action="store_true", help="Enable DEBUG console logging")
    p.add_argument("--quiet", action="store_true", help="Suppress console output")
    return p.parse_args()

def setup_logging(video_id: str, debug: bool, quiet: bool):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{video_id}_02_scenes.log"

    logger = logging.getLogger(f"scenes_{video_id}")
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

    import scenedetect
    logger.info(f"scenedetect: {scenedetect.__version__}")

def detect_scenes(video_path: Path, threshold: float, min_scene_len: float,
                  logger) -> list:
    """
    Use PySceneDetect ContentDetector (SceneManager + open_video API) to find scene boundaries.
    Returns list of (start_sec, end_sec) tuples.
    """
    from scenedetect import open_video, SceneManager, ContentDetector

    logger.info(f"Opening video: {video_path}")
    video = open_video(str(video_path))
    fps = video.frame_rate
    logger.info(f"Video FPS: {fps}")
    logger.info("using SceneManager + open_video")

    sm = SceneManager()
    sm.add_detector(ContentDetector(threshold=threshold, min_scene_len=min_scene_len))

    try:
        logger.info(f"Running ContentDetector (threshold={threshold})...")
        # NOTE: callback=None is required to avoid a buffer-index bug in scenedetect 0.6.4
        # (_process_frame accesses self._frame_buffer out-of-range with any non-None callback).
        # Scenes are read from sm.get_scene_list() after detection completes.
        sm.detect_scenes(video, show_progress=False, callback=None)
        raw_scenes = sm.get_scene_list()
    except Exception as e:
        logger.error(f"Scene detection failed: {e}")
        raise

    logger.info(f"Raw scene list length: {len(raw_scenes)}")

    # Convert FrameTimecode → float seconds; filter by min_scene_len
    filtered = []
    for start, end in raw_scenes:
        start_sec = start.get_seconds()
        end_sec = end.get_seconds()
        duration = end_sec - start_sec
        if duration >= min_scene_len:
            filtered.append((start_sec, end_sec))
        else:
            logger.debug(f"  Filtered out short scene: {duration:.2f}s < {min_scene_len}s")

    logger.info(f"Scenes after min-length filter: {len(filtered)}")
    return filtered

def extract_clips(video_path: Path, scenes: list, video_id: str,
                  logger) -> list:
    """
    Extract each scene as a video-only clip using ffmpeg.
    Returns list of scene info dicts.
    """
    SCENES_DIR.mkdir(parents=True, exist_ok=True)
    scene_infos = []

    for i, (start, end) in enumerate(scenes, start=1):
        start_sec = float(start)
        end_sec = float(end)
        duration = end_sec - start_sec

        out_name = f"{video_id}_scene_{i:02d}.mp4"
        out_path = SCENES_DIR / out_name

        if out_path.exists() and not logger.level == logging.DEBUG:  # will be handled by --force upstream
            pass  # idempotency handled at top level

        logger.info(f"  Extracting scene {i}: {start_sec:.2f}s → {end_sec:.2f}s ({duration:.2f}s) → {out_name}")

        # NOTE: show_progress=False keeps callback=None, which is required to avoid a
        # buffer-index bug in scenedetect 0.6.4. Progress reporting is currently
        # disabled; re-enabling it (via callback or show_progress=True) would
        # re-trigger the bug. See logs/upstream_issue_draft.md.

        # Scaled timeout: 2x realtime floor + 120s buffer, capped at 3600s.
        timeout_s = max(300, min(3600, int(duration * 0.5) + 120))

        # ffmpeg: video-only, copy codec, no audio
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(start_sec),
            "-i", str(video_path),
            "-t", str(duration),
            "-vcodec", "copy",
            "-an",   # no audio
            "-map_metadata", "-1",
            str(out_path)
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        if result.returncode != 0:
            logger.error(f"  ffmpeg failed for scene {i}: {result.stderr}")
            # try re-encoding instead of copy
            cmd_retry = [
                "ffmpeg", "-y",
                "-ss", str(start_sec),
                "-i", str(video_path),
                "-t", str(duration),
                "-vcodec", "libx264",
                "-crf", "23",
                "-preset", "fast",
                "-an",
                "-map_metadata", "-1",
                str(out_path)
            ]
            logger.info(f"  Retrying with re-encoding (timeout={timeout_s}s)...")
            result = subprocess.run(cmd_retry, capture_output=True, text=True, timeout=timeout_s)
            if result.returncode != 0:
                logger.error(f"  Retry also failed: {result.stderr}")
                continue

        logger.info(f"  Wrote: {out_path} ({out_path.stat().st_size / 1024 / 1024:.2f} MB)")

        scene_infos.append({
            "n": i,
            "start": round(start_sec, 3),
            "end": round(end_sec, 3),
            "duration": round(duration, 3),
            "path": str(out_path),
        })

    return scene_infos

def main():
    args = parse_args()
    video_id = args.video_id

    logger = setup_logging(video_id, args.debug, args.quiet)
    logger.info(f"=== STAGE: 02_scenes ===")
    logger.info(f"video_id: {video_id}")
    logger.info(f"threshold: {args.threshold}")
    logger.info(f"min_scene_len: {args.min_scene_len}s")
    log_versions(logger)

    VIDEO_DIR = ROOT / "videos"
    video_path = VIDEO_DIR / f"{video_id}.mp4"

    if not video_path.exists():
        logger.error(f"Video not found: {video_path}")
        sys.exit(1)

    # Idempotency check: skip if first scene exists
    first_scene = SCENES_DIR / f"{video_id}_scene_01.mp4"
    if first_scene.exists() and not args.force:
        logger.info(f"Scenes already exist at {SCENES_DIR}, skipping (use --force to re-run)")
        logger.info("=== DONE: skipped (output exists) ===")
        print(f"[02_scenes] SKIP: scenes already exist for {video_id}")
        return

    # Detect scenes
    scenes = detect_scenes(video_path, args.threshold, args.min_scene_len, logger)

    if not scenes:
        logger.warning("No scenes detected!")
        # Write empty output so pipeline can continue
        out_json = LOG_DIR / f"{video_id}_scenes.json"
        with open(out_json, "w") as f:
            json.dump({"video_id": video_id, "scene_count": 0, "scenes": []}, f, indent=2)
        logger.info("=== DONE: no scenes detected ===")
        print(f"[02_scenes] DONE: no scenes for {video_id}")
        return

    # Extract clips
    scene_infos = extract_clips(video_path, scenes, video_id, logger)

    # Write scenes JSON
    out_json = LOG_DIR / f"{video_id}_scenes.json"
    output = {
        "video_id": video_id,
        "scene_count": len(scene_infos),
        "scenes": scene_infos,
    }
    with open(out_json, "w") as f:
        json.dump(output, f, indent=2)

    total_clip_duration = sum(s["duration"] for s in scene_infos)
    logger.info(f"=== DONE: {len(scene_infos)} scenes extracted, clip_duration_sum={total_clip_duration:.1f}s ===")
    print(f"[02_scenes] DONE: {len(scene_infos)} scenes for {video_id}")

if __name__ == "__main__":
    main()