from pathlib import Path
import json
import re
import unicodedata
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .media import even, run

# Bilibili labels an upload by the picture size it can decode, so a 480p export
# can only ever be published as 480p. Exports therefore never go below 720p on
# the short edge even when the source material is smaller.
MIN_SHORT_EDGE = 720

# Upload sites re-encode anything under their per-tier bitrate threshold, which
# costs a whole generation of quality. The floors sit a little above the common
# 720P (2000 kbps) and 1080P (3000 kbps) thresholds. Larger canvases get no floor:
# holding 4K at a compliant bitrate would inflate still exports into hundreds of
# megabytes, and real 4K material already exceeds those lines on its own.
BITRATE_TIERS = ((720, 2200), (1080, 3300))


class RenderOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width: int | None = Field(default=None, ge=160, le=7680)
    height: int | None = Field(default=None, ge=120, le=4320)
    crf: int = Field(default=20, ge=0, le=40)
    preset: str = Field(default="medium", pattern=r"^(ultrafast|fast|medium|slow)$")
    off_vocal: bool = False

    @model_validator(mode="after")
    def even_dimensions(self):
        if bool(self.width) != bool(self.height) or any(
            v is not None and v % 2 for v in (self.width, self.height)
        ):
            raise ValueError("分辨率宽高必须同时提供且为偶数")
        return self


def video_filename(song, artist, video):
    title = str(song or "").strip() or Path(video).stem or "歌曲"
    name = title + (" - " + str(artist).strip() if str(artist or "").strip() else "")
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = "".join(c for c in name if not unicodedata.category(c).startswith("C"))
    name = re.sub(r"\s+", " ", name).strip(" .")[:140].rstrip(" .") or "歌曲"
    return name + "_KTV.mp4"


def off_vocal_filename(name):
    """The accompaniment version of a rendered file, next to the original."""
    return Path(name).stem + "_伴奏.mp4"


def replace_audio(video, audio, target, settings):
    """Copy the finished video stream and swap in another audio track.

    Encoding the picture twice would risk a visible difference; copying the
    stream keeps subtitles, colour and timestamps bit-identical to the export.
    """
    target = Path(target)
    run(
        [
            settings.tool("ffmpeg"),
            "-nostdin",
            "-v",
            "warning",
            "-y",
            "-i",
            video,
            "-i",
            audio,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-map_metadata",
            "0",
            "-movflags",
            "+faststart",
            target,
        ],
        log=target.parent / "render_off_vocal.log",
    )
    return target


def source_size(info):
    """Picture size of the input, from media.json or a raw ffprobe result."""
    stream = next(
        (
            s
            for s in (info.get("raw") or {}).get("streams", [])
            if s.get("width") and not s.get("disposition", {}).get("attached_pic")
        ),
        {},
    )
    width = info.get("width") or stream.get("width")
    height = info.get("height") or stream.get("height")
    if not width or not height:
        return None, None
    rotation = next(
        (
            data["rotation"]
            for data in stream.get("side_data_list", [])
            if "rotation" in data
        ),
        0,
    )
    if abs(rotation) % 180 == 90:
        width, height = height, width
    return int(width), int(height)


def export_canvas(info, minimum=MIN_SHORT_EDGE):
    """Canvas that keeps the source picture but never drops below ``minimum``.

    Returns ``None`` when the source already reaches the floor, so a real 720p or
    1080p master is never downscaled or resampled. Below the floor the short edge
    is scaled up to the minimum, which keeps the aspect ratio and needs no
    padding or cropping; the stream copy used for the accompaniment version then
    carries the same canvas.
    """
    width, height = source_size(info)
    if not width or not height:
        return None
    short = min(width, height)
    if short >= minimum:
        return None
    factor = minimum / short
    return even(round(width * factor)), even(round(height * factor))


def render_size(info, options):
    """Final pixel dimensions, including source padding to even dimensions."""
    if options.width:
        return options.width, options.height
    scaled = export_canvas(info)
    if scaled:
        return scaled
    width, height = source_size(info)
    return (width + width % 2, height + height % 2) if width and height else (1280, 720)


def bitrate_floor(width, height):
    """Container bitrate in kbps that keeps the export in its quality tier."""
    if not width or not height:
        return None
    short = min(width, height)
    for edge, floor in BITRATE_TIERS:
        if short <= edge:
            return floor
    return None


def average_bitrate(path, settings):
    """Container bitrate of a finished file in kbps."""
    raw = json.loads(
        run(
            [
                settings.tool("ffprobe"),
                "-v",
                "error",
                "-show_format",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    fmt = raw.get("format", {})
    rate = fmt.get("bit_rate")
    if rate:
        return int(rate) // 1000
    seconds = float(fmt.get("duration") or 0)
    if not seconds:
        return None
    return round(Path(path).stat().st_size * 8 / seconds / 1000)


def encode_rate(options, bitrate=None):
    """Rate control: CRF by default, a guaranteed bitrate for the floor pass.

    A still picture has no detail left to spend bits on, so average-bitrate mode
    alone undershoots badly (a 217 kbps export asked for 3 Mbps). Filler units
    make x264 hold the requested rate instead of drifting below it.
    """
    if not bitrate:
        return ["-crf", str(options.crf)]
    return [
        "-b:v",
        f"{bitrate}k",
        "-minrate",
        f"{bitrate}k",
        "-maxrate",
        f"{bitrate}k",
        "-bufsize",
        f"{bitrate}k",
        "-x264-params",
        "filler=1",
    ]


def render(video, bundle, info, settings, options, output_name=None, event=None):
    folder = Path(bundle).resolve()
    target = folder / (output_name or video_filename("", "", video))
    if target.parent != folder or target.suffix.lower() != ".mp4":
        raise ValueError("成片文件名无效")
    width, height = options.width, options.height
    if not width:
        width, height = export_canvas(info) or (None, None)
    # The bitrate floor follows the size actually written: the scaled canvas, or
    # the source size when no scaling is needed.
    floor = bitrate_floor(*((width, height) if width else source_size(info)))
    cmd = [settings.tool("ffmpeg"), "-nostdin", "-v", "warning", "-y", "-i", video]
    geometry = []
    if width:
        geometry.append(
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos"
        )
        geometry.append(f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2")
        geometry.append("setsar=1")
    else:
        geometry.append("pad=ceil(iw/2)*2:ceil(ih/2)*2")
    # Geometry first: subtitles are then drawn at the final picture size, so an
    # upscaled export keeps crisp text instead of scaling burned-in pixels.
    subtitles = "subtitles=filename='lyrics.ass'"
    if (folder / "fonts").is_dir():
        subtitles += ":fontsdir=fonts"
    filters = geometry + [subtitles]
    cmd += [
        "-vf",
        ",".join(filters),
        "-map",
        "0:v:0",
        "-map",
        "0:a",
        "-map_metadata",
        "0",
    ]
    codecs = [
        s["codec_name"] for s in info["raw"]["streams"] if s["codec_type"] == "audio"
    ]
    for i, codec in enumerate(codecs):
        cmd += [
            f"-c:a:{i}",
            "copy" if codec in ("aac", "mp3", "ac3", "eac3", "alac") else "aac",
        ]

    def encode(bitrate=None):
        return cmd + [
            "-c:v",
            "libx264",
            *encode_rate(options, bitrate),
            "-preset",
            options.preset,
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            target,
        ]

    run(encode(), log=folder / "render.log", cwd=folder)
    measured = average_bitrate(target, settings) if floor else None
    if measured is not None and measured < floor:
        # Only static or very simple material falls this low, and it encodes
        # quickly, so a second pass costs little and guarantees the floor.
        run(encode(floor), log=folder / "render_bitrate.log", cwd=folder)
        if event:
            event(
                f"成片码率 {measured} kbps 低于当前分辨率的下限 {floor} kbps，"
                f"已按 {floor} kbps 重新编码以免被平台二压"
            )
    return target
