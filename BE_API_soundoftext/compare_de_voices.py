"""Generate the same German words with several voices for A/B listening."""
import asyncio
import re
import time
from pathlib import Path

import edge_tts
import requests

WORDS = Path("input.txt").read_text(encoding="utf-8").splitlines()
WORDS = [w.strip() for w in WORDS if w.strip()]

OUT = Path("dwld") / "voice_compare"
OUT.mkdir(parents=True, exist_ok=True)

# Microsoft Edge neural German voices (free via edge-tts)
EDGE_VOICES = [
    "de-DE-KatjaNeural",                   # female DE
    "de-DE-ConradNeural",                  # male DE
    "de-DE-AmalaNeural",                   # female DE
    "de-DE-KillianNeural",                 # male DE
    "de-DE-SeraphinaMultilingualNeural",   # female DE multilingual
    "de-DE-FlorianMultilingualNeural",     # male DE multilingual
    "de-AT-IngridNeural",                  # Austrian female
    "de-AT-JonasNeural",                   # Austrian male
    "de-CH-LeniNeural",                    # Swiss female
    "de-CH-JanNeural",                     # Swiss male
]

# Sound of Text / Google Translate voice (what main.py uses)
SOT_VOICE = "de-DE"


def safe_name(text: str) -> str:
    s = text.strip().lower()
    s = re.sub(r"[\\/:*?\"<>|]", "-", s)
    return s


def fetch_soundoftext(word: str) -> bytes:
    post = requests.post(
        "https://api.soundoftext.com/sounds",
        json={"engine": "Google", "data": {"text": word, "voice": SOT_VOICE}},
        headers={"Content-Type": "application/json"},
        timeout=30,
    )
    post.raise_for_status()
    sound_id = post.json()["id"]
    for _ in range(30):
        get = requests.get(f"https://api.soundoftext.com/sounds/{sound_id}", timeout=30)
        body = get.json()
        if body.get("status") == "Done":
            return requests.get(body["location"], timeout=30).content
        if body.get("status") == "Error":
            raise RuntimeError(body.get("message"))
        time.sleep(0.4)
    raise TimeoutError(word)


async def save_edge(word: str, voice: str, path: Path) -> None:
    communicate = edge_tts.Communicate(word, voice)
    await communicate.save(str(path))


async def main() -> None:
    print(f"Words: {WORDS}")
    print(f"Output: {OUT.resolve()}\n")

    # Sound of Text (Google) samples
    for word in WORDS:
        name = safe_name(word)
        path = OUT / f"{name}__google-de-DE.mp3"
        if path.exists() and path.stat().st_size > 0:
            print(f"SKIP {path.name}")
            continue
        print(f"Google/SoT: {word}")
        path.write_bytes(fetch_soundoftext(word))
        print(f"  -> {path.name}")

    # Edge neural voices
    for voice in EDGE_VOICES:
        short = voice.replace("de-", "").replace("Neural", "")
        for word in WORDS:
            name = safe_name(word)
            path = OUT / f"{name}__{short}.mp3"
            if path.exists() and path.stat().st_size > 0:
                print(f"SKIP {path.name}")
                continue
            print(f"{voice}: {word}")
            await save_edge(word, voice, path)
            print(f"  -> {path.name}")

    print("\nDone. Listen files in dwld/voice_compare/")
    print("Pick the voice short-name you like best (e.g. DE-Katja, DE-Conrad, AT-Ingrid).")


if __name__ == "__main__":
    asyncio.run(main())
