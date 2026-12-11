"""Post-generation quality checks for merchant videos.

The current Seedance adapter can burn narration into the picture even when the
prompt forbids subtitles.  On the macOS single-machine MVP we sample the
returned clip and use the system Vision framework to stop subtitle-bearing
clips before delivery.  This is intentionally a local compatibility check:
the exit condition is a provider-side no-text guarantee or a portable OCR
service with the same tests and failure behavior.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


_SWIFT_DETECTOR = Path(__file__).with_name("video_text_detector.swift")
_XCODE_DEVELOPER_DIR = Path("/Applications/Xcode.app/Contents/Developer")
_SWIFT_CACHE = Path("/tmp/ai-video-mvp-swift-cache")


def _spoken_text(value):
    return re.sub(r"\s+", "", str(value or ""))


def subtitle_detection_result(lines, sampled_frames):
    detections = []
    subtitle_frames = set()
    for line in lines:
        try:
            row = json.loads(line)
            confidence = float(row.get("confidence") or 0)
            y = float(row.get("y") or 0)
            width = float(row.get("width") or 0)
            height = float(row.get("height") or 0)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        text = _spoken_text(row.get("text"))
        if len(text) < 2 or confidence < 0.25:
            continue
        subtitle_like = (
            y <= 0.36
            and 0.012 <= height <= 0.12
            and width >= 0.12
        )
        if not subtitle_like:
            continue
        frame_name = Path(str(row.get("frame") or "")).name
        subtitle_frames.add(frame_name)
        detections.append({
            "frame": frame_name,
            "text": text[:80],
            "confidence": round(confidence, 3),
            "y": round(y, 4),
            "width": round(width, 4),
            "height": round(height, 4),
        })
    return {
        "available": True,
        "passed": len(subtitle_frames) < 2,
        "sampled_frames": int(sampled_frames or 0),
        "subtitle_frame_count": len(subtitle_frames),
        "detections": detections[:12],
        "reason": (
            "未检测到持续字幕"
            if len(subtitle_frames) < 2 else
            f"检测到 {len(subtitle_frames)} 个抽样画面含持续字幕"
        ),
    }


def detect_burned_in_subtitles(video_path, *, sample_interval=2.0):
    """Return a reviewable result without treating unavailable OCR as pass."""
    video_path = Path(video_path)
    result = {
        "available": False,
        "passed": False,
        "sampled_frames": 0,
        "subtitle_frame_count": 0,
        "detections": [],
        "reason": "文字检测不可用",
    }
    if not video_path.is_file():
        result["reason"] = "视频文件不存在"
        return result
    if not _SWIFT_DETECTOR.is_file() or not _XCODE_DEVELOPER_DIR.is_dir():
        result["reason"] = "本机文字检测组件不可用"
        return result
    try:
        with tempfile.TemporaryDirectory(prefix="video-text-check-") as temp:
            temp_path = Path(temp)
            frame_pattern = temp_path / "frame-%03d.jpg"
            subprocess.run(
                [
                    "ffmpeg", "-v", "error", "-y",
                    "-i", str(video_path),
                    "-vf", f"fps=1/{float(sample_interval):g}",
                    "-q:v", "3",
                    str(frame_pattern),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=45,
            )
            frames = sorted(temp_path.glob("frame-*.jpg"))
            result["sampled_frames"] = len(frames)
            if not frames:
                result["reason"] = "没有取得视频抽样画面"
                return result
            _SWIFT_CACHE.mkdir(parents=True, exist_ok=True)
            environment = os.environ.copy()
            environment["DEVELOPER_DIR"] = str(_XCODE_DEVELOPER_DIR)
            environment["CLANG_MODULE_CACHE_PATH"] = str(_SWIFT_CACHE)
            completed = subprocess.run(
                [
                    "xcrun", "swift", str(_SWIFT_DETECTOR),
                    *[str(frame) for frame in frames],
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
                env=environment,
            )
    except (OSError, subprocess.SubprocessError) as exc:
        result["reason"] = f"文字检测执行失败：{str(exc)[:120]}"
        return result

    return subtitle_detection_result(
        completed.stdout.splitlines(),
        result["sampled_frames"],
    )
