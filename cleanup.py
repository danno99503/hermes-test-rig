#!/usr/bin/env python3
"""
cleanup.py — keeps most recent N video artifact sets by mtime, evicts the rest.
"""

import argparse
import logging
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).parent.resolve()

# All artifact subdirs (in order of eviction priority)
ARTIFACT_DIRS = ["videos", "scenes", "loops", "audio", "subtitles", "metadata", "logs"]

def parse_args():
    p = argparse.ArgumentParser(description="Evict old video artifact sets")
    p.add_argument("--keep", type=int, default=20,
                   help="Number of recent video_ids to keep (default: 20)")
    p.add_argument("--debug", action="store_true", help="Enable DEBUG console logging")
    p.add_argument("--quiet", action="store_true", help="Suppress console output")
    return p.parse_args()

def setup_logging(debug: bool, quiet: bool):
    logger = logging.getLogger("cleanup")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    if quiet:
        ch_level = logging.WARNING
    elif debug:
        ch_level = logging.DEBUG
    else:
        ch_level = logging.INFO

    ch = logging.StreamHandler()
    ch.setLevel(ch_level)
    ch.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s %(message)s", datefmt="%H:%M:%S"))
    logger.addHandler(ch)
    return logger

def get_video_ids_by_mtime(logger) -> list:
    """List video_ids sorted by mtime of videos/{id}.mp4 (newest first)."""
    video_dir = ROOT / "videos"
    if not video_dir.exists():
        logger.info("No videos/ directory found, nothing to clean")
        return []

    ids_with_mtime = []
    for mp4 in video_dir.glob("*.mp4"):
        video_id = mp4.stem  # stem = without suffix
        mtime = mp4.stat().st_mtime
        ids_with_mtime.append((mtime, video_id))

    # Sort newest first
    ids_with_mtime.sort(key=lambda x: x[0], reverse=True)
    logger.info(f"Found {len(ids_with_mtime)} videos by mtime")
    return [(mtime, vid) for mtime, vid in ids_with_mtime]

def evict_video(video_id: str, logger):
    """Delete all artifacts for a given video_id across all subdirs."""
    logger.info(f"  Evicting {video_id}")
    evicted = []
    errors = []
    for subdir in ARTIFACT_DIRS:
        dir_path = ROOT / subdir
        if not dir_path.exists():
            continue

        # Files matching this video_id
        # videos: {video_id}.mp4
        # scenes: {video_id}_scene_*.mp4
        # loops:  {video_id}_scene_*_loop.mp4
        # audio:  {video_id}_sample.m4a
        # subtitles: {video_id}.*.vtt
        # metadata: {video_id}.json
        # logs: {video_id}_*.log, {video_id}_*.json, {video_id}_*.html, {video_id}_scene_*_correlation.png

        if subdir == "videos":
            patterns = [f"{video_id}.mp4"]
        elif subdir == "scenes":
            patterns = [f"{video_id}_scene_*.mp4"]
        elif subdir == "loops":
            patterns = [f"{video_id}_scene_*_loop.mp4"]
        elif subdir == "audio":
            patterns = [f"{video_id}_sample.m4a"]
        elif subdir == "subtitles":
            patterns = [f"{video_id}.*.vtt"]
        elif subdir == "metadata":
            patterns = [f"{video_id}.json"]
        elif subdir == "logs":
            patterns = [f"{video_id}_*.log", f"{video_id}_*.json",
                        f"{video_id}_*.html", f"{video_id}_scene_*_correlation.png"]

        for pat in patterns:
            for f in dir_path.glob(pat):
                try:
                    f.unlink()
                    evicted.append(str(f))
                except Exception as e:
                    errors.append(f"{f}: {e}")

    if errors:
        logger.warning(f"  Some files could not be deleted: {errors}")
    logger.info(f"  Evicted {len(evicted)} files for {video_id}")
    return len(evicted), evicted

def main():
    args = parse_args()
    keep_n = args.keep

    logger = setup_logging(args.debug, args.quiet)
    logger.info(f"=== STAGE: cleanup ===")
    logger.info(f"Keep: {keep_n} most recent video_ids")

    ids_with_mtime = get_video_ids_by_mtime(logger)
    if not ids_with_mtime:
        logger.info("No videos to clean up")
        logger.info("=== DONE: nothing to evict ===")
        return

    to_keep = set(vid for _, vid in ids_with_mtime[:keep_n])
    to_evict = [(mtime, vid) for mtime, vid in ids_with_mtime[keep_n:]]

    logger.info(f"Keeping: {sorted(to_keep)}")
    logger.info(f"Evicting: {len(to_evict)} video_ids")

    total_evicted_files = 0
    for mtime, video_id in to_evict:
        n, _ = evict_video(video_id, logger)
        total_evicted_files += n

    logger.info(f"=== DONE: evicted {total_evicted_files} files from {len(to_evict)} video_ids ===")
    print(f"[cleanup] DONE: kept {keep_n}, evicted {len(to_evict)} videos ({total_evicted_files} files)")

if __name__ == "__main__":
    main()