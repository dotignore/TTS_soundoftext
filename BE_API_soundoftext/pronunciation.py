"""
Pronunciation helpers for Russian (ё/й/stress) and German (umlauts/ß).
Used before Edge TTS so Dmitry/Killian read words correctly.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

OVERRIDES_FILE = Path(__file__).with_name("pronunciation_overrides.json")

# Combining acute accent (Unicode stress mark for Russian TTS)
STRESS = "\u0301"

# Common Russian words where е must be ё (lemma / surface forms)
YO_MAP = {
    "елка": "ёлка",
    "елки": "ёлки",
    "елку": "ёлку",
    "ещё": "ещё",
    "еще": "ещё",
    "всё": "всё",
    "все": "все",  # ambiguous — keep; override file can force
    "её": "её",
    "ее": "её",
    "нём": "нём",
    "нем": "нём",
    "всём": "всём",
    "приём": "приём",
    "прием": "приём",
    "самолёт": "самолёт",
    "самолет": "самолёт",
    "чёрный": "чёрный",
    "черный": "чёрный",
    "твёрдый": "твёрдый",
    "твердый": "твёрдый",
    "лёгкий": "лёгкий",
    "легкий": "лёгкий",
    "трёх": "трёх",
    "трех": "трёх",
    "четырёх": "четырёх",
    "четырех": "четырёх",
    "идёт": "идёт",
    "идет": "идёт",
    "даёт": "даёт",
    "дает": "даёт",
    "живёт": "живёт",
    "живет": "живёт",
    "пьёт": "пьёт",
    "пьет": "пьёт",
    "льёт": "льёт",
    "льет": "льёт",
    "орёл": "орёл",
    "орел": "орёл",
    "мёд": "мёд",
    "мед": "мёд",
    "лёд": "лёд",
    "лед": "лёд",
    "овёс": "овёс",
    "овес": "овёс",
    "рёв": "рёв",
    "рев": "рёв",
    "слёзы": "слёзы",
    "слезы": "слёзы",
    "тёплый": "тёплый",
    "теплый": "тёплый",
    "жёлтый": "жёлтый",
    "желтый": "жёлтый",
    "зелёный": "зелёный",
    "зеленый": "зелёный",
    "перец": "перец",
}

# Stress position: 0-based index of stressed vowel in the lowercased word (without stress marks)
# Expand via pronunciation_overrides.json as you find mistakes.
RU_STRESS = {
    "доставка": 4,      # доста́вка
    "поставка": 4,      # поста́вка
    "почта": 1,         # по́чта
    "письмо": 4,        # письмо́
    "упаковка": 4,      # упако́вка
    "пачка": 1,         # па́чка
    "пакет": 3,         # паке́т
    "доставлять": 7,    # доставля́ть
    "поставлять": 7,    # поставля́ть
    "оставить": 3,      # оста́вить
    "оставлять": 5,     # оставля́ть
    "уезжать": 4,       # уезжа́ть
    "покидать": 5,      # покида́ть
    "для": 1,           # для́ (weak) — usually unstressed; skip short
    "провинция": 5,     # прови́нция
    "провинциальный": 8,
    "отмена": 3,        # отме́на
    "билет": 3,         # биле́т
    "путешествие": 5,   # путеше́ствие
    "вместе": 1,        # вме́сте
    "новый": 1,         # но́вый
    "время": 1,         # вре́мя
    "час": 1,
    "минута": 3,        # мину́та
    "секунда": 3,       # секу́нда
}

# Explicit syllable split for FORCE stress (before, STRESSED, after).
# Dmitry ignores combining acute — we speak stressed syllable louder/slower.
RU_STRESS_PARTS: dict[str, tuple[str, str, str]] = {
    "доставка": ("до", "став", "ка"),
    "поставка": ("по", "став", "ка"),
    "почта": ("", "поч", "та"),
    "письмо": ("пись", "мо", ""),
    "упаковка": ("упа", "ков", "ка"),
    "пачка": ("", "пач", "ка"),
    "пакет": ("па", "кет", ""),
    "доставлять": ("доста", "вля", "ть"),
    "поставлять": ("поста", "вля", "ть"),
    "оставить": ("о", "ста", "вить"),
    "оставлять": ("оста", "вля", "ть"),
    "уезжать": ("уе", "зжа", "ть"),
    "провинция": ("про", "вин", "ция"),
    "отмена": ("от", "ме", "на"),
    "билет": ("би", "лет", ""),
    "минута": ("ми", "ну", "та"),
    "секунда": ("се", "кун", "да"),
    "время": ("", "вре", "мя"),
    "новый": ("", "но", "вый"),
    "вместе": ("", "вме", "сте"),
}

# German TTS pitfalls → preferred spoken form (alias for SSML / plain text)
DE_ALIAS = {
    "fuer": "für",
    "ueber": "über",
    "oesterreich": "österreich",
    "strasse": "straße",
    "gross": "groß",
}

VOWELS_RU = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")
VOWELS_DE = set("aeiouäöüAEIOUÄÖÜ")


def _load_overrides() -> dict:
    if not OVERRIDES_FILE.is_file():
        return {"ru": {}, "de": {}}
    data = json.loads(OVERRIDES_FILE.read_text(encoding="utf-8"))
    return {"ru": data.get("ru", {}), "de": data.get("de", {})}


def save_default_overrides() -> None:
    if OVERRIDES_FILE.is_file():
        return
    sample = {
        "_comment": "Manual pronunciation overrides. Key = original word/phrase, value = how TTS should speak it (with ё and stress ́ ).",
        "ru": {
            "еще": "ещё́",
            "ее": "её",
        },
        "de": {
            "verlassen fuer": "verlassen für",
        },
    }
    OVERRIDES_FILE.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")


def strip_stress(text: str) -> str:
    return text.replace(STRESS, "")


def has_latin_j_confusion(text: str) -> bool:
    """Detect Latin lookalikes that break Russian TTS (j vs й, e vs е)."""
    return bool(re.search(r"[a-zA-Z]", text)) and bool(re.search(r"[а-яА-ЯёЁйЙ]", text))


def fix_russian_yo(word: str) -> str:
    low = strip_stress(word).lower()
    if low in YO_MAP:
        fixed = YO_MAP[low]
        # preserve capitalization of first letter
        if word[:1].isupper():
            return fixed[:1].upper() + fixed[1:]
        return fixed
    return word


def apply_russian_stress(word: str) -> str:
    """Insert combining acute after stressed vowel if known and not already stressed."""
    if STRESS in word:
        return word
    clean = strip_stress(word)
    key = clean.lower()
    if key not in RU_STRESS:
        return word
    idx = RU_STRESS[key]
    # Find idx-th vowel (0-based among vowels) OR absolute char index?
    # We store absolute character index of the stressed vowel in lowercase word.
    if idx < 0 or idx >= len(clean):
        return word
    if clean[idx].lower() not in {c.lower() for c in VOWELS_RU}:
        # treat as vowel-order index
        vowels_pos = [i for i, ch in enumerate(clean) if ch in VOWELS_RU]
        if idx >= len(vowels_pos):
            return word
        idx = vowels_pos[idx]
    return clean[: idx + 1] + STRESS + clean[idx + 1 :]


def check_russian_pronunciation(text: str) -> list[str]:
    """Return human-readable warnings about possible pronunciation issues."""
    warnings: list[str] = []
    if "й" not in text.lower() and "й" in text:  # decomposed й
        warnings.append("found decomposed й — normalizing")
    if has_latin_j_confusion(text):
        warnings.append("mixed Latin/Cyrillic letters — may break TTS")
    for token in re.findall(r"[А-Яа-яЁёЙй]+", text):
        low = strip_stress(token).lower()
        if low in YO_MAP and YO_MAP[low] != low and "ё" not in token.lower():
            warnings.append(f"'{token}' should probably use ё → {YO_MAP[low]}")
        if low in RU_STRESS and STRESS not in token:
            warnings.append(f"'{token}' missing stress mark (will auto-add)")
        if "е" in low and low.endswith(("ет", "ёл", "ел")) and "ё" not in low:
            if low in YO_MAP:
                warnings.append(f"verb form '{token}' may need ё")
    return warnings


def normalize_russian(text: str) -> str:
    """Full Russian prep: NFC, overrides, ё, stress, keep й."""
    overrides = _load_overrides()["ru"]
    key = strip_stress(text).strip().lower()
    if key in overrides:
        return overrides[key]

    # Normalize Unicode (compose й from и + breve etc.)
    text = unicodedata.normalize("NFC", text)

    parts = re.split(r"(\s+|-)", text)
    out = []
    for part in parts:
        if not part or part.isspace() or part == "-":
            out.append(part)
            continue
        # only process cyrillic tokens
        if not re.search(r"[А-Яа-яЁёЙй]", part):
            out.append(part)
            continue
        w = fix_russian_yo(part)
        w = apply_russian_stress(w)
        out.append(w)
    return "".join(out)


def normalize_german(text: str) -> str:
    """German prep: NFC, common ASCII→umlaut, overrides."""
    overrides = _load_overrides()["de"]
    key = text.strip().lower()
    if key in overrides:
        return overrides[key]

    text = unicodedata.normalize("NFC", text)
    # Whole-phrase / word replacements
    low = text.lower()
    if low in DE_ALIAS:
        fixed = DE_ALIAS[low]
        return fixed if not text[:1].isupper() else fixed[:1].upper() + fixed[1:]

    # Token-wise fuer/ueber inside phrases
    def repl_token(tok: str) -> str:
        tlow = tok.lower()
        if tlow in DE_ALIAS:
            fixed = DE_ALIAS[tlow]
            return fixed if not tok[:1].isupper() else fixed[:1].upper() + fixed[1:]
        return tok

    tokens = re.findall(r"\w+|\W+", text, flags=re.UNICODE)
    return "".join(repl_token(t) if re.match(r"\w+", t, re.UNICODE) else t for t in tokens)


def check_german_pronunciation(text: str) -> list[str]:
    warnings: list[str] = []
    if re.search(r"\b(fuer|ueber|oesterreich|strasse)\b", text, re.I):
        warnings.append("ASCII umlaut form detected — will normalize to ä/ö/ü/ß")
    if "ß" in text or "ss" in text.lower():
        pass  # Killian handles both
    # Flag missing umlauts when source had combining quotes etc.
    if "¨" in text:
        warnings.append("stray diaeresis — check umlauts")
    return warnings


def stress_parts_for_word(word: str) -> tuple[str, str, str] | None:
    """Return (before, stressed, after) for forced TTS stress, or None."""
    key = strip_stress(fix_russian_yo(word)).lower()
    if key in RU_STRESS_PARTS:
        return RU_STRESS_PARTS[key]
    if key not in RU_STRESS:
        return None
    # Fallback: vowel + following consonants (keep 1 consonant for next onset)
    idx = RU_STRESS[key]
    clean = key
    vowels = [i for i, ch in enumerate(clean) if ch in VOWELS_RU]
    if idx not in vowels:
        return None
    vi = vowels.index(idx)
    start = 0 if vi == 0 else vowels[vi - 1] + 1
    if vi == len(vowels) - 1:
        end = len(clean)
    else:
        next_v = vowels[vi + 1]
        # leave one consonant (if any) as onset of next syllable
        gap = next_v - idx - 1  # consonants between vowels after stress vowel
        if gap <= 0:
            end = next_v
        elif gap == 1:
            end = next_v  # single consonant → next syllable onset
        else:
            end = next_v - 1  # keep last consonant for next onset
    return clean[:start], clean[start:end], clean[end:]


def prepare_for_tts(text: str, lang: str) -> tuple[str, list[str]]:
    """
    Return (speak_text, warnings).
    lang: 'ru' | 'de'
    """
    save_default_overrides()
    if lang == "ru":
        warns = check_russian_pronunciation(text)
        fixed = normalize_russian(text)
        if fixed != text:
            warns.append(f"RU normalized: {text!r} → {fixed!r}")
        return fixed, warns
    if lang == "de":
        warns = check_german_pronunciation(text)
        fixed = normalize_german(text)
        if fixed != text:
            warns.append(f"DE normalized: {text!r} → {fixed!r}")
        return fixed, warns
    return text, []
