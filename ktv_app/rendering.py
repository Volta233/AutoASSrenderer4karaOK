from pathlib import Path
import re
import unicodedata
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .media import even, run

# Bilibili labels an upload by the picture size it can decode, so a 480p export
# can only ever be published as 480p. Exports therefore never go below 720p on
# the short edge even when the source material is smaller.
MIN_SHORT_EDGE = 720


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
    width, height = info.get("width"), info.get("height")
    if width and height:
        return int(width), int(height)
    stream = next(
        (s for s in (info.get("raw") or {}).get("streams", []) if s.get("width")),
        None,
    )
    return (int(stream["width"]), int(stream["height"])) if stream else (None, None)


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


def render(video, bundle, info, settings, options, output_name=None):
    folder = Path(bundle).resolve()
    target = folder / (output_name or video_filename("", "", video))
    if target.parent != folder or target.suffix.lower() != ".mp4":
        raise ValueError("成片文件名无效")
    width, height = options.width, options.height
    if not width:
        width, height = export_canvas(info) or (None, None)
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
    filters = geometry + ["subtitles=filename='lyrics.ass'"]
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
    cmd += [
        "-c:v",
        "libx264",
        "-crf",
        str(options.crf),
        "-preset",
        options.preset,
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        target,
    ]
    run(cmd, log=folder / "render.log", cwd=folder)
    return target
