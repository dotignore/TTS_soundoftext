import io
import json
import os
import shutil
import time
from pathlib import Path

import requests

# Doc: https://soundoftext.com/docs

# =============================================================================
# FAST LANGUAGE SWITCH — change only these
# =============================================================================
# Language of words in input.txt
#   "en" | "de" | "ru" | "uk"
SOURCE_LANG = "de"

# "combo" = several pronunciations inside ONE mp3 (with pauses)
# "single" = one voice only (SOURCE_LANG)
MODE = "combo"

# Order of voices inside each MP3 (combo mode).
# 1s silence -> Russian -> 0.5s pause -> German
COMBO_LANGS = ["ru", "de"]

# Pause BETWEEN pronunciations (milliseconds)
PAUSE_BETWEEN_MS = 500

# Silence BEFORE the first pronunciation
SILENCE_MS = 1000

INPUT_FILE = "input.txt"
OUTPUT_DIR = "dwld"

# FFmpeg folder (bin with ffmpeg.exe / ffprobe.exe). Leave "" to use PATH only.
FFMPEG_DIR = r"C:\ffmpeg\bin"
# =============================================================================

VOICES = {
    "en": {"voice": "en-US", "suffix": "_en", "translate_code": "en"},
    "de": {"voice": "de-DE", "suffix": "_de", "translate_code": "de"},
    "ru": {"voice": "ru-RU", "suffix": "_ru", "translate_code": "ru"},
    "uk": {"voice": "uk-UA", "suffix": "-ua", "translate_code": "uk"},
}

API_SOUNDS = "https://api.soundoftext.com/sounds"
HEADERS = {"Content-Type": "application/json"}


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
    """Configure pydub; pydub finds ffprobe via PATH, so inject FFMPEG_DIR."""
    ffmpeg, ffprobe = resolve_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(
            f"FFmpeg not found. Set FFMPEG_DIR (now: {FFMPEG_DIR!r}) or add to PATH."
        )

    bin_dir = str(Path(ffmpeg).parent)
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    if bin_dir not in path_parts:
        os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")

    from pydub import AudioSegment

    AudioSegment.converter = ffmpeg
    AudioSegment.ffprobe = ffprobe
    return AudioSegment


def get_lang_cfg(code: str) -> dict:
    if code not in VOICES:
        raise ValueError(f"Unknown LANG '{code}'. Use one of: {', '.join(VOICES)}")
    return VOICES[code]


def create_sound(text: str, voice: str) -> str:
    post = requests.post(
        API_SOUNDS,
        data=json.dumps({
            "engine": "Google",
            "data": {"text": text, "voice": voice},
        }),
        headers=HEADERS,
    )
    print(post.text)
    data = post.json()
    if not data.get("success"):
        raise RuntimeError(f"Create sound failed: {data}")
    return data["id"]


def wait_sound_url(sound_id: str, retries: int = 20, delay: float = 0.5) -> str:
    for _ in range(retries):
        get = requests.get(f"{API_SOUNDS}/{sound_id}", headers=HEADERS)
        body = get.json()
        status = body.get("status")
        if status == "Done":
            return body["location"]
        if status == "Error":
            raise RuntimeError(f"Sound error: {body.get('message')}")
        time.sleep(delay)
    raise TimeoutError(f"Sound not ready: {sound_id}")


def download_mp3(url: str, path: Path) -> None:
    r = requests.get(url)
    r.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)


def fetch_tts_bytes(text: str, lang_code: str) -> bytes:
    voice = get_lang_cfg(lang_code)["voice"]
    print(f"  TTS [{lang_code}/{voice}]: {text}")
    sound_id = create_sound(text, voice)
    url = wait_sound_url(sound_id)
    print(f"  {url}")
    r = requests.get(url)
    r.raise_for_status()
    return r.content


def make_filename(word: str, suffix: str) -> str:
    safe = word.strip().lower().replace("/", "-").replace("\\", "-").replace(":", "-")
    return f"{safe}{suffix}.mp3"


def translate_one(text: str, src: str, dest: str) -> str:
    if src == dest:
        return text
    from deep_translator import GoogleTranslator

    return GoogleTranslator(source=src, target=dest).translate(text)


def texts_for_combo(source_word: str, source_lang: str, track_langs: list[str]) -> dict[str, str]:
    """Map lang -> spoken text (translate from SOURCE_LANG when needed)."""
    src_t = get_lang_cfg(source_lang)["translate_code"]
    result = {}
    for lang in track_langs:
        dest_t = get_lang_cfg(lang)["translate_code"]
        if lang == source_lang:
            result[lang] = source_word
        else:
            result[lang] = translate_one(source_word, src_t, dest_t)
            time.sleep(0.05)
    return result


def build_combo_audio(parts: list[bytes], pause_ms: int, lead_ms: int):
    AudioSegment = setup_pydub()
    pause = AudioSegment.silent(duration=pause_ms) if pause_ms > 0 else AudioSegment.silent(0)
    lead = AudioSegment.silent(duration=lead_ms) if lead_ms > 0 else AudioSegment.silent(0)

    combined = lead
    for i, raw in enumerate(parts):
        segment = AudioSegment.from_file(io.BytesIO(raw), format="mp3")
        if i > 0:
            combined += pause
        combined += segment
    return combined


def convert_combo(words: list[str]) -> None:
    out_dir = Path(OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    suffix = "_" + "_".join(COMBO_LANGS)
    print(
        f"\n=== COMBO {len(words)} words | "
        f"{' -> pause -> '.join(COMBO_LANGS)} | "
        f"pause={PAUSE_BETWEEN_MS}ms ===\n"
    )

    created = 0
    skipped = 0

    for word in words:
        word = word.strip()
        if not word:
            continue

        filename = make_filename(word, suffix)
        out_path = out_dir / filename

        if out_path.is_file() and out_path.stat().st_size > 0:
            print(f"SKIP (exists): {filename}")
            skipped += 1
            print("=" * 60)
            continue

        print(f"Word (source {SOURCE_LANG}): {word}")
        texts = texts_for_combo(word, SOURCE_LANG, COMBO_LANGS)
        for lang in COMBO_LANGS:
            print(f"  {lang}: {texts[lang]}")

        parts = [fetch_tts_bytes(texts[lang], lang) for lang in COMBO_LANGS]
        combined = build_combo_audio(parts, PAUSE_BETWEEN_MS, SILENCE_MS)
        combined.export(str(out_path), format="mp3")
        print(f"Saved: {filename}")
        created += 1
        print("=" * 60)

    print(f"\nSummary [combo]: created={created}, skipped={skipped}")


def convert_single(words: list[str], lang_code: str) -> None:
    cfg = get_lang_cfg(lang_code)
    voice = cfg["voice"]
    suffix = cfg["suffix"]
    out_dir = Path(OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n=== SINGLE {len(words)} words | LANG={lang_code} | voice={voice} ===\n")

    created = 0
    skipped = 0

    for word in words:
        word = word.strip()
        if not word:
            continue

        filename = make_filename(word, suffix)
        out_path = out_dir / filename

        if out_path.is_file() and out_path.stat().st_size > 0:
            print(f"SKIP (exists): {filename}")
            skipped += 1
            print("=" * 60)
            continue

        print(f"Word: {word}")
        raw = fetch_tts_bytes(word, lang_code)
        out_path.write_bytes(raw)

        if SILENCE_MS > 0:
            AudioSegment = setup_pydub()
            audio = AudioSegment.from_file(str(out_path), format="mp3")
            (AudioSegment.silent(duration=SILENCE_MS) + audio).export(str(out_path), format="mp3")
            print(f"Added {SILENCE_MS}ms silence")

        created += 1
        print("=" * 60)

    print(f"\nSummary [{lang_code}]: created={created}, skipped={skipped}")


def main() -> None:
    get_lang_cfg(SOURCE_LANG)
    for lang in COMBO_LANGS:
        get_lang_cfg(lang)

    print(f"MODE = {MODE}")
    print(f"SOURCE_LANG = {SOURCE_LANG} ({get_lang_cfg(SOURCE_LANG)['voice']})")
    if MODE == "combo":
        print(f"COMBO_LANGS = {COMBO_LANGS}")
        print(f"PAUSE_BETWEEN_MS = {PAUSE_BETWEEN_MS}")

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        input_lines = [line.strip() for line in f if line.strip()]

    if MODE == "combo":
        convert_combo(input_lines)
    elif MODE == "single":
        convert_single(input_lines, SOURCE_LANG)
    else:
        raise ValueError("MODE must be 'combo' or 'single'")

    print("\nDone.")


if __name__ == "__main__":
    main()
