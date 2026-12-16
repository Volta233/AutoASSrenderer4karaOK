"""Multi-singer credits, preset merging and per-line colour resolution."""

import re
import unicodedata

from .timeline import SingerStyle, Style

SINGER_SPLIT = re.compile(
    r"\s*(?:、|，|,|/|／|&|＆|;|；|\||×|\s+(?:feat\.?|ft\.?)\s+)\s*", re.I
)


def singer_key(name):
    """Case/width/space-insensitive key used to match credits and LRC tags."""
    return "".join(unicodedata.normalize("NFKC", name or "").split()).casefold()


def split_singers(artist):
    """Split an artist credit into distinct singer names, preserving order."""
    names = []
    seen = set()
    for part in SINGER_SPLIT.split(artist or ""):
        name = " ".join(part.split())
        key = singer_key(name)
        if name and key not in seen:
            seen.add(key)
            names.append(name)
    return names


def normalize_style_singers(style, artist):
    """Keep one preset per credited singer; single-singer projects have none.

    Existing colours survive artist edits by name, and new singers inherit the
    main style's base/highlight colours until the user customises them.
    """
    names = split_singers(artist)
    if len(names) < 2:
        return style if not style.singers else style.model_copy(update={"singers": []})
    existing = {singer_key(preset.name): preset for preset in style.singers}
    presets = [
        existing.get(singer_key(name))
        or SingerStyle(name=name, base=style.base, highlight=style.highlight)
        for name in names
    ]
    return style.model_copy(update={"singers": presets})


def line_style(style, singer):
    """Resolve the colour preset for a lyric line assigned to ``singer``."""
    if not singer or not style.singers:
        return style
    key = singer_key(singer)
    for preset in style.singers:
        if singer_key(preset.name) == key:
            if preset.base == style.base and preset.highlight == style.highlight:
                return style
            return style.model_copy(
                update={"base": preset.base, "highlight": preset.highlight}
            )
    return style


__all__ = [
    "SingerStyle",
    "Style",
    "line_style",
    "normalize_style_singers",
    "singer_key",
    "split_singers",
]
