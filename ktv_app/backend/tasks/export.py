"""Render a saved timeline snapshot, record its artifacts and deliver the video."""

import shutil
import uuid
from pathlib import Path
from ...ruby import collect_ruby
from ...rendering import (
    MIN_SHORT_EDGE,
    RenderOptions,
    export_canvas,
    off_vocal_filename,
    render,
    render_size,
    replace_audio,
    source_size,
    video_filename,
)
from ...separation import instrumental_stem
from ...subtitles import write_bundle
from ...timeline import Line, Timeline, Style, quality
from ..storage import read_json, write_json
from .context import TaskContext


def unique_path(directory, name):
    """Keep earlier exports by numbering a repeated file name instead of overwriting."""
    target = Path(directory) / name
    index = 1
    while target.exists():
        index += 1
        target = Path(directory) / f"{Path(name).stem} ({index}){Path(name).suffix}"
    return target


def deliver(source, directory):
    """Copy the finished video into the configured download folder.

    Returns the saved path and an optional failure message. A completed render is
    never lost when the folder is unavailable: the copy inside the project folder
    stays, and the caller reports why the download failed.
    """
    try:
        Path(directory).mkdir(parents=True, exist_ok=True)
        target = unique_path(directory, Path(source).name)
        shutil.copyfile(source, target)
        return str(target), None
    except OSError as error:
        return None, f"未能保存到下载目录：{error}"


def export(context: TaskContext) -> None:
    projects = context.projects
    pid = context.pid
    payload = context.payload
    p = context.project
    folder = context.folder
    info = context.media

    if (folder / "timeline.json").exists():
        timeline = Timeline.model_validate(read_json(folder / "timeline.json"))
    else:
        lines = (
            [Line.model_validate(l) for l in read_json(folder / "lines.json")]
            if (folder / "lines.json").exists()
            else []
        )
        timeline = quality(
            Timeline(
                duration=info["duration"],
                origin=info["audio_offset"],
                lines=lines,
                diagnostics={
                    "warnings": ["尚无已定位歌词，仍输出原视频并保留完整歌词清单"]
                },
            )
        )
    options = RenderOptions.model_validate(payload)
    p["style"] = (
        Style.model_validate(p["style"])
        .model_copy(update={"auto_complete": True, "lead": 0})
        .model_dump()
    )
    projects.update(pid, style=p["style"])
    projects.event(
        pid,
        "render",
        "烧录动态字幕并封装原始音轨",
    )
    if not options.width:
        canvas = export_canvas(info)
        if canvas:
            width, height = source_size(info)
            projects.event(
                pid,
                "render",
                f"源片 {width}×{height} 低于 {MIN_SHORT_EDGE}P，成片按 "
                f"{canvas[0]}×{canvas[1]} 输出，避免投稿被识别成低清晰度",
            )
    bundle = folder / "renders" / f"r{timeline.revision}_{uuid.uuid4().hex[:8]}"
    style = Style.model_validate(p["style"])
    rubies = (
        collect_ruby(
            timeline.lines, projects.settings, folder, style.ruby_mode
        )
        if style.ruby_mode != "none"
        else {}
    )
    bundle_options = {"cues": p.get("render_cues", ())}
    if rubies:
        bundle_options["ruby"] = rubies
    write_bundle(
        timeline,
        style,
        bundle,
        *render_size(info, options),
        **bundle_options,
    )
    export_report = read_json(bundle / "export_report.json")
    for name in (
        "lyrics.original.txt",
        "lyrics.txt",
        "lyrics.source.json",
        "media.json",
        "candidates.json",
    ):
        if (folder / name).exists():
            shutil.copyfile(folder / name, bundle / name)
    if (folder / "alignment").exists():
        shutil.copytree(folder / "alignment", bundle / "alignment")
    # Export contains settings but never API credentials.
    write_json(
        bundle / "project.json",
        {
            k: v
            for k, v in p.items()
            if k
            not in (
                "candidates",
                "timeline",
                "events",
                "lyrics",
                "workflow",
                "render_cues",
            )
        },
    )
    target = render(
        p["video"],
        bundle,
        info,
        projects.settings,
        options,
        output_name=video_filename(
            p["song"], p["artist"], p.get("video_name") or p["video"]
        ),
        event=lambda message: projects.event(pid, "render", message),
    )
    accompaniment, accompaniment_error = None, None
    if options.off_vocal:
        try:
            accompaniment = replace_audio(
                target,
                instrumental_stem(
                    folder,
                    projects.settings,
                    lambda message: projects.event(pid, "render", message),
                ),
                bundle / off_vocal_filename(target.name),
                projects.settings,
            )
        except (OSError, RuntimeError, ValueError) as error:
            accompaniment_error = f"伴奏版未生成：{error}"[:400]
    download = projects.preferences.download_dir()
    saved, save_error = deliver(target, download) if download else (None, None)
    accompaniment_saved, accompaniment_save_error = (
        deliver(accompaniment, download)
        if accompaniment is not None and download
        else (None, None)
    )
    current = projects.get(pid)
    current["artifacts"].append(
        {
            "kind": "export",
            "path": target.relative_to(folder).as_posix(),
            "bundle": bundle.relative_to(folder).as_posix(),
            "revision": timeline.revision,
            "saved": saved,
            "save_error": save_error,
            "off_vocal": (
                {
                    "path": accompaniment.relative_to(folder).as_posix(),
                    "saved": accompaniment_saved,
                    "save_error": accompaniment_save_error,
                }
                if accompaniment is not None
                else None
            ),
            "off_vocal_error": accompaniment_error,
            "report": export_report,
        }
    )
    projects.update(pid, artifacts=current["artifacts"])
    message = (
        "MP4、字幕、完整歌词和未匹配清单已导出"
        + f"；显示 {export_report['rendered_lines']}/{export_report['total_lines']} 行，未匹配不阻止输出"
    )
    if accompaniment_saved:
        message += f"；伴奏版已保存到 {accompaniment_saved}"
    elif accompaniment is not None:
        message += "；伴奏版已渲染，保存在项目文件夹"
    if accompaniment_error:
        message += f"；{accompaniment_error}"
    if saved:
        message += f"；成片已保存到 {saved}"
    elif save_error:
        message += f"；{save_error}"
    projects.event(pid, "ready", message)
