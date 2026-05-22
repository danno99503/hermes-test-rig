#!/usr/bin/env python3
"""
01_download.py — yt-dlp wrapper for video pipeline.
Downloads 1080p h264+aac MP4, subtitles (VTT), and full metadata.
"""

import argparse
import hashlib
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

# ---- paths --------------------------------------------------------------- #
ROOT = Path(__file__).parent.resolve()
VIDEO_DIR = ROOT / "videos"
SUBTITLE_DIR = ROOT / "subtitles"
METADATA_DIR = ROOT / "metadata"
LOG_DIR = ROOT / "logs"

# ---- args ---------------------------------------------------------------- #
def parse_args():
    p = argparse.ArgumentParser(description="Download YouTube video + subs + metadata")
    p.add_argument("url", help="YouTube video URL")
    p.add_argument("--force", action="store_true", help="Overwrite existing download")
    p.add_argument("--debug", action="store_true", help="Enable DEBUG console logging")
    p.add_argument("--quiet", action="store_true", help="Suppress console output")
    return p.parse_args()

# ---- logging ------------------------------------------------------------- #
def setup_logging(video_id: str, debug: bool, quiet: bool):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{video_id}_01_download.log"

    logger = logging.getLogger(f"download_{video_id}")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    # file handler — always DEBUG
    fh = logging.FileHandler(log_path, mode="a")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s %(message)s", datefmt="%H:%M:%S"))

    # console handler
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

# ---- version logging ----------------------------------------------------- #
def log_versions(logger):
    # ffmpeg / ffprobe
    for tool in ["ffmpeg", "ffprobe"]:
        try:
            result = subprocess.run([tool, "-version"], capture_output=True, text=True, timeout=10)
            first_line = result.stdout.split("\n")[0]
            logger.info(f"{tool}: {first_line}")
        except Exception as e:
            logger.warning(f"Could not probe {tool}: {e}")

    # Python packages
    import pkg_resources
    pkgs = ["yt-dlp", "Pillow", "imagehash"]
    for pkg in pkgs:
        try:
            ver = pkg_resources.get_distribution(pkg).version
            logger.info(f"{pkg}: {ver}")
        except Exception:
            pass

# ---- video_id ------------------------------------------------------------ #
def canonical_url(url: str) -> str:
    """Normalise YouTube URL to canonical form for stable hashing."""
    import urllib.parse
    parsed = urllib.parse.urlparse(url)
    # drop t= param, keep only v=
    qs = urllib.parse.parse_qs(parsed.query)
    key = None
    for k in ("v", "video_id"):
        if k in qs:
            key = k
            break
    if key:
        return f"https://www.youtube.com/watch?v={qs[key][0]}"
    return url

def make_video_id(url: str) -> str:
    canon = canonical_url(url)
    return hashlib.md5(canon.encode()).hexdigest()[:8]

# ---- ffprobe ------------------------------------------------------------- #
def probe_video(path: Path, logger) -> dict:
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

    video_stream = next((s for s in data.get("streams", []) if s["codec_type"] == "video"), None)
    audio_stream = next((s for s in data.get("streams", []) if s["codec_type"] == "audio"), None)
    fmt = data.get("format", {})

    info = {
        "path": str(path),
        "format": fmt.get("format_name", "?"),
        "duration": float(fmt.get("duration", 0)),
        "size_bytes": int(fmt.get("size", 0)),
    }
    if video_stream:
        info.update({
            "video_codec": video_stream.get("codec_name", "?"),
            "width": video_stream.get("width", 0),
            "height": video_stream.get("height", 0),
            "fps": video_stream.get("r_frame_rate", "0/1"),
        })
    if audio_stream:
        info.update({
            "audio_codec": audio_stream.get("codec_name", "?"),
            "audio_bitrate": audio_stream.get("bit_rate", "?"),
            "channels": audio_stream.get("channels", 0),
        })

    for k, v in info.items():
        logger.info(f"  {k}: {v}")
    return info

# ---- main ---------------------------------------------------------------- #
def main():
    args = parse_args()
    url = args.url

    video_id = make_video_id(url)

    logger = setup_logging(video_id, args.debug, args.quiet)
    logger.info(f"=== STAGE: 01_download ===")
    logger.info(f"Input URL: {url}")
    logger.info(f"Canonical URL: {canonical_url(url)}")
    logger.info(f"Video ID: {video_id}")
    log_versions(logger)

    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    SUBTITLE_DIR.mkdir(parents=True, exist_ok=True)
    METADATA_DIR.mkdir(parents=True, exist_ok=True)

    out_video = VIDEO_DIR / f"{video_id}.mp4"
    out_meta = METADATA_DIR / f"{video_id}.json"

    # idempotency check
    if out_video.exists() and not args.force:
        logger.info(f"Download exists at {out_video}, skipping (use --force to re-download)")
        logger.info("=== DONE: skipped (output exists) ===")
        print(f"[01_download] SKIP: {out_video} already exists")
        return

    # yt-dlp command — 1080p h264+aac, subs, metadata
    ydl_opts = {
        "format": "bestvideo[height<=1080][vcodec^=avc]+bestaudio[acodec^=mp4a]/best[height<=1080][vcodec^=avc]/best",
        "merge_output_format": "mp4",
        "write_subs": True,
        "write_auto_subs": True,
        "subtitleslangs": ["en"],
        "subtitlesformat": "vtt",
        "writeinfojson": True,
        "outtmpl": str(VIDEO_DIR / f"{video_id}.%(ext)s"),
        "progress_hooks": [_progress_hook_factory(logger)],
        "quiet": args.quiet,
        "no_warnings": args.quiet,
    }

    logger.info(f"yt-dlp options: {ydl_opts}")

    last_progress_time = [time.time()]

    try:
        import yt_dlp
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            logger.info("Starting yt-dlp download...")
            error = ydl.download([url])
            if error:
                logger.error(f"yt-dlp returned error code: {error}")
                sys.exit(1)
    except Exception as e:
        logger.error(f"yt-dlp failed: {e}")
        sys.exit(1)

    # ffprobe the downloaded file
    if out_video.exists():
        probe_video(out_video, logger)
    else:
        # yt-dlp may have used a different extension — find it
        candidates = list(VIDEO_DIR.glob(f"{video_id}.*"))
        found = next((f for f in candidates if f.suffix in (".mp4", ".mkv", ".webm", ".avi")), None)
        if found:
            out_video = found
            probe_video(out_video, logger)
        else:
            logger.error(f"Could not find downloaded video for {video_id} in {VIDEO_DIR}")
            sys.exit(1)

    # move info.json to metadata/
    info_json_path = VIDEO_DIR / f"{video_id}.info.json"
    if info_json_path.exists():
        import shutil
        shutil.move(str(info_json_path), str(out_meta))
        logger.info(f"Moved info.json → {out_meta}")

    # move subs to subtitle dir
    for sub_file in VIDEO_DIR.glob(f"{video_id}.*.vtt"):
        dest = SUBTITLE_DIR / sub_file.name
        import shutil
        shutil.move(str(sub_file), str(dest))
        logger.info(f"Moved subtitle → {dest}")

    total_size = sum(f.stat().st_size for f in Path(VIDEO_DIR).glob(f"{video_id}.*") if f.is_file())
    logger.info(f"=== DONE: download complete, ~{total_size / 1024 / 1024:.1f} MB total ===")
    print(f"[01_download] DONE: video_id={video_id}")

def _progress_hook_factory(logger):
    last_time = [time.time()]
    last_eta = [None]

    def hook(d):
        now = time.time()
        if now - last_time[0] >= 15:
            elapsed = d.get("elapsed", 0)
            total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
            speed = d.get("speed", 0)
            eta = d.get("eta", None)
            pct = (d.get("downloaded_bytes", 0) / total * 100) if total else 0
            speed_str = f"{speed / 1024:.0f} KB/s" if speed else "?"
            eta_str = f"{eta}s" if eta else "?"
            logger.info(f"  download progress: {pct:.1f}% | {speed_str} | ETA: {eta_str}")
            last_time[0] = now

    return hook

if __name__ == "__main__":
    main()