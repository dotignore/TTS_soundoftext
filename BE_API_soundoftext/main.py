"""
Vocabulary TTS: Russian (Dmitry) once, then German (Killian) three times.
Uses Edge neural voices + pronunciation checks (ё/й/stress, German umlauts).
"""
from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import time
from pathlib import Path

import edge_tts
from deep_translator import GoogleTranslator

from pronunciation import prepare_for_tts, stress_parts_for_word, strip_stress

# =============================================================================
# FAST SWITCH — change only these
# =============================================================================
# Language of words in input.txt
SOURCE_LANG = "de"

# Voices (Edge TTS)
VOICE_RU = "ru-RU-DmitryNeural"   # RU-Dmitry
VOICE_DE = "de-DE-KillianNeural"  # DE-Killian

# False = normal full-word speech (recommended).
# True  = choppy syllable stitching (do not use — sounds bad).
RU_FORCE_STRESS = False

# Inside each MP3:
#   1s silence -> Russian -> 0.5s -> German -> 0.5s -> German -> 0.5s -> German
SILENCE_MS = 1000
PAUSE_BETWEEN_MS = 500
GERMAN_REPEAT = 3

INPUT_FILE = "input.txt"
# Russian line N matches input.txt line N. No online translation.
RU_FILE = r"C:\github\TTS_soundoftext\pdf_mp3\vacabulery_ru._v2.txt"
OUTPUT_DIR = "dwld"
# Finished MP3 is written here first, then moved to OUTPUT_DIR.
# A crash leaves the file in tmp, so the next run continues from the last word.
TMP_DIR_NAME = "tmp"
FFMPEG_DIR = r"C:\ffmpeg\bin"
# =============================================================================

VOICE_BY_LANG = {
    "ru": VOICE_RU,
    "de": VOICE_DE,
}

# Local DE -> RU cache (avoids Google rate limits; expand as needed)
DE_RU_CACHE = {
    "lieferung": "доставка",
    "post": "почта",
    "liefern": "доставлять",
    "verlassen für": "уезжать за",
    "packung": "упаковка",
    "provinz": "провинция",
    "provinziell": "провинциальный",
}

TRANSLATE_CACHE_FILE = Path("translate_cache_de_ru.json")


def resolve_ffmpeg() -> tuple[str | None, str | None]:
    candidates = []
    if FFMPEG_DIR:
        candidates.append(Path(FFMPEG_DIR))
    which = shutil.which("ffmpeg")
    if which:
        candidates.append(Path(which).parent)
    for folder in candidates:
        ffmpeg = folder / "ffmpeg.exe"
        ffprobe = folder / "ffprobe.exe"
        if ffmpeg.is_file() and ffprobe.is_file():
            return str(ffmpeg), str(ffprobe)
    return None, None


def setup_pydub():
    ffmpeg, ffprobe = resolve_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(f"FFmpeg not found. Set FFMPEG_DIR={FFMPEG_DIR!r}")
    bin_dir = str(Path(ffmpeg).parent)
    if bin_dir not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
    from pydub import AudioSegment

    AudioSegment.converter = ffmpeg
    AudioSegment.ffprobe = ffprobe
    return AudioSegment


def make_filename(word: str) -> str:
    safe = word.strip().lower()
    safe = re.sub(r'[\\/:*?"<>|]', "-", safe)
    return f"{safe}_ru_de{GERMAN_REPEAT}.mp3"


def _is_ready(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def finish_mp3(audio, filename: str, out_dir: Path) -> Path:
    """
    Write the full MP3 into dwld/tmp, and move it to dwld only after export succeeds.
    A hang during writing leaves dwld unchanged, so the next run repeats that word.
    """
    tmp_dir = out_dir / TMP_DIR_NAME
    tmp_dir.mkdir(parents=True, exist_ok=True)
    final_path = out_dir / filename
    tmp_path = tmp_dir / filename
    part_path = tmp_dir / f"{filename}.part"

    if part_path.exists():
        part_path.unlink()

    audio.export(str(part_path), format="mp3")
    if not _is_ready(part_path):
        raise RuntimeError(f"Export failed: {filename}")

    part_path.replace(tmp_path)
    shutil.move(str(tmp_path), str(final_path))
    return final_path


def word_tmp_dir(out_dir: Path, filename: str) -> Path:
    stem = filename[:-4] if filename.lower().endswith(".mp3") else filename
    folder = out_dir / TMP_DIR_NAME / stem
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save_bytes(raw: bytes, path: Path) -> None:
    """Write a finished piece into tmp. A crash leaves only a .part file, which is ignored."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    if part.exists():
        part.unlink()
    part.write_bytes(raw)
    if not _is_ready(part):
        raise RuntimeError(f"Empty tmp file: {part}")
    part.replace(path)


async def tts_cached(text: str, voice: str, path: Path) -> bytes:
    if _is_ready(path):
        print(f"  TMP reuse: {path.name}")
        return path.read_bytes()
    raw = await edge_tts_bytes(text, voice)
    save_bytes(raw, path)
    print(f"  TMP saved: {path}")
    return raw


def take_finished_from_tmp(filename: str, out_dir: Path) -> bool:
    """If the MP3 was fully written to tmp but not moved, move it and skip TTS."""
    tmp_path = out_dir / TMP_DIR_NAME / filename
    final_path = out_dir / filename
    if _is_ready(final_path) or not _is_ready(tmp_path):
        return False
    shutil.move(str(tmp_path), str(final_path))
    return True


def _load_translate_cache() -> dict[str, str]:
    if TRANSLATE_CACHE_FILE.is_file():
        import json

        return json.loads(TRANSLATE_CACHE_FILE.read_text(encoding="utf-8"))
    return {}


def _save_translate_cache(cache: dict[str, str]) -> None:
    import json

    TRANSLATE_CACHE_FILE.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def translate(text: str, src: str, dest: str) -> str:
    if src == dest:
        return text

    key = text.strip().lower()
    if src == "de" and dest == "ru":
        if key in DE_RU_CACHE:
            return DE_RU_CACHE[key]
        cache = _load_translate_cache()
        if key in cache:
            return cache[key]

    last_err: Exception | None = None
    for attempt in range(5):
        try:
            result = GoogleTranslator(source=src, target=dest).translate(text)
            if src == "de" and dest == "ru":
                cache = _load_translate_cache()
                cache[key] = result
                _save_translate_cache(cache)
            return result
        except Exception as e:
            last_err = e
            wait = 2 * (attempt + 1)
            print(f"  translate retry {attempt + 1}/5 after {wait}s ({e})")
            time.sleep(wait)
    raise RuntimeError(f"Translate failed for {text!r}: {last_err}")


async def edge_tts_bytes(text: str, voice: str) -> bytes:
    last_err: Exception | None = None
    speak = strip_stress(text)
    for attempt in range(8):
        try:
            communicate = edge_tts.Communicate(speak, voice)
            chunks: list[bytes] = []
            async for message in communicate.stream():
                if message["type"] == "audio":
                    chunks.append(message["data"])
            if chunks:
                return b"".join(chunks)
            raise RuntimeError(f"No audio for voice={voice!r} text={speak!r}")
        except Exception as e:
            last_err = e
            wait = 3 * (attempt + 1)
            print(f"  TTS retry {attempt + 1}/8 after {wait}s ({e})")
            await asyncio.sleep(wait)
    raise RuntimeError(f"TTS failed for {speak!r} / {voice}: {last_err}")


def _seg_from_mp3(raw: bytes):
    AudioSegment = setup_pydub()
    return AudioSegment.from_file(io.BytesIO(raw), format="mp3")


async def tts_russian_forced(text: str, voice: str):
    """
    Speak Russian with forced lexical stress.
    Stressed syllable: louder + slightly slower (Dmitry ignores ́ marks).
    """
    AudioSegment = setup_pydub()
    tokens = re.findall(r"\s+|[^\s]+", text)
    combined = AudioSegment.silent(duration=0)
    any_forced = False

    for tok in tokens:
        if tok.isspace():
            combined += AudioSegment.silent(duration=80)
            continue

        clean = strip_stress(tok)
        parts = stress_parts_for_word(clean) if RU_FORCE_STRESS else None
        if not parts:
            combined += _seg_from_mp3(await edge_tts_bytes(clean, voice))
            continue

        before, stressed, after = parts
        print(f"  RU stress force: {before!r}+[{stressed!r}]+{after!r}")
        any_forced = True
        segs = []
        if before:
            segs.append(_seg_from_mp3(await edge_tts_bytes(before, voice)) - 2)
        mid = _seg_from_mp3(await edge_tts_bytes(stressed, voice)) + 6
        mid = mid._spawn(
            mid.raw_data, overrides={"frame_rate": int(mid.frame_rate * 0.90)}
        ).set_frame_rate(mid.frame_rate)
        segs.append(mid)
        if after:
            segs.append(_seg_from_mp3(await edge_tts_bytes(after, voice)) - 2)

        word_audio = segs[0]
        for s in segs[1:]:
            word_audio = word_audio.append(s, crossfade=25)
        combined += word_audio

    if not any_forced:
        print("  RU stress: no dictionary entry — plain Dmitry")
    buf = io.BytesIO()
    combined.export(buf, format="mp3")
    return buf.getvalue()


def trim_trailing_silence(segment, keep_ms: int = 40):
    """Cut silence after the last spoken sound. Keeps a short tail so the word is not clipped."""
    from pydub.silence import detect_nonsilent

    spans = detect_nonsilent(segment, min_silence_len=80, silence_thresh=-40)
    if not spans:
        return segment
    end = min(len(segment), spans[-1][1] + keep_ms)
    if end >= len(segment) - 30:
        return segment
    return segment[:end]


def build_combo(parts: list[bytes], pause_ms: int, lead_ms: int):
    AudioSegment = setup_pydub()
    pause = AudioSegment.silent(duration=pause_ms) if pause_ms > 0 else AudioSegment.silent(0)
    lead = AudioSegment.silent(duration=lead_ms) if lead_ms > 0 else AudioSegment.silent(0)
    combined = lead
    last = len(parts) - 1
    for i, raw in enumerate(parts):
        segment = AudioSegment.from_file(io.BytesIO(raw), format="mp3")
        # No pause after the last German pronunciation
        if i == last:
            segment = trim_trailing_silence(segment)
        if i > 0:
            combined += pause
        combined += segment
    return combined


def load_lines(path: str | Path) -> list[str]:
    return [line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


async def process_word(de_raw: str, ru_raw: str, out_dir: Path) -> str:
    """Returns 'created' | 'skipped'. de_raw is the German text, ru_raw is already translated."""
    filename = make_filename(de_raw)
    out_path = out_dir / filename
    if _is_ready(out_path):
        print(f"SKIP (done): {filename}")
        return "skipped"
    if take_finished_from_tmp(filename, out_dir):
        print(f"MOVED from tmp: {filename}")
        return "skipped"

    ru_speak, ru_warns = prepare_for_tts(ru_raw, "ru")
    de_speak, de_warns = prepare_for_tts(de_raw, "de")

    print(f"\nWord: {de_raw}")
    print(f"  RU raw: {ru_raw!r}  -> speak: {ru_speak!r}")
    print(f"  DE raw: {de_raw!r}  -> speak: {de_speak!r}")
    for w in ru_warns + de_warns:
        print(f"  ! {w}")

    parts: list[bytes] = []
    pieces = word_tmp_dir(out_dir, filename)
    print(f"  TMP folder: {pieces}")

    ru_plain = strip_stress(ru_speak)
    print(f"  TTS RU [{VOICE_RU}]: {ru_plain}")
    if RU_FORCE_STRESS:
        ru_path = pieces / "01_ru.mp3"
        if _is_ready(ru_path):
            print(f"  TMP reuse: {ru_path.name}")
            parts.append(ru_path.read_bytes())
        else:
            raw = await tts_russian_forced(ru_speak, VOICE_RU)
            save_bytes(raw, ru_path)
            print(f"  TMP saved: {ru_path}")
            parts.append(raw)
    else:
        parts.append(await tts_cached(ru_plain, VOICE_RU, pieces / "01_ru.mp3"))

    for n in range(1, GERMAN_REPEAT + 1):
        print(f"  TTS DE #{n} [{VOICE_DE}]: {de_speak}")
        parts.append(await tts_cached(de_speak, VOICE_DE, pieces / f"{n + 1:02d}_de.mp3"))

    audio = build_combo(parts, PAUSE_BETWEEN_MS, SILENCE_MS)
    finish_mp3(audio, filename, out_dir)
    shutil.rmtree(pieces, ignore_errors=True)
    print(f"  Saved: {filename}")
    return "created"


async def main_async() -> None:
    print(f"SOURCE_LANG = {SOURCE_LANG}")
    print(f"VOICE_RU = {VOICE_RU}")
    print(f"VOICE_DE = {VOICE_DE}")
    print(
        f"Pattern: {SILENCE_MS}ms silence -> RU -> "
        f"({PAUSE_BETWEEN_MS}ms -> DE) x{GERMAN_REPEAT}"
    )

    de_words = load_lines(INPUT_FILE)
    ru_words = load_lines(RU_FILE)
    if len(de_words) != len(ru_words):
        raise RuntimeError(
            f"Line count mismatch: {INPUT_FILE}={len(de_words)} {RU_FILE}={len(ru_words)}"
        )
    print(f"RU list: {RU_FILE} ({len(ru_words)} lines, no online translate)")

    out_dir = Path(OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    created = skipped = 0
    total = len(de_words)
    for index, (de_raw, ru_raw) in enumerate(zip(de_words, ru_words), start=1):
        print(f"[{index}/{total}] {de_raw} -> {ru_raw}")
        status = await process_word(de_raw, ru_raw, out_dir)
        if status == "created":
            created += 1
        else:
            skipped += 1
        time.sleep(0.15)

    print(f"\nDone. created={created}, skipped={skipped}")
    print(f"Folder: {out_dir.resolve()}")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
