"""Analyze a transcoded MP4, never an arbitrary URL or the original upload."""
import functools
import io
import os
import subprocess

import av
import numpy as np

from .language import chat, describe, vector_index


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
        count = 0
        for at in np.linspace(0, max(0, duration-0.2), min(96, max(1, int(duration/4)+1))):
            video.seek(int(at * av.time_base), backward=True)
            frame = next((f for f in video.decode(stream) if f.time is not None and f.time >= at), None)
            if frame is None:
                continue
            img = frame.to_image()
            thumb = np.asarray(img.resize((48, 27)).convert("L"), dtype=np.float32)
            if previous is not None and np.mean(np.abs(previous-thumb)) < 5:
                continue
            previous = thumb
            img.thumbnail((1000, 700))
            yield round(frame.time, 2), img
            count += 1
            if count >= 24:
                return


def read_frame(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    result = subprocess.run(["tesseract", "stdin", "stdout", "-l", "chi_sim+eng"],
                            input=buf.getvalue(), capture_output=True, timeout=12, check=True)
    return " ".join(result.stdout.decode().split())[:400]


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
        text = read_frame(image)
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
    modes = ["asr"] if has_audio else []
    last = ""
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
        combined = " ".join(filter(None, (text, label)))
        if combined and combined != last:
            cues.append(dict(startSec=at, endSec=round(min(duration, at+4), 2), text=combined, kind="frame"))
        last = combined
    if not modes:
        raise RuntimeError("No analyzer available")
    cues.sort(key=lambda c: c["startSec"])
    if len(cues) > 5000 or sum(len(c["text"]) for c in cues) > 150000:
        raise ValueError("transcript exceeds document budget")
    return dict(segments=cues, modes=modes, _vectors=vector_index(cues), **describe(cues))
