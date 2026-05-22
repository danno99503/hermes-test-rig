#!/usr/bin/env python3
"""Backfill V1 and V3 with correct-schema 04_audio JSON stubs.

V1 (6fa1129f): has audio + log, no JSON. Probe m4a, write status=ok.
V3 (67ec9978): has audio + log, no JSON. Probe m4a, write status=ok.

Uses the actual 04_audio module's probe_audio() and write_stub() so the
schema is derived from the script itself, not hardcoded.
"""
import logging
from pathlib import Path

ROOT = Path(__file__).parent
import sys
sys.path.insert(0, str(ROOT))

import importlib
mod = importlib.import_module("04_audio")
write_stub = mod.write_stub
probe_audio = mod.probe_audio
LOG_DIR    = mod.LOG_DIR

class FakeArgs:
    start = 60.0
    duration = 90.0

def backfill_one(video_id: str) -> bool:
    log_path = LOG_DIR / f"{video_id}_04_audio.log"
    m4a_path = ROOT / "audio" / f"{video_id}_sample.m4a"
    json_path = LOG_DIR / f"{video_id}_04_audio.json"

    print(f"\n=== backfill {video_id} ===")
    print(f"  log: {log_path} ({'exists' if log_path.exists() else 'MISSING'})")
    print(f"  m4a: {m4a_path} ({'exists' if m4a_path.exists() else 'MISSING'})")
    print(f"  json: {json_path} ({'exists' if json_path.exists() else 'will create'})")

    if not log_path.exists():
        print(f"  [ABORT] log missing — cannot verify DONE marker")
        return False

    log_text = log_path.read_text()
    done_lines = [
        l for l in log_text.splitlines()
        if "DONE" in l and "audio sample extracted" in l
    ]
    print(f"  DONE lines in log: {len(done_lines)}")
    if not done_lines:
        print(f"  [ABORT] no DONE marker in log — won't write false success")
        return False

    if not m4a_path.exists():
        print(f"  [ABORT] m4a missing — nothing to probe")
        return False

    logger = logging.getLogger(f"backfill_{video_id}")
    info = probe_audio(m4a_path, logger)
    print(f"  probe: {info}")

    write_stub(
        video_id,
        FakeArgs(),
        logger,
        "ok",
        detail=(
            f"sample extracted: {info.get('duration', 0):.1f}s, "
            f"{info.get('codec', '?')}, {info.get('channels', 0)}ch, "
            f"{info.get('sample_rate', '?')}Hz, {info.get('size_bytes', 0)} bytes"
        ),
    )
    print(f"  [OK] {video_id} backfilled: status=ok, {info.get('duration', 0):.1f}s")
    return True

if __name__ == "__main__":
    targets = ["6fa1129f", "67ec9978"]
    results = {}
    for vid in targets:
        results[vid] = backfill_one(vid)

    print("\n=== summary ===")
    for vid, ok in results.items():
        print(f"  {vid}: {'OK' if ok else 'FAILED'}")

    if not all(results.values()):
        print("\n[ABORT] one or more backfills failed — not proceeding to deletion")
        sys.exit(1)

    print("\n[DONE] all backfills successful")