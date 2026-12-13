"""Time the optional title and countdown overlays from saved lyric onset data."""

COUNT_IN_SECONDS = 3
INTERLUDE_GAP = 6


def render_cues(timeline, song="", artist=""):
    rows = sorted(
        (
            line
            for line in timeline.get("lines", ())
            if line.get("display_kind", "karaoke") == "karaoke"
            and line.get("start") is not None
            and line.get("end") is not None
            and line.get("units")
        ),
        key=lambda line: line["start"],
    )
    if not rows:
        return []

    title_end = min(4.0, round(rows[0]["start"], 2))
    title = " · ".join(
        " ".join(value.split()) for value in (song, artist) if value and value.strip()
    )
    cues = []
    if title and title_end >= 1:
        text = title if len(title) <= 36 else title[:35] + "…"
        cues.append(dict(kind="title_card", start=0, end=title_end, text=text))

    last_end = None
    for line in rows:
        onset = round(line["start"], 2)
        gap = onset if last_end is None else round(onset - last_end, 2)
        if gap >= (COUNT_IN_SECONDS if last_end is None else INTERLUDE_GAP) and any(
            unit.get("start") is not None
            and abs(unit["start"] - onset) < 0.02
            and unit.get("timing_source", "model") in {"model", "manual"}
            for unit in line["units"]
        ):
            if last_end is not None:
                cues.append(
                    dict(
                        kind="interlude",
                        start=round(max(last_end + 0.5, onset - INTERLUDE_GAP), 2),
                        end=round(onset - COUNT_IN_SECONDS - 0.15, 2),
                    )
                )
            for seconds in range(COUNT_IN_SECONDS, 0, -1):
                cues.append(
                    dict(
                        kind="count_in",
                        start=round(onset - seconds, 2),
                        end=round(onset - seconds + 1, 2),
                        text=str(seconds),
                    )
                )
        last_end = max(last_end or 0, line["end"])
    return cues
