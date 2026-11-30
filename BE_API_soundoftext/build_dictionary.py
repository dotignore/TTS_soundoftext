"""
Dictionary builder: vocab_en_ru_de.tsv -> MP3 per word, split into folders of 50.

Each MP3 (same audio settings as main.py):
    1s silence -> Russian (Dmitry) -> 0.5s -> German (Killian) x3 with 0.5s pauses

Output:
    dwld_dict/0001-0050/0001 der Neffe - племянник.mp3
    dwld_dict/0051-0100/...

Safe to re-run: finished files are skipped, so a crash continues from the last word.
Usage:
    py -3.13 build_dictionary.py            # all words
    py -3.13 build_dictionary.py 1 50       # only words 1..50
"""
from __future__ import annotations

import asyncio
import csv
import re
import shutil
import sys
from pathlib import Path

import edge_tts

import config
import main as _main
from config import (
    BLOCKS_BEFORE_COOLDOWN,
    COOLDOWN_BETWEEN_PASSES,
    DELAY_BETWEEN_WORDS,
    GERMAN_REPEAT,
    MAX_PASSES,
    PACE_MAX,
    PACE_MIN,
    PACE_START,
    PAUSE_BETWEEN_MS,
    QUIET_COOLDOWN,
    REQUEST_RETRIES,
    RETRY_WAIT,
    SILENCE_MS,
    VOICE_DE,
    VOICE_RU,
    WORDS_PER_FOLDER,
)
from main import (
    _is_ready,
    build_combo,
    finish_mp3,
    save_bytes,
    take_finished_from_tmp,
    word_tmp_dir,
)
from pronunciation import prepare_for_tts, strip_stress

# All tunable settings live in config.py. Paths are resolved next to this file.
VOCAB_FILE = Path(__file__).with_name(config.WORDS_FILE)
OUTPUT_DIR = Path(__file__).with_name(config.OUTPUT_DIR)
# main.py does the MP3 stitching, so point its FFmpeg at the config value too.
_main.FFMPEG_DIR = config.FFMPEG_DIR

# Current adaptive pace (module-level so it carries across words and passes).
_pace = PACE_START


def _is_block_error(e: Exception) -> bool:
    txt = str(e).lower()
    return "1006" in txt or "closed the connection" in txt or "no audio" in txt


async def _edge_once(text: str, voice: str) -> bytes:
    """One Edge TTS request. Raises on block or empty audio."""
    communicate = edge_tts.Communicate(text, voice)
    chunks: list[bytes] = []
    async for message in communicate.stream():
        if message["type"] == "audio":
            chunks.append(message["data"])
    if not chunks:
        raise RuntimeError(f"No audio for {text!r} / {voice}")
    return b"".join(chunks)


async def fetch_tts(text: str, voice: str, path: Path) -> bytes:
    """
    Fetch one piece, pacing requests. A few quick attempts, then raise so the
    caller can defer the word (we don't keep poking a blocked server).
    Reuses an already-downloaded piece from tmp.
    """
    global _pace
    if _is_ready(path):
        return path.read_bytes()

    last_err: Exception | None = None
    for attempt in range(REQUEST_RETRIES):
        await asyncio.sleep(_pace)
        try:
            raw = await _edge_once(text, voice)
            save_bytes(raw, path)
            _pace = max(PACE_MIN, _pace * 0.9)  # success: ease pace down a bit
            return raw
        except Exception as e:  # noqa: BLE001
            if not _is_block_error(e):
                raise
            last_err = e
            _pace = min(PACE_MAX, _pace * 1.3)  # blocked: slow down
            if attempt < REQUEST_RETRIES - 1:
                await asyncio.sleep(RETRY_WAIT)
    raise RuntimeError(f"blocked (rate limit): {last_err}")


def load_vocab(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    for r in rows:
        r["num"] = int(r["num"])
    return rows


def folder_for(num: int, total: int) -> str:
    start = (num - 1) // WORDS_PER_FOLDER * WORDS_PER_FOLDER + 1
    end = min(start + WORDS_PER_FOLDER - 1, total)
    return f"{start:04d}-{end:04d}"


def safe_name(text: str) -> str:
    text = re.sub(r'[\\/:*?"<>|]', "-", text.strip())
    return re.sub(r"\s+", " ", text).rstrip(". ")


def make_filename(row: dict) -> str:
    # No number prefix; words stay ordered by their folder (0001-0050, ...).
    return f"{safe_name(row['de'])} - {safe_name(row['ru'])}.mp3"


async def process(row: dict, out_dir: Path) -> str:
    filename = make_filename(row)
    if _is_ready(out_dir / filename):
        return "skipped"
    if take_finished_from_tmp(filename, out_dir):
        return "skipped"

    ru_speak, ru_warns = prepare_for_tts(row["ru"], "ru")
    de_speak, de_warns = prepare_for_tts(row["de"], "de")
    for w in ru_warns + de_warns:
        print(f"  ! {w}")

    pieces = word_tmp_dir(out_dir, filename)
    # Russian once; German is the same text all 3 times, so fetch it once and
    # reuse the bytes. That is 2 TTS requests per word instead of 4 -> half the
    # load on the Edge TTS server. fetch_tts paces requests and rides out blocks.
    ru_bytes = await fetch_tts(strip_stress(ru_speak), VOICE_RU, pieces / "01_ru.mp3")
    de_bytes = await fetch_tts(de_speak, VOICE_DE, pieces / "02_de.mp3")
    parts = [ru_bytes] + [de_bytes] * GERMAN_REPEAT

    audio = build_combo(parts, PAUSE_BETWEEN_MS, SILENCE_MS)
    finish_mp3(audio, filename, out_dir)
    shutil.rmtree(pieces, ignore_errors=True)
    return "created"


async def one_pass(todo: list[dict], total: int) -> tuple[int, int, list[dict]]:
    """Build every word in `todo` once. Returns (created, skipped, still_failed)."""
    created = skipped = 0
    failed: list[dict] = []
    consecutive_blocks = 0
    for row in todo:
        out_dir = OUTPUT_DIR / folder_for(row["num"], total)
        out_dir.mkdir(parents=True, exist_ok=True)
        print(f"[{row['num']}/{total}] {row['en']} -> {row['ru']} -> {row['de']}")
        try:
            status = await process(row, out_dir)
        except Exception as e:
            print(f"  deferred ({e})")
            shutil.rmtree(word_tmp_dir(out_dir, make_filename(row)), ignore_errors=True)
            failed.append(row)
            consecutive_blocks += 1
            # Several blocks in a row => the rate limit is active. Go completely
            # quiet for a while so it resets, instead of poking it word after word.
            if consecutive_blocks >= BLOCKS_BEFORE_COOLDOWN:
                print(f"  rate limit hit — pausing {QUIET_COOLDOWN:.0f}s to let it reset...")
                await asyncio.sleep(QUIET_COOLDOWN)
                consecutive_blocks = 0
            continue
        consecutive_blocks = 0
        if status == "created":
            created += 1
            await asyncio.sleep(DELAY_BETWEEN_WORDS)
        else:
            skipped += 1
    return created, skipped, failed


async def main_async(first: int, last: int) -> None:
    rows = load_vocab(VOCAB_FILE)
    total = len(rows)
    todo = [r for r in rows if first <= r["num"] <= last]
    print(f"Vocab: {VOCAB_FILE.name} ({total} words), building {len(todo)}")
    print(f"Pattern: {SILENCE_MS}ms -> RU -> ({PAUSE_BETWEEN_MS}ms -> DE) x{GERMAN_REPEAT}")

    total_created = total_skipped = 0
    for attempt in range(1, MAX_PASSES + 1):
        if attempt > 1:
            print(f"\n=== Pass {attempt}: retrying {len(todo)} words that the "
                  f"server blocked. Waiting {COOLDOWN_BETWEEN_PASSES}s first... ===")
            await asyncio.sleep(COOLDOWN_BETWEEN_PASSES)
        created, skipped, failed = await one_pass(todo, total)
        total_created += created
        total_skipped += skipped
        if not failed:
            break
        todo = failed  # next pass retries only the words that failed

    # Remove empty tmp folders left in each lesson folder
    for tmp in OUTPUT_DIR.glob("*/tmp"):
        if tmp.is_dir() and not any(tmp.rglob("*")):
            tmp.rmdir()

    print(f"\nDone. created={total_created}, skipped={total_skipped}, failed={len(failed)}")
    print(f"Folder: {OUTPUT_DIR.resolve()}")
    if failed:
        nums = ", ".join(str(r["num"]) for r in failed)
        print(f"\nStill not built after {MAX_PASSES} passes ({len(failed)} words): {nums}")
        print("Run the same command again later to finish them (done files are skipped).")


def main() -> None:
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    last = int(sys.argv[2]) if len(sys.argv) > 2 else 10**9
    asyncio.run(main_async(first, last))


if __name__ == "__main__":
    main()
