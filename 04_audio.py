#!/usr/bin/env python3
"""
04_audio.py — extract a single 90s audio sample per video.
"""

import argparse
import json
import logging
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
AUDIO_DIR = ROOT / "audio"
LOG_DIR = ROOT / "logs"

def parse_args():
    p = argparse.ArgumentParser(description="Extract audio sample from video")
    p.add_argument("video_id", help="Video identifier (8-char hash)")
    p.add_argument("--start", type=float, default=60.0,
                   help="Sample start time in seconds (default: 60)")
    p.add_argument("--duration", type=float, default=90.0,
                   help="Sample duration in seconds (default: 90)")
    p.add_argument("--force", action="store_true", help="Overwrite existing sample")
    p.add_argument("--debug", action="store_true", help="Enable DEBUG console logging")
    p.add_argument("--quiet", action="store_true", help="Suppress console output")
    return p.parse_args()

def setup_logging(video_id: str, debug: bool, quiet: bool):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{video_id}_04_audio.log"

    logger = logging.getLogger(f"audio_{video_id}")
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

def probe_audio(path: Path, logger) -> dict:
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_streams", "-show_format", str(path)
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        data = json.loads(result.stdout)
    except Exception as e:
        logger.error(f"ffprobe failed: {e}")
        return {}

    audio_stream = next((s for s in data.get("streams", []) if s["codec_type"] == "audio"), None)
    fmt = data.get("format", {})

    info = {
        "codec": audio_stream.get("codec_name", "?") if audio_stream else "?",
        "bitrate": audio_stream.get("bit_rate", "?") if audio_stream else "?",
        "channels": audio_stream.get("channels", 0) if audio_stream else 0,
        "sample_rate": audio_stream.get("sample_rate", "?") if audio_stream else "?",
        "duration": float(fmt.get("duration", 0)),
        "size_bytes": int(fmt.get("size", 0)),
    }
    for k, v in info.items():
        logger.info(f"  {k}: {v}")
    return info

def write_stub(video_id: str, args, logger, reason: str, detail: str = ""):
    stub = {
        "video_id": video_id,
        "status": "skipped",
        "reason": reason,
        "detail": detail,
        "audio_window_start": args.start,
        "audio_window_duration": args.duration,
    }
    stub_path = LOG_DIR / f"{video_id}_04_audio.json"
    with open(stub_path, "w") as f:
        json.dump(stub, f, indent=2)
    logger.info(f"Stub written to {stub_path}")

def main():
    args = parse_args()
    video_id = args.video_id

    logger = setup_logging(video_id, args.debug, args.quiet)
    logger.info(f"=== STAGE: 04_audio ===")
    logger.info(f"video_id: {video_id}")
    logger.info(f"start: {args.start}s, duration: {args.duration}s")
    log_versions(logger)

    VIDEO_DIR = ROOT / "videos"
    video_path = VIDEO_DIR / f"{video_id}.mp4"

    if not video_path.exists():
        logger.error(f"Video not found: {video_path}")
        write_stub(video_id, args, logger, "video_not_found", f"Video file missing: {video_path}")
        return

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    out_path = AUDIO_DIR / f"{video_id}_sample.m4a"

    # Idempotency
    if out_path.exists() and not args.force:
        logger.info(f"Audio sample exists at {out_path}, skipping (use --force to re-extract)")
        logger.info("=== DONE: skipped (output exists) ===")
        print(f"[04_audio] SKIP: {out_path} already exists")
        return

    logger.info(f"Extracting {args.duration}s audio from t={args.start}s → {args.start + args.duration}s")

    cmd = [
        "ffmpeg", "-y",
        "-ss", str(args.start),
        "-i", str(video_path),
        "-t", str(args.duration),
        "-vn",
        "-acodec", "copy",
        "-map_metadata", "-1",
        str(out_path)
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        logger.error(f"ffmpeg audio extraction failed: {result.stderr}")
        # retry with re-encode
        logger.info("Retrying with AAC re-encode...")
        cmd_retry = [
            "ffmpeg", "-y",
            "-ss", str(args.start),
            "-i", str(video_path),
            "-t", str(args.duration),
            "-vn",
            "-acodec", "aac",
            "-bitrate", "192k",
            "-map_metadata", "-1",
            str(out_path)
        ]
        result = subprocess.run(cmd_retry, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            logger.error(f"Retry also failed: {result.stderr}")
            write_stub(video_id, args, logger, "audio_extraction_failed", result.stderr[-500:] if result.stderr else "unknown")
            return

    # Probe output
    info = probe_audio(out_path, logger)
    logger.info(f"=== DONE: audio sample extracted, {info.get('duration', 0):.1f}s, "
                f"{info.get('codec', '?')}, {info.get('channels', 0)}ch ===")
    print(f"[04_audio] DONE: {video_id}")

    # Write success stub (same schema as failure stubs, but status=ok + probed values)
    write_stub(video_id, args, logger, "ok",
               detail=f"sample extracted: {info.get('duration', 0):.1f}s, "
                      f"{info.get('codec', '?')}, {info.get('channels', 0)}ch, "
                      f"{info.get('sample_rate', '?')}Hz, {info.get('size_bytes', 0)} bytes")

if __name__ == "__main__":
    main()