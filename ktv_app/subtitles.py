import json
import math
import shutil
import unicodedata
from pathlib import Path

from .timeline import Timeline, Style
from .completion import remove_estimates
from .ruby import double_line_step, ruby_baseline, ruby_font_size, ruby_layout
from .singers import line_style


def clock(seconds, lrc=False):
    value = max(0, round(seconds * 100))
    h, rest = divmod(value, 360000)
    m, rest = divmod(rest, 6000)
    s, cs = divmod(rest, 100)
    return (
        f"{h * 60 + m:02d}:{s:02d}.{cs:02d}" if lrc else f"{h}:{m:02d}:{s:02d}.{cs:02d}"
    )


def ass_color(color):
    return "&H00" + color[5:7] + color[3:5] + color[1:3]


def escape(text):
    return (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\\", "＼")
        .replace("{", "｛")
        .replace("}", "｝")
        .replace("\n", "\\N")
    )


def lyric_fragments(line):
    """Assign the whitespace and punctuation before each unit to that unit."""
    pos = 0
    for unit in line.units:
        yield unit, line.text[pos : unit.source_end]
        pos = unit.source_end


def karaoke(line, event_start, style=None, event_end=None, warnings=None):
    style = style or Style()
    warnings = warnings if warnings is not None else []
    result, cursor = [], round(event_start * 100)
    limit = round(event_end * 100) if event_end is not None else 10**12

    def static(display):
        # Unknown words have zero duration and stay in the base colour throughout.
        return (
            "{\\k0\\1c"
            + ass_color(style.base)
            + "\\2c"
            + ass_color(style.base)
            + "}"
            + escape(display)
            + "{\\1c"
            + ass_color(style.highlight)
            + "\\2c"
            + ass_color(style.base)
            + "}"
        )

    for unit, display in lyric_fragments(line):
        if unit.start is None:
            result.append(static(display))
            continue
        a, b = round(unit.start * 100), round(unit.end * 100)
        a, b = max(cursor, a), min(limit, b)
        if a != round(unit.start * 100) or b != round(unit.end * 100):
            warnings.append(
                {
                    "line_id": line.id,
                    "unit_id": unit.id,
                    "reason": "显示时裁剪重叠或超出本行的边界；原时间轴保持不变",
                }
            )
        if b <= a:
            result.append(static(display))
            continue
        if a > cursor:
            # Zero-width karaoke syllable holds sweep through real inter-word pauses.
            result.append("{\\k" + str(a - cursor) + "}\u200b")
        result.append("{\\kf" + str(max(1, b - a)) + "}" + escape(display))
        cursor = b
    pos = line.units[-1].source_end if line.units else 0
    if pos < len(line.text):
        result.append("{\\kf0}" + escape(line.text[pos:]))
    return "".join(result)


def lyric_weight(text):
    return sum(char.isalnum() for char in unicodedata.normalize("NFKC", text))


def sweep_midpoint(line):
    """Time when half the lyric characters have swept, excluding inter-word pauses."""
    target = lyric_weight(line.text) / 2
    for unit in line.units:
        if unit.start is None:
            continue
        before = lyric_weight(line.text[: unit.source_start])
        weight = lyric_weight(line.text[unit.source_start : unit.source_end])
        if weight and before <= target <= before + weight:
            return unit.start + (unit.end - unit.start) * (target - before) / weight
    return (line.start + line.end) / 2


def display_windows(timeline, style):
    active = [
        line
        for line in timeline.lines
        if line.start is not None and line.units and line.display_kind != "review"
    ]
    midpoints = [sweep_midpoint(line) for line in active]
    result = {}
    if style.mode == "double":
        starts = []
        for j, line in enumerate(active):
            start = (
                max(0, active[0].start - style.lead)
                if j < 2
                else max(0, min(line.start, midpoints[j - 1]))
            )
            if j and line.start - active[j - 1].end > 4:
                start = max(start, line.start - 2)
            starts.append(start)
        for j, line in enumerate(active):
            end = (
                starts[j + 2]
                if j + 2 < len(active)
                else (
                    max(line.end, midpoints[j + 1])
                    if j + 1 < len(active)
                    else line.end + style.tail
                )
            )
            if j + 1 < len(active) and active[j + 1].start - line.end > 4:
                end = min(end, line.end + max(0.5, style.tail))
            if j + 2 < len(active) and active[j + 2].start - active[j + 1].end > 4:
                end = min(end, max(line.end, active[j + 1].end) + max(0.5, style.tail))
            result[line.id] = {
                "start": starts[j],
                "end": min(timeline.duration, end),
                "slot": j % 2,
                "sweep_start": line.start,
                "sweep_end": line.end,
                "midpoint": midpoints[j],
            }
    else:
        cursor = 0
        for j, line in enumerate(active):
            start = max(cursor, max(0, line.start - style.lead))
            end = min(
                timeline.duration,
                line.end + style.tail,
                active[j + 1].start if j + 1 < len(active) else timeline.duration,
            )
            result[line.id] = {
                "start": start,
                "end": end,
                "slot": 0,
                "sweep_start": line.start,
                "sweep_end": line.end,
                "midpoint": midpoints[j],
            }
            cursor = end
    for line in timeline.lines:
        if line.display_kind == "review" and line.start is not None and line.units:
            result[line.id] = {"start": line.start, "end": line.end, "slot": "review"}
    return result


def cue_dialogues(cue, style, layer, width, height):
    kind = cue["kind"]
    text = style.interlude_text if kind == "interlude" else cue["text"]
    if not (text and (kind == "interlude" or getattr(style, kind))):
        return []
    event = f"Dialogue: {layer},{clock(cue['start'])},{clock(cue['end'])},KTV,,0,0,0,,"
    center = width // 2
    y = round(max(48, height * style.position - style.size * 2.5))
    if kind == "count_in" and style.count_in_style == "lights":
        circle = "m 6 0 b 9 0 12 3 12 6 12 9 9 12 6 12 3 12 0 9 0 6 0 3 3 0 6 0"
        color = ass_color(style.highlight)
        dots = []
        fading = 3 - int(text)
        for index in range(3):
            alpha = "00" if index >= fading else "AA"
            tags = rf"\an7\pos({center - 28 + 22 * index},{y - 12})\p1\bord1\shad0\1c{color}\alpha&H{alpha}&"
            if index == fading:
                tags += r"\t(750,1000,\alpha&HAA&)"
            dots.append(event + "{" + tags + "}" + circle)
        return dots
    if kind == "title_card":
        tags = (
            rf"\an1\pos(64,{height - 70})\fad(220,260)\fs28\bord2\shad1\1c"
            + ass_color(style.base)
        )
    elif kind == "interlude":
        tags = (
            rf"\an2\pos({center},{y})\fad(220,260)\fs26\b0\bord2\shad1\1c"
            + ass_color(style.base)
        )
    else:
        tags = rf"\an2\pos({center},{y})\fs36\bord2\shad1"
    return [event + "{" + tags + "}" + escape(text)]


def subtitle_canvas(width, height):
    """Expand the 1280 × 720 design canvas to the output aspect ratio."""
    return max(1280, round(720 * width / height)), max(
        720, round(1280 * height / width)
    )


def subtitle_placement(style, slot, width=1280, height=720):
    """Place lyrics on the same design canvas as the live preview."""
    margin = 12 + style.outline + style.shadow
    if slot == "review":
        return width // 2, max(100, style.size + margin), 2, None
    double = style.mode == "double"
    x, anchor = width // 2, 2
    if double and style.double_layout == "staggered":
        x, anchor = (64, 1) if slot == 0 else (width - 64, 3)

    bottom = height * style.position
    step = double_line_step(style) if double else 0
    offset = 0
    if style.show_translation:
        offset = translation_size(style) + max(6, style.size * 0.13)
        if double:
            step += offset
    bottom = min(height - margin, max(bottom, step + offset + style.size + margin))
    y = round(bottom - (1 - slot) * step)
    return x, round(y - offset), anchor, y if offset else None


def translation_size(style, text=""):
    # Leave room for wide Latin capitals and full-width glyphs in long translations.
    width = sum(0.85 if char.isascii() else 1.1 for char in text)
    return max(9, min(math.floor(style.size * 0.56), math.floor(1152 / max(1, width))))


def lyric_fit_scale(text, size, spacing=0):
    # Conservative glyph widths keep one-line lyrics within the safe area.
    pixels = max(
        sum(0.85 if char.isascii() and char not in "MW@%" else 1.1 for char in row)
        * size
        + len(row) * spacing
        for row in text.split("\n")
    )
    return max(1, min(100, math.floor(1136 * 100 / max(1, pixels))))


def effect_tags(style):
    color = ass_color(style.effect_color)
    if style.subtitle_effect == "soft":
        return rf"\bord4\blur8\shad0\1c{color}\3c{color}\alpha&H48&"
    if style.subtitle_effect == "offset":
        return rf"\bord{style.outline + 1}\shad0\1c{color}\3c{color}"
    glow = style.subtitle_effect == "glow"
    border = style.outline + (4 if glow else 3)
    blur = 6 if glow else 0.35
    return rf"\bord{border}\blur{blur}\shad0\1c{color}\3c{color}"


def include_typeface(folder, font):
    families = {"Ma Shan Zheng": "MaShanZheng", "ZCOOL KuaiLe": "ZCOOLKuaiLe"}
    if font not in families:
        return
    source = Path(__file__).parent / "frontend" / "fonts"
    destination = folder / "fonts"
    destination.mkdir(exist_ok=True)
    family = families[font]
    shutil.copyfile(source / f"{family}-Regular.ttf", destination / f"{family}.ttf")
    shutil.copyfile(source / f"{family}-OFL.txt", folder / f"{family}-OFL.txt")


def write_bundle(
    timeline: Timeline,
    style: Style,
    folder,
    width=1280,
    height=720,
    *,
    cues=(),
    ruby=None,
):
    # Step 4 never creates or changes timestamps. Keep the saved revision in the bundle.
    source_timeline = timeline
    if not style.auto_complete:
        timeline = remove_estimates(timeline)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    width, height = subtitle_canvas(width, height)
    font = style.font.replace(",", " ").replace("\n", "").replace("\r", "")
    include_typeface(folder, font)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: KTV,{font},{style.size},{ass_color(style.highlight)},{ass_color(style.base)},{ass_color(style.outline_color)},&H80000000,{-1 if style.bold else 0},0,0,0,100,100,0,0,1,{style.outline},{style.shadow},2,30,30,35,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events, translations, lrc, unmatched, warnings = [], [], [], [], []
    ruby = ruby or {}
    ruby_events = []
    effects = []
    has_effect = style.subtitle_effect != "plain"
    windows = display_windows(timeline, style)
    for line in timeline.lines:
        missing = [u.model_dump() for u in line.units if u.start is None]
        if missing or not line.units:
            unmatched.append(
                {
                    "line_id": line.id,
                    "text": line.text,
                    "entire_line": line.start is None,
                    "units": missing,
                    "reason": "没有可靠时间；保留文字供校对，不推算演唱时间",
                }
            )
        if line.start is None or not line.units:
            continue
        review = line.display_kind == "review"
        window = windows[line.id]
        slot = window["slot"]
        start, end = window["start"], window["end"]
        if end <= start:
            # Retain text as a static review overlay, without retiming native units.
            warnings.append(
                {
                    "line_id": line.id,
                    "reason": "显示边界冲突，本行静态显示供复核；已保存时间戳不变",
                }
            )
            start, end, review = line.start, line.end, True
        if start > line.start + 0.01 or end < line.end - 0.01:
            warnings.append(
                {"line_id": line.id, "reason": "相邻行冲突，裁剪显示区间；可继续导出"}
            )
        x, y, anchor, translation_y = subtitle_placement(
            style, "review" if review else slot, width, height
        )
        sung = style if review else line_style(style, line.singer)
        content = (
            "{\\1c"
            + ass_color(style.base)
            + "\\2c"
            + ass_color(style.base)
            + "}"
            + escape("未定位 · " + line.text)
            if review
            else karaoke(line, start, sung, end, warnings)
        )
        interval = f"{clock(start)},{clock(end)},KTV,,0,0,0,,"
        typography = rf"\fsp{style.spacing}" if style.spacing else ""
        scale = lyric_fit_scale(
            "未定位 · " + line.text if review else line.text, style.size, style.spacing
        )
        if scale < 100:
            typography += rf"\fscx{scale}\fscy{scale}\bord{style.outline * scale / 100:.2f}\shad{style.shadow * scale / 100:.2f}"
        placement = rf"\an{anchor}\pos({x},{y})" + typography
        if sung.base != style.base or sung.highlight != style.highlight:
            placement += rf"\1c{ass_color(sung.highlight)}\2c{ass_color(sung.base)}"
        decorated = has_effect and not review
        event = f"Dialogue: {int(decorated)},{interval}"
        events.append(event + "{" + placement + "}" + content)
        if style.ruby_mode != "none" and not review and ruby.get(line.id):
            ruby_size = ruby_font_size(sung)
            ruby_y = round(ruby_baseline(sung, y, scale))
            for center_x, reading in ruby_layout(
                line.text, ruby[line.id], sung, x, anchor, width, scale
            ):
                tags = (
                    rf"\an2\pos({round(center_x)},{ruby_y})\fs{ruby_size}\b0"
                    rf"\bord{max(1, min(2, sung.outline))}\shad0"
                    rf"\1c{ass_color(sung.base)}\3c{ass_color(sung.outline_color)}"
                )
                if scale < 100:
                    tags += rf"\fscx{scale}\fscy{scale}"
                ruby_events.append(
                    f"Dialogue: 3,{interval}" + "{" + tags + "}" + escape(reading)
                )
        if decorated:
            # Keep the backing layer static. Only the crisp lyrics above it sweep.
            backing = placement
            if style.subtitle_effect == "offset":
                backing = rf"\an{anchor}\pos({x + 4},{y + 5})" + typography
            effects.append(
                f"Dialogue: 0,{interval}"
                + "{"
                + backing
                + effect_tags(style)
                + "}"
                + escape(line.text)
            )
        if translation_y is not None and line.translation:
            size = translation_size(sung, line.translation)
            tags = (
                rf"\an{anchor}\pos({x},{translation_y})\fs{size}\b0"
                rf"\bord{min(2, sung.outline)}\shad{min(1, sung.shadow)}\1c"
                + ass_color(sung.base)
            )
            translations.append(event + "{" + tags + "}" + escape(line.translation))
        words = "".join(
            f"<{clock(unit.start, True)}>{text}<{clock(unit.end, True)}>"
            if unit.start is not None
            else text
            for unit, text in lyric_fragments(line)
        )
        if line.units[-1].source_end < len(line.text):
            words += line.text[line.units[-1].source_end :]
        lrc.append(f"[{clock(line.start, True)}]{words}")
    cue_events = [
        event
        for cue in cues
        for event in cue_dialogues(cue, style, 1 + int(has_effect), width, height)
    ]
    (folder / "lyrics.ass").write_text(
        header
        + "\n".join(effects + events + translations + ruby_events + cue_events)
        + "\n",
        encoding="utf-8-sig",
    )
    (folder / "lyrics.lrc").write_text("\n".join(lrc) + "\n", encoding="utf-8")
    (folder / "timeline.json").write_text(
        source_timeline.model_dump_json(indent=2), encoding="utf-8"
    )
    (folder / "style.json").write_text(
        style.model_dump_json(indent=2), encoding="utf-8"
    )
    (folder / "lyrics.full.txt").write_text(
        "\n".join(l.text for l in timeline.lines) + "\n", encoding="utf-8"
    )
    (folder / "unmatched.json").write_text(
        json.dumps(unmatched, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (folder / "unmatched.txt").write_text(
        "\n".join(row["text"] for row in unmatched) + "\n", encoding="utf-8"
    )
    (folder / "display_plan.json").write_text(
        json.dumps(windows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report = {
        "policy": "saved_timestamps_rolling_estimates"
        if style.auto_complete
        else "saved_timestamps_hide_estimates",
        "double_line_turnover": "replace_previous_at_next_lyric_half_sweep"
        if style.mode == "double"
        else None,
        "timeline_revision": source_timeline.revision,
        "review_cards": sum(l.display_kind == "review" for l in timeline.lines),
        "auto_complete": style.auto_complete,
        "estimated_lines": sum(
            any(u.timing_source == "estimated" and u.start is not None for u in l.units)
            for l in timeline.lines
        ),
        "estimated_units": sum(
            u.timing_source == "estimated" and u.start is not None
            for l in timeline.lines
            for u in l.units
        ),
        "total_lines": len(timeline.lines),
        "rendered_lines": len(events),
        "translated_lines": len(translations),
        "cue_events": len(cue_events),
        "timed_units": sum(
            u.start is not None for l in timeline.lines for u in l.units
        ),
        "untimed_units": sum(u.start is None for l in timeline.lines for u in l.units),
        "unmatched_lines": len(unmatched),
        "warnings": warnings,
        "no_timed_subtitles": not bool(events),
        "note": (
            "使用第三步已保存的时间戳；估算字词也滚动，但不计入模型覆盖率。双行在下一句高亮过半时替换上一句。导出不执行补齐或对齐。"
            if style.auto_complete
            else "未匹配不会阻止输出；完全未定位的行不出现在视频中，部分未定位文字保持未唱颜色。原始时间轴与完整歌词均已保存。"
        ),
    }
    (folder / "export_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    estimated = [
        {
            "line_id": l.id,
            "text": l.text,
            "note": l.completion_note,
            "units": [
                u.model_dump()
                for u in l.units
                if u.timing_source == "estimated" and u.start is not None
            ],
        }
        for l in timeline.lines
        if any(u.timing_source == "estimated" and u.start is not None for u in l.units)
    ]
    (folder / "estimated.json").write_text(
        json.dumps(estimated, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return folder / "lyrics.ass"
