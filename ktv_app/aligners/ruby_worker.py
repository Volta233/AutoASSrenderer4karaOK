"""Convert Japanese spelling to dictionary readings after independent ASR.

For each input text, emit kanji runs with their kana reading so the backend
can turn them into romaji annotations for Japanese lyric subtitles.
"""

import json
from pathlib import Path
import re
import sys

KANJI = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def kana_only(text):
    return re.sub(r"[^ぁ-ゖー]", "", to_hiragana(text))


def to_hiragana(text):
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in text)


def kanji_runs(surface):
    runs = []
    index = 0
    while index < len(surface):
        if not KANJI.match(surface[index]):
            index += 1
            continue
        end = index + 1
        while end < len(surface) and KANJI.match(surface[end]):
            end += 1
        runs.append((index, end))
        index = end
    return runs


def align_reading(surface, reading):
    """Map a token's kana reading back onto its kanji runs.

    Prefix/suffix and inflected kana identify where each kanji run ends in the
    reading, e.g. 食べる / タベル -> 食 = タ and 今日 / キョウ -> 今日 = キョウ.
    """
    read = to_hiragana(reading)
    runs = kanji_runs(surface)
    if not runs:
        return []
    result = []
    cursor = 0
    previous_end = 0
    for position, (start, end) in enumerate(runs):
        prefix = kana_only(surface[previous_end:start])
        if prefix:
            if read.startswith(prefix, cursor):
                cursor += len(prefix)
            else:
                found = read.find(prefix, cursor)
                if found != -1:
                    cursor = found + len(prefix)
        if position + 1 < len(runs):
            next_start = runs[position + 1][0]
            between = kana_only(surface[end:next_start])
            if between:
                found = read.find(between, cursor)
                if found == -1:
                    # Unknown inflection: keep the remaining reading ratio by
                    # kanji length so later runs still receive something.
                    remaining_surface = surface[start : runs[-1][1]]
                    kanji_count = sum(bool(KANJI.match(c)) for c in remaining_surface)
                    share = max(
                        1,
                        round(
                            (len(read) - cursor) * (end - start) / max(1, kanji_count)
                        ),
                    )
                    segment = read[cursor : cursor + share]
                    cursor += len(segment)
                else:
                    segment = read[cursor:found]
                    cursor = found + len(between)
            else:
                segment = read[cursor:]
                cursor = len(read)
            previous_end = next_start
        else:
            suffix = kana_only(surface[end:])
            stop = len(read)
            if suffix:
                if read.endswith(suffix) and len(read) - len(suffix) >= cursor:
                    stop = len(read) - len(suffix)
                else:
                    found = read.find(suffix, cursor)
                    if found != -1:
                        stop = found
            segment = read[cursor:stop]
            cursor = len(read)
            previous_end = end
        if segment:
            result.append(
                {
                    "start": start,
                    "end": end,
                    "text": surface[start:end],
                    "kana": segment,
                }
            )
    return result


def fallback_segments(tagger, surface):
    """Guess readings for OOV kanji using a temporary inflected form."""
    if len(surface) > 4 or not KANJI.search(surface):
        return []
    for suffix in ("れる", "る", "う", "く", "む", "す", "ない", "い"):
        candidate = surface + suffix
        try:
            words = list(tagger(candidate))
        except RuntimeError:
            continue
        reading = getattr(words[0].feature, "kana", None) if len(words) == 1 else None
        if len(words) == 1 and words[0].surface == candidate and reading:
            kept = []
            for item in align_reading(candidate, reading):
                if item["start"] >= len(surface):
                    continue
                item = dict(item)
                item["end"] = min(item["end"], len(surface))
                item["text"] = surface[item["start"] : item["end"]]
                if item["end"] > item["start"] and item["kana"]:
                    kept.append(item)
            if kept:
                return kept
    return []


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    result = {"lines": {}, "available": False}
    try:
        import fugashi

        dictionary = Path(request["dictionary"])
        tagger = fugashi.Tagger(
            f'-r "{(dictionary / "mecabrc").as_posix()}" -d "{dictionary.as_posix()}"'
        )
        for text in request["texts"]:
            offset = 0
            segments = []
            for word in tagger(text):
                surface = word.surface
                position = text.find(surface, offset)
                if position == -1:
                    position = offset
                reading = word.feature.kana or word.feature.pron
                if reading and KANJI.search(surface):
                    items = align_reading(surface, reading)
                elif KANJI.search(surface):
                    items = fallback_segments(tagger, surface)
                else:
                    items = []
                for item in items:
                    item["start"] += position
                    item["end"] += position
                    segments.append(item)
                offset = position + len(surface)
            result["lines"][text] = segments
        result["available"] = True
    except (ImportError, RuntimeError, AttributeError, ValueError) as error:
        result["error"] = str(error)[:600]
    Path(request["output"]).write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
