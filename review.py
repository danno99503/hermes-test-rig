#!/usr/bin/env python3
"""
review.py — generate self-contained HTML review index for a video.
Output: logs/{video_id}_index.html
"""

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
LOG_DIR = ROOT / "logs"

def parse_args():
    p = argparse.ArgumentParser(description="Generate HTML review index for a video")
    p.add_argument("video_id", help="Video identifier (8-char hash)")
    p.add_argument("--debug", action="store_true", help="Enable DEBUG console logging")
    p.add_argument("--quiet", action="store_true", help="Suppress console output")
    return p.parse_args()

def setup_logging(debug: bool, quiet: bool):
    logger = logging.getLogger("review")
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

# ---- load data ----------------------------------------------------------- #
def load_metadata(video_id: str, logger) -> dict:
    meta_path = ROOT / "metadata" / f"{video_id}.json"
    if meta_path.exists():
        try:
            with open(meta_path) as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Could not load metadata: {e}")
    return {}

def load_scenes(video_id: str, logger) -> list:
    scenes_path = LOG_DIR / f"{video_id}_scenes.json"
    if scenes_path.exists():
        try:
            with open(scenes_path) as f:
                return json.load(f).get("scenes", [])
        except Exception as e:
            logger.warning(f"Could not load scenes: {e}")
    return []

def load_loops(video_id: str, logger) -> list:
    loops_path = LOG_DIR / f"{video_id}_loops.json"
    if loops_path.exists():
        try:
            with open(loops_path) as f:
                return json.load(f).get("scenes", [])
        except Exception as e:
            logger.warning(f"Could not load loops: {e}")
    return []

def load_audio(video_id: str, logger) -> Path | None:
    audio_path = ROOT / "audio" / f"{video_id}_sample.m4a"
    if audio_path.exists():
        return audio_path
    return None

def load_subtitles(video_id: str, logger) -> list:
    """List available subtitle files."""
    sub_dir = ROOT / "subtitles"
    if not sub_dir.exists():
        return []
    return list(sub_dir.glob(f"{video_id}.*.vtt"))

def fmt_vtt(path: Path, max_lines: int = 50) -> str:
    """Extract first max_lines non-empty lines from a VTT file."""
    try:
        with open(path) as f:
            lines = [l.strip() for l in f if l.strip() and not l.startswith("WEBVTT")]
        return "\n".join(lines[:max_lines])
    except Exception:
        return "[could not read subtitle file]"

def fmt_timestamp(seconds: float) -> str:
    """Format seconds as MM:SS."""
    m = int(seconds // 60)
    s = seconds % 60
    return f"{m:02d}:{s:05.2f}"

# ---- HTML builder -------------------------------------------------------- #
def build_html(video_id: str, meta: dict, scenes: list, loops: list,
               audio_path: Path | None, subtitles: list,
               logger) -> str:
    """Build the self-contained HTML review page."""

    # ---- header data ---- #
    source_url = meta.get("webpage_url", meta.get("url", "unknown"))
    duration = float(meta.get("duration", 0) or 0)
    width = meta.get("width", "?")
    height = meta.get("height", "?")
    title = meta.get("title", video_id)
    run_timestamp = __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # chapters
    chapters = []
    if "chapters" in meta:
        chapters = meta["chapters"]
    elif "entries" in meta:
        # some yt-dlp formats store chapters differently
        for e in meta.get("entries", []):
            if "chapters" in e:
                chapters = e["chapters"]
                break

    # tags
    tags = meta.get("tags", [])[:20]

    # description (truncated)
    description = meta.get("description", "")
    if len(description) > 500:
        description = description[:500] + "…"

    # ---- HTML ---- #
    # CSS inline
    css = """
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
           background: #111; color: #eee; padding: 20px; max-width: 1200px; margin: auto; }
    h1 { color: #fff; margin-bottom: 4px; }
    h2 { color: #aaa; margin: 24px 0 12px; border-bottom: 1px solid #333; padding-bottom: 6px; }
    .meta-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 20px;
                 font-size: 14px; background: #1a1a1a; padding: 12px; border-radius: 6px; }
    .meta-grid dt { color: #888; }
    .meta-grid dd { color: #ccc; }
    .clip-group { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 16px; }
    .clip-card { background: #1a1a1a; border-radius: 8px; overflow: hidden; width: 280px; }
    .clip-card video { width: 100%; display: block; background: #000; }
    .clip-info { padding: 10px 12px; font-size: 13px; color: #aaa; }
    .clip-info b { color: #fff; }
    .loop-card { border: 2px solid #444; }
    .loop-card .loop-badge { background: #444; color: #fff; font-size: 12px;
                             padding: 3px 8px; border-radius: 4px; display: inline-block;
                             margin-bottom: 6px; }
    .loop-card .correlation-img { width: 100%; border-top: 1px solid #333; }
    .audio-section { background: #1a1a1a; border-radius: 8px; padding: 16px; }
    .audio-section audio { width: 100%; margin-top: 10px; }
    .subtitle-block { background: #1a1a1a; border-radius: 8px; padding: 16px; }
    .subtitle-block pre { font-family: monospace; font-size: 13px; color: #aaa;
                          white-space: pre-wrap; max-height: 300px; overflow-y: auto;
                          background: #111; padding: 12px; border-radius: 4px; }
    .chapters-table { width: 100%; border-collapse: collapse; font-size: 14px; }
    .chapters-table th { text-align: left; color: #888; padding: 6px 10px;
                         border-bottom: 1px solid #333; }
    .chapters-table td { padding: 6px 10px; border-bottom: 1px solid #222; }
    .tag { display: inline-block; background: #222; color: #aaa; border-radius: 4px;
           padding: 2px 8px; font-size: 12px; margin: 2px; }
    .empty { color: #666; font-style: italic; padding: 20px; text-align: center; }
    video { border-radius: 6px; }
    """

    # Count loops and no-loops
    n_loops = sum(1 for s in loops if s.get("verdict") == "loop")
    n_no_loop = sum(1 for s in loops if s.get("verdict") == "no_loop")

    # Build scene cards HTML
    scene_cards = ""
    for s in scenes:
        n = s["n"]
        start = s["start"]
        end = s["end"]
        dur = s["duration"]
        path = Path(s["path"])
        if path.exists():
            rel = path.relative_to(ROOT)
            scene_cards += f"""
  <div class="clip-card">
    <video controls preload="metadata">
      <source src="{rel.as_posix()}" type="video/mp4">
    </video>
    <div class="clip-info">
      <b>Scene {n:02d}</b> | {fmt_timestamp(start)} → {fmt_timestamp(end)}
      ({dur:.1f}s)
    </div>
  </div>"""
        else:
            scene_cards += f"""
  <div class="clip-card">
    <div class="clip-info"><b>Scene {n:02d}</b> — file not found: {path}</div>
  </div>"""

    if not scene_cards:
        scene_cards = '<div class="empty">No scene clips found</div>'

    # Build loop cards HTML
    loop_cards = ""
    for s in loops:
        if s.get("verdict") != "loop":
            continue
        n = s["scene_n"]
        cycle = s.get("cycle_length_sec", "?")
        repeats = s.get("repeats_observed", "?")
        confidence = s.get("confidence", "?")
        loop_path = Path(s.get("path", ""))
        plot_path = LOG_DIR / f"{video_id}_scene_{n:02d}_correlation.png"

        loop_html = f"""
  <div class="clip-card loop-card">
    <video controls preload="metadata">
      <source src="../../../loops/{loop_path.name}" type="video/mp4">
    </video>
    <div class="clip-info">
      <span class="loop-badge">loop</span>
      <b>Scene {n:02d}</b> | cycle={cycle}s | repeats≈{repeats} | conf={confidence}
    </div>"""
        if plot_path.exists():
            rel_plot = plot_path.relative_to(ROOT)
            loop_html += f'<img class="correlation-img" src="{rel_plot.as_posix()}" alt="correlation plot">'
        loop_html += "</div>"
        loop_cards += loop_html

    if not loop_cards:
        loop_cards = '<div class="empty">No loops detected — see scene clips above</div>'

    # Audio section
    if audio_path and audio_path.exists():
        rel_audio = audio_path.relative_to(ROOT)
        audio_section = f"""
  <div class="audio-section">
    <b>Audio Sample</b> (90s from t=60s)
    <audio controls preload="none">
      <source src="{rel_audio.as_posix()}" type="audio/mp4">
    </audio>
  </div>"""
    else:
        audio_section = '<div class="empty">No audio sample found</div>'

    # Subtitle section
    sub_section = ""
    for sub_file in subtitles:
        lang = sub_file.stem.split(".")[-1]  # after last dot
        content = fmt_vtt(sub_file, max_lines=50)
        sub_section += f"""
  <div class="subtitle-block">
    <b>Subtitles — {lang}</b>
    <pre>{content}</pre>
  </div>"""

    if not sub_section:
        sub_section = '<div class="empty">No subtitles found</div>'

    # Chapters
    chapters_html = ""
    if chapters:
        rows = ""
        for ch in chapters:
            title_ch = ch.get("title", "?")
            start_ch = ch.get("start_time", 0)
            rows += f"<tr><td>{fmt_timestamp(start_ch)}</td><td>{title_ch}</td></tr>"
        chapters_html = f"""
  <table class="chapters-table">
    <thead><tr><th>Start</th><th>Chapter</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>"""
    else:
        chapters_html = '<div class="empty">No chapters in metadata</div>'

    # Tags
    tags_html = ""
    if tags:
        tags_html = " ".join(f'<span class="tag">{t}</span>' for t in tags)
    else:
        tags_html = '<span class="empty">No tags</span>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Review: {title}</title>
<style>{css}</style>
</head>
<body>

<h1>{title}</h1>
<p style="color:#888;font-size:13px">video_id: {video_id} | generated {run_timestamp}</p>

<div class="meta-grid">
  <dl>
    <dt>Source URL</dt><dd><a href="{source_url}" style="color:#9ab">{source_url}</a></dd>
    <dt>Duration</dt><dd>{fmt_timestamp(duration)} ({duration:.0f}s)</dd>
    <dt>Resolution</dt><dd>{width}×{height}</dd>
    <dt>Run Timestamp</dt><dd>{run_timestamp}</dd>
  </dl>
  <dl>
    <dt>Scenes</dt><dd>{len(scenes)}</dd>
    <dt>Loops Detected</dt><dd>{n_loops}</dd>
    <dt>No-Loop Scenes</dt><dd>{n_no_loop}</dd>
    <dt>Tags</dt><dd>{tags_html}</dd>
  </dl>
</div>

<h2>Scene Clips ({len(scenes)})</h2>
<div class="clip-group">{scene_cards}
</div>

<h2>Loop Clips ({n_loops} detected)</h2>
<div class="clip-group">{loop_cards}
</div>

<h2>Audio Sample</h2>
{audio_section}

<h2>Subtitles</h2>
{sub_section}

<h2>Metadata — Chapters</h2>
{chapters_html}

<h2>Metadata — Description</h2>
<pre style="font-size:13px;color:#aaa;background:#1a1a1a;padding:12px;border-radius:6px;
         white-space:pre-wrap;max-height:200px;overflow-y:auto">{description or "No description available."}</pre>

</body>
</html>"""

    return html

def main():
    args = parse_args()
    video_id = args.video_id

    logger = setup_logging(args.debug, args.quiet)
    logger.info(f"=== STAGE: review ===")
    logger.info(f"video_id: {video_id}")

    meta = load_metadata(video_id, logger)
    scenes = load_scenes(video_id, logger)
    loops = load_loops(video_id, logger)
    audio_path = load_audio(video_id, logger)
    subtitles = load_subtitles(video_id, logger)

    logger.info(f"Loaded: {len(scenes)} scenes, {sum(1 for l in loops if l.get('verdict')=='loop')} loops, "
                f"{len(subtitles)} subtitle tracks")

    html = build_html(video_id, meta, scenes, loops, audio_path, subtitles, logger)

    out_path = LOG_DIR / f"{video_id}_index.html"
    with open(out_path, "w") as f:
        f.write(html)

    logger.info(f"Wrote: {out_path}")
    logger.info(f"=== DONE: review index generated ===")
    print(f"[review] DONE: {out_path}")

if __name__ == "__main__":
    main()