"""Analyze a transcoded MP4, never an arbitrary URL or the original upload."""
import functools
import io
import math
import os
import re
import subprocess

import av
import numpy as np
from PIL import ImageOps

from .language import chat, describe, select_frame_lines, vector_index


@functools.lru_cache(maxsize=1)
def recognizer():
    from faster_whisper import WhisperModel
    return WhisperModel(os.getenv("VIDEO_ASR_MODEL", "base"), device="cpu", compute_type="int8",
                        cpu_threads=2, num_workers=1)


def speech(path, duration):
    engine = recognizer()
    language = os.getenv("VIDEO_ASR_LANGUAGE") or None
    # Keep PCM memory bounded even at the two-hour upload limit.
    for start in range(0, int(duration)+1, 300):
        if start >= duration:
            break
        pcm = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-threads", "2",
                              "-ss", str(start), "-i", str(path), "-t", "300", "-vn",
                              "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                             stdout=subprocess.PIPE, timeout=90, check=True).stdout
        if len(pcm) < 3200:
            continue
        audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
        segments, _ = engine.transcribe(audio, language=language, vad_filter=True, beam_size=3,
                                        condition_on_previous_text=False, word_timestamps=False)
        for seg in segments:
            if seg.text.strip() and start + seg.start < duration:
                yield dict(startSec=round(start+seg.start, 2), endSec=round(min(duration, start+seg.end), 2),
                           text=seg.text.strip()[:500], kind="speech")


def frames(path, duration):
    with av.open(str(path)) as video:
        stream = video.streams.video[0]
        stream.thread_count = 2
        previous = None
        # Sample inside scenes instead of repeatedly hitting transitions at 0, 4, 8 ... seconds.
        # Spread the OCR budget over the whole video, even when every frame changes.
        samples = min(24, max(1, math.ceil(duration / 2)))
        interval = duration / samples
        for i in range(samples):
            at = (i + 0.5) * interval
            if i == 0:
                at = min(at, 2)
            elif i == samples - 1:
                at = max(at, duration - 2)
            at = min(at, max(0, duration - 0.2))
            video.seek(int(at * av.time_base), backward=True)
            frame = next((f for f in video.decode(stream) if f.time is not None and f.time >= at), None)
            if frame is None:
                continue
            img = frame.to_image()
            thumb = np.asarray(img.resize((48, 27)).convert("L"), dtype=np.float32)
            if previous is not None and np.mean(np.abs(previous-thumb)) < 5:
                continue
            previous = thumb
            img.thumbnail((1600, 900))
            yield round(frame.time, 2), img


def clean_line(words):
    # Logos beside a heading are often read as one or two letters with a large gap.
    first, confidence, left, width, height = words[0]
    if len(words) > 1:
        gap = words[1][2] - left - width
        if re.fullmatch(r"[A-Za-z]{1,2}", first) and confidence < 85 and gap >= height:
            words = words[1:]
    line = " ".join(w[0] for w in words)
    line = re.sub(r"(?<!\S)(?:[©®●◉○✓✔]+(?!\s*\d{4})|[{(][oO0])(?=\s|$)", "、", line)
    line = line.strip(" 、")
    line = re.sub(r"^(?:[_】)”]+\s+|O (?=[一-鿿]{3,}))", "", line)
    line = re.sub(r"(?<=[一-鿿])\s+e{2,}$", "", line)
    if "【" in line and "】" not in line:
        line = line.replace("【", "").replace(" J，", "，")
    line = re.sub(r"\s+", " ", line).strip()
    return re.sub(r"(?<=[一-鿿]) (?=[一-鿿])| (?=[，。？！、；：,.!?])|(?<=[，。？！、；：]) (?=[一-鿿])", "", line)


def ocr_lines(tsv):
    """Keep OCR line boundaries for evidence selection and suppress low-confidence UI fragments."""
    lines = {}
    for row in tsv.splitlines():
        fields = row.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5":
            continue
        word = fields[11].strip()
        confidence = float(fields[10])
        if not word:
            continue
        lines.setdefault(tuple(fields[1:5]), []).append(
            (word, confidence, int(fields[6]), int(fields[8]), int(fields[9])))

    result = {}
    for words in lines.values():
        score = sum(w[1] for w in words) / len(words)
        if score < 65:
            continue
        line = clean_line(words)
        if not re.search(r"\w", line):
            continue
        if len(line) == 1 and line.isascii():
            continue
        if score < 90 and re.fullmatch(r"[a-zA-Z]{1,2}|[a-z]{3}", line):
            continue
        result[line] = max(score, result.get(line, 0))
    # Prefer confident lines on dense screens, but allow lower scores on blurry, sparse frames.
    threshold = 85 if sum(s >= 85 for s in result.values()) >= 3 else 65
    return [line for line, score in result.items() if score >= threshold]


def read_frame(img, timeout=25):
    buf = io.BytesIO()
    gray = img.convert("L")
    if np.median(np.asarray(gray.resize((48, 27)))) < 115:
        gray = ImageOps.invert(gray)
    gray.save(buf, "PNG")
    result = subprocess.run(["tesseract", "stdin", "stdout", "-l", "chi_sim+eng", "tsv"],
                            input=buf.getvalue(), capture_output=True, timeout=timeout, check=True)
    return "\n".join(ocr_lines(result.stdout.decode()))[:600]


def inspect_frame(payload, offset):
    if not 0 <= offset <= 30:
        raise ValueError("invalid offset")
    with av.open(io.BytesIO(payload), format="mpegts") as clip:
        first = None
        img = None
        for frame in clip.decode(video=0):
            if frame.time is None:
                continue
            if first is None:
                first = frame.time
            img = frame
            if frame.time - first >= offset:
                break
        if img is None:
            return ""
        image = img.to_image()
    image.thumbnail((1200, 800))
    try:
        text = read_frame(image, timeout=3)
    except (OSError, subprocess.SubprocessError):
        text = ""
    description = chat("描述当前画面和可见文字，不要推测不可见部分。", {}, image, timeout=5)
    return " ".join(filter(None, (text, description)))[:900]


def analyze(path):
    with av.open(str(path)) as video:
        duration = video.duration / av.time_base
        if not video.streams.video or not 0 < duration <= 7201:
            raise ValueError("invalid duration or stream")
        has_audio = bool(video.streams.audio)
    cues = list(speech(path, duration)) if has_audio else []
    modes = ["asr"] if cues else []
    visual = []
    for at, img in frames(path, duration):
        try:
            text = read_frame(img)
            if "ocr" not in modes:
                modes.append("ocr")
        except (OSError, subprocess.SubprocessError):
            text = ""
        label = chat("用一句话描述可见画面，提取有意义的文字或操作。", {"秒": at}, img)[:250]
        if label and "vision" not in modes:
            modes.append("vision")
        if text or label:
            visual.append((at, text.splitlines(), label))
    if not modes and not has_audio:
        raise RuntimeError("No analyzer available")
    cues.extend(select_frame_lines(visual, duration))
    cues.sort(key=lambda c: c["startSec"])
    if len(cues) > 5000 or sum(len(c["text"]) for c in cues) > 150000:
        raise ValueError("transcript exceeds document budget")
    return dict(segments=cues, modes=modes, _vectors=vector_index(cues), **describe(cues))
