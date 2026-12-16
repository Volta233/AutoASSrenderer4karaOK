"""Optional kana or romaji annotations above kanji in Japanese lyrics.

Readings come from the UniDic dictionary owned by the TIFA environment; the
raw kana result is cached per project so previews and exports agree, and can
be rendered as hiragana furigana or ASCII romaji.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

RUBY_VERSION = 3
KANJI = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

_ROMAJI = {
    "あ": "a",
    "い": "i",
    "う": "u",
    "え": "e",
    "お": "o",
    "か": "ka",
    "き": "ki",
    "く": "ku",
    "け": "ke",
    "こ": "ko",
    "さ": "sa",
    "し": "shi",
    "す": "su",
    "せ": "se",
    "そ": "so",
    "た": "ta",
    "ち": "chi",
    "つ": "tsu",
    "て": "te",
    "と": "to",
    "な": "na",
    "に": "ni",
    "ぬ": "nu",
    "ね": "ne",
    "の": "no",
    "は": "ha",
    "ひ": "hi",
    "ふ": "fu",
    "へ": "he",
    "ほ": "ho",
    "ま": "ma",
    "み": "mi",
    "む": "mu",
    "め": "me",
    "も": "mo",
    "や": "ya",
    "ゆ": "yu",
    "よ": "yo",
    "ら": "ra",
    "り": "ri",
    "る": "ru",
    "れ": "re",
    "ろ": "ro",
    "わ": "wa",
    "を": "o",
    "ん": "n",
    "が": "ga",
    "ぎ": "gi",
    "ぐ": "gu",
    "げ": "ge",
    "ご": "go",
    "ざ": "za",
    "じ": "ji",
    "ず": "zu",
    "ぜ": "ze",
    "ぞ": "zo",
    "だ": "da",
    "ぢ": "ji",
    "づ": "zu",
    "で": "de",
    "ど": "do",
    "ば": "ba",
    "び": "bi",
    "ぶ": "bu",
    "べ": "be",
    "ぼ": "bo",
    "ぱ": "pa",
    "ぴ": "pi",
    "ぷ": "pu",
    "ぺ": "pe",
    "ぽ": "po",
    "ゔ": "vu",
    "ゐ": "wi",
    "ゑ": "we",
    "ぁ": "a",
    "ぃ": "i",
    "ぅ": "u",
    "ぇ": "e",
    "ぉ": "o",
    "ゃ": "ya",
    "ゅ": "yu",
    "ょ": "yo",
    "ゎ": "wa",
    "ゕ": "ka",
    "ゖ": "ke",
    "きゃ": "kya",
    "きゅ": "kyu",
    "きょ": "kyo",
    "しゃ": "sha",
    "しゅ": "shu",
    "しょ": "sho",
    "ちゃ": "cha",
    "ちゅ": "chu",
    "ちょ": "cho",
    "にゃ": "nya",
    "にゅ": "nyu",
    "にょ": "nyo",
    "ひゃ": "hya",
    "ひゅ": "hyu",
    "ひょ": "hyo",
    "みゃ": "mya",
    "みゅ": "myu",
    "みょ": "myo",
    "りゃ": "rya",
    "りゅ": "ryu",
    "りょ": "ryo",
    "ぎゃ": "gya",
    "ぎゅ": "gyu",
    "ぎょ": "gyo",
    "じゃ": "ja",
    "じゅ": "ju",
    "じょ": "jo",
    "びゃ": "bya",
    "びゅ": "byu",
    "びょ": "byo",
    "ぴゃ": "pya",
    "ぴゅ": "pyu",
    "ぴょ": "pyo",
    "ふぁ": "fa",
    "ふぃ": "fi",
    "ふぇ": "fe",
    "ふぉ": "fo",
    "てぃ": "ti",
    "てゅ": "tyu",
    "でぃ": "di",
    "でゅ": "dyu",
    "とぅ": "tu",
    "どぅ": "du",
    "うぃ": "wi",
    "うぇ": "we",
    "うぉ": "wo",
    "ゔぁ": "va",
    "ゔぃ": "vi",
    "ゔぇ": "ve",
    "ゔぉ": "vo",
    "しぇ": "she",
    "じぇ": "je",
    "ちぇ": "che",
    "つぁ": "tsa",
    "つぃ": "tsi",
    "つぇ": "tse",
    "つぉ": "tso",
    "くぁ": "kwa",
    "くぃ": "kwi",
    "くぇ": "kwe",
    "くぉ": "kwo",
    "ぐぁ": "gwa",
    "ぐぃ": "gwi",
    "ぐぇ": "gwe",
    "ぐぉ": "gwo",
    "すぃ": "si",
    "ずぃ": "zi",
}

_SOKUON = object()
_LONG = object()


def _to_hiragana(text):
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in text)


def kana_to_romaji(text):
    """Hepburn-style ASCII romaji for kana (long vowels stay as letters)."""
    source = _to_hiragana(text)
    tokens = []
    index = 0
    while index < len(source):
        char = source[index]
        if char == "っ":
            tokens.append(_SOKUON)
            index += 1
            continue
        if char == "ー":
            tokens.append(_LONG)
            index += 1
            continue
        if char.isspace():
            index += 1
            continue
        pair = source[index : index + 2]
        if pair in _ROMAJI:
            tokens.append(_ROMAJI[pair])
            index += 2
            continue
        value = _ROMAJI.get(char)
        if value:
            tokens.append(value)
            index += 1
            continue
        if char.isascii() and char.isalnum():
            tokens.append(char)
        index += 1
    result = []
    last_vowel = ""
    pending_sokuon = False
    for token in tokens:
        if token is _SOKUON:
            pending_sokuon = True
            continue
        if token is _LONG:
            if last_vowel:
                result.append(last_vowel)
            continue
        if pending_sokuon:
            pending_sokuon = False
            if token.startswith("ch"):
                result.append("t")
            elif token and token[0] not in "aiueo":
                result.append(token[0])
            else:
                result.append("tsu")
        result.append(token)
        for char in reversed(token):
            if char in "aiueo":
                last_vowel = char
                break
    return "".join(result)


def ruby_texts(lines):
    """Japanese lines that contain kanji and therefore need annotations."""
    texts = []
    for line in lines:
        text = (
            line.get("text", "")
            if isinstance(line, dict)
            else getattr(line, "text", "")
        )
        language = (
            line.get("language", "")
            if isinstance(line, dict)
            else getattr(line, "language", "")
        )
        if language == "ja" and text and KANJI.search(text) and text not in texts:
            texts.append(text)
    return texts


def build_ruby(raw, mode="romaji"):
    """Convert worker kana readings into annotation segments keyed by text."""
    result = {}
    for text, segments in (raw or {}).items():
        annotations = []
        for item in segments:
            kana = item.get("kana", "")
            if mode == "kana":
                reading = kana
            elif mode == "romaji":
                reading = kana_to_romaji(kana)
            else:
                reading = ""
            if not reading:
                continue
            annotations.append(
                {
                    "start": int(item["start"]),
                    "end": int(item["end"]),
                    "text": item.get("text", ""),
                    "reading": reading,
                }
            )
        result[text] = annotations
    return result


def _run_worker(texts, settings, folder):
    tifa_python = Path(settings.tifa_python)
    dictionary = settings.tifa_model.parents[1] / "resources/UniDic/unidic"
    if not tifa_python.is_file() or not (dictionary / "mecabrc").is_file():
        return {}
    request = folder / "ruby_request.json"
    output = folder / "ruby_result.json"
    request.write_text(
        json.dumps(
            {
                "texts": texts,
                "dictionary": str(dictionary.resolve()),
                "output": str(output.resolve()),
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    try:
        completed = subprocess.run(
            [
                str(tifa_python),
                str(Path(__file__).with_name("aligners") / "ruby_worker.py"),
                str(request),
            ],
            capture_output=True,
            timeout=60,
        )
        if completed.returncode or not output.exists():
            return {}
        payload = json.loads(output.read_text(encoding="utf-8"))
        if not payload.get("available"):
            return {}
        return payload.get("lines") or {}
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {}


def collect_ruby(lines, settings, folder, mode="romaji"):
    """Annotation segments for each Japanese line, cached in the project folder."""
    if mode not in ("kana", "romaji"):
        return {}
    texts = ruby_texts(lines)
    if not texts:
        return {}
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    signature = hashlib.sha256(
        json.dumps([RUBY_VERSION, texts], ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    cache = folder / "ruby.json"
    try:
        stored = json.loads(cache.read_text(encoding="utf-8"))
        if stored.get("signature") == signature:
            raw = stored.get("raw") or {}
        else:
            stored = {}
    except (OSError, ValueError):
        stored = {}
    if stored.get("signature") != signature:
        raw = _run_worker(texts, settings, folder)
        if not raw:
            return {}
        cache.write_text(
            json.dumps(
                {"signature": signature, "raw": raw}, ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )
    annotated = build_ruby(raw, mode)
    result = {}
    for line in lines:
        if isinstance(line, dict):
            line_id, text = line.get("id"), line.get("text", "")
        else:
            line_id, text = getattr(line, "id", ""), getattr(line, "text", "")
        segments = annotated.get(text)
        if line_id and segments:
            result[line_id] = segments
    return result


def ruby_gap(style):
    return max(2, style.size * 0.06)


def ruby_font_size(style):
    return max(8, int(style.ruby_size))


def ruby_baseline(style, baseline, scale=100.0):
    """Annotation baseline above the main lyric baseline on the design canvas."""
    return baseline - (style.size + ruby_gap(style)) * scale / 100


def double_line_step(style):
    """Baseline gap in double-line mode, leaving room for the annotation row."""
    base = style.size * 1.4
    if style.ruby_mode == "none":
        return base
    return max(
        base,
        style.size + ruby_font_size(style) + ruby_gap(style) + style.size * 0.15,
    )


def char_advance(char):
    """Approximate advance in em for ASS positioning in typical CJK fonts."""
    if char == " ":
        return 0.30
    if char.isascii():
        return 0.55
    return 1.0


def ruby_layout(text, segments, style, x, anchor, width, scale=100.0):
    """Compute (center_x, reading) for each annotation as libass will draw it."""
    if not segments:
        return []

    def width_of(value):
        return sum(char_advance(char) * style.size + style.spacing for char in value)

    total = width_of(text)
    left = x if anchor == 1 else x - total if anchor == 3 else x - total / 2
    result = []
    for segment in segments:
        start, end = segment.get("start", -1), segment.get("end", -1)
        reading = segment.get("reading", "")
        if not reading or start < 0 or end > len(text) or end <= start:
            continue
        if segment.get("text") and text[start:end] != segment["text"]:
            continue
        before = width_of(text[:start])
        span = width_of(text[start:end])
        result.append((left + (before + span / 2) * (scale / 100), reading))
    return result


__all__ = [
    "build_ruby",
    "char_advance",
    "collect_ruby",
    "double_line_step",
    "kana_to_romaji",
    "ruby_baseline",
    "ruby_font_size",
    "ruby_gap",
    "ruby_layout",
    "ruby_texts",
]
