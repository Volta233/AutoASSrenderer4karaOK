"""Source lyric cleanup and conservative pronunciation normalization."""

import re
import unicodedata

# One-character Cyrillic/Latin lookalikes, restricted to mixed Latin words.
# Unicode confusables: https://www.unicode.org/Public/security/latest/confusables.txt
CYRILLIC_LOOKALIKES = dict(zip("аеорсхуіјѕАВСЕНКМОРТХІЈЅ", "aeopcxyijsABCEHKMOPTXIJS"))
MIXED_WORD = re.compile(r"[A-Za-z\u0400-\u052f]+")


def strip_lyric_timestamps(text):
    text = re.sub(r"\[\d+:\d+(?:[.,:]\d+)*\]", "", text)
    return re.sub(r"<\d+:\d+(?:[.,:]\d+)*>", "", text)


CREDIT_LINE = re.compile(
    r"^(作词|作詞|作曲|编曲|編曲|制作人|製作人|词|詞|曲|歌手|演唱|歌|Lyrics|Composer)\s*[:：]",
    re.I,
)
SPEAKER_PREFIX = re.compile(
    r"^(?:\[([^\[\]\n]{1,16})\]|([^\s:：]{1,16})\s*[:：])\s*(.+)$"
)
CHORUS_TAGS = {
    "合",
    "合唱",
    "全员",
    "齐唱",
    "众",
    "合唱团",
    "合声",
    "all",
    "chorus",
    "everyone",
}
GENERIC_SOLO_TAGS = {
    "男",
    "女",
    "男声",
    "女声",
    "男歌手",
    "女歌手",
    "m",
    "f",
    "male",
    "female",
}


def _clean_display(raw):
    display = strip_lyric_timestamps(raw)
    display = re.sub(
        r"\[(?:ar|ti|al|by|offset|length):[^\]]*\]", "", display, flags=re.I
    )
    return re.sub(
        r"\[(?:verse|chorus|intro|outro|bridge|instrumental|副歌|主歌|前奏|间奏)(?:\s+\d+)?\]",
        "",
        display,
        flags=re.I,
    ).strip()


def clean_lyric_text(text):
    """Discard source timing and metadata without sorting or expanding lines.

    Explicit repeated lines and non-timing brackets remain in source order.
    Pronunciation normalization is separate from the displayed lyric text.
    """
    lines = []
    for raw in text.replace("\r", "").split("\n"):
        display = _clean_display(raw)
        if not display or CREDIT_LINE.match(display):
            continue
        lines.append(display)
    return "\n".join(lines)


def _singer_tag_key(tag):
    return "".join(unicodedata.normalize("NFKC", tag).split()).casefold()


def resolve_singer_tag(tag, singers=None):
    """Map an LRC speaker tag to a credited singer, chorus, or unknown (None)."""
    key = _singer_tag_key(tag)
    if not key:
        return None
    names = [name for name in (singers or []) if name]
    for name in names:
        if _singer_tag_key(name) == key:
            return name
    if key in CHORUS_TAGS:
        return ""
    if len(names) == 2:
        if key in {"a", "1", "一", "甲"}:
            return names[0]
        if key in {"b", "2", "二", "乙"}:
            return names[1]
    if key in GENERIC_SOLO_TAGS:
        return ""
    return None


def split_speaker(display, singers=None):
    """Strip a recognised LRC singer prefix; leave ordinary colons untouched."""
    match = SPEAKER_PREFIX.match(display)
    if not match:
        return display, None
    tag = match.group(1) or match.group(2) or ""
    rest = match.group(3).strip()
    if not rest:
        return display, None
    singer = resolve_singer_tag(tag, singers)
    if singer is None:
        return display, None
    return rest, singer


def clean_lyric_entries(text, singers=None):
    """Clean lyric lines and extract optional per-line LRC singer tags."""
    entries = []
    for raw in text.replace("\r", "").split("\n"):
        display = _clean_display(raw)
        if not display or CREDIT_LINE.match(display):
            continue
        display, singer = split_speaker(display, singers)
        entries.append({"text": display, "singer": singer or ""})
    return entries


def repair_mixed_latin(text):
    changes = []

    def replace(match):
        word = match.group()
        latin_count = sum(c.isascii() and c.isalpha() for c in word)
        if not latin_count or latin_count < len(word) - latin_count:
            return word
        if not all(c.isascii() or c in CYRILLIC_LOOKALIKES for c in word):
            return word
        fixed = "".join(CYRILLIC_LOOKALIKES.get(c, c) for c in word)
        for i, (before, after) in enumerate(zip(word, fixed)):
            if before != after:
                changes.append(
                    {
                        "normalized_index": match.start() + i,
                        "original": before,
                        "replacement": after,
                        "codepoint": f"U+{ord(before):04X}",
                        "name": unicodedata.name(before),
                        "word": word,
                        "pronunciation_word": fixed,
                    }
                )
        return fixed

    return MIXED_WORD.sub(replace, text), changes


def normalize_lyrics(text):
    return repair_mixed_latin(unicodedata.normalize("NFKC", text))


def alignment_display_map(text):
    normalized, source_positions = [], []
    for index, char in enumerate(text):
        expanded = unicodedata.normalize("NFKC", char)
        normalized.extend(expanded)
        source_positions.extend([index] * len(expanded))
    repaired, _ = repair_mixed_latin("".join(normalized))
    chars, positions = [], []
    for char, index in zip(repaired, source_positions):
        for folded in char.casefold():
            if folded.isalnum():
                chars.append(folded)
                positions.append(index)
    return "".join(chars), positions
