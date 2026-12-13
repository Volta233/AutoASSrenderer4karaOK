from types import SimpleNamespace

import pytest

from ktv_app.rendering import (
    RenderOptions,
    export_canvas,
    render,
    render_size,
    source_size,
)


@pytest.mark.parametrize(
    "size,expected",
    [
        ((854, 480), (1280, 720)),
        ((640, 480), (960, 720)),
        ((480, 854), (720, 1280)),
        ((1280, 720), None),
        ((1920, 1080), None),
        ((720, 1280), None),
        ((3840, 2160), None),
    ],
)
def test_export_never_falls_below_720p_but_never_shrinks_a_bigger_master(
    size, expected
):
    width, height = size
    assert export_canvas({"width": width, "height": height}) == expected


def test_unknown_size_keeps_the_old_follow_the_source_behaviour():
    assert export_canvas({}) is None
    assert export_canvas({"raw": {"streams": []}}) is None


def test_size_falls_back_to_the_raw_probe_stream():
    info = {"raw": {"streams": [{"codec_type": "audio", "codec_name": "aac"}]}}
    assert source_size(info) == (None, None)
    info["raw"]["streams"].append({"codec_type": "video", "width": 720, "height": 480})
    assert source_size(info) == (720, 480)
    assert export_canvas(info) == (1080, 720)


def test_auto_canvas_uses_display_orientation_for_rotated_phone_video():
    info = media(854, 480)
    info["raw"]["streams"][0]["side_data_list"] = [{"rotation": -90}]
    assert render_size(info, RenderOptions()) == (720, 1280)
    assert render_size(info, RenderOptions(width=1280, height=720)) == (1280, 720)


def media(width, height, codec="aac"):
    return {
        "width": width,
        "height": height,
        "raw": {
            "streams": [
                {"codec_type": "video", "width": width, "height": height},
                {"codec_type": "audio", "codec_name": codec},
            ]
        },
    }


def rendered_filters(tmp_path, monkeypatch, info, options):
    captured = {}

    def run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return '{"format": {"bit_rate": "5000000", "duration": "30"}}'
        captured["cmd"] = cmd
        return ""

    monkeypatch.setattr("ktv_app.rendering.run", run)
    (tmp_path / "lyrics.ass").write_text("", encoding="utf-8")
    settings = SimpleNamespace(tool=lambda name: name)
    render("input.mp4", tmp_path, info, settings, options, "成片.mp4")
    cmd = captured["cmd"]
    return cmd[cmd.index("-vf") + 1]


def test_low_resolution_source_is_upscaled_and_subtitles_are_drawn_last(
    tmp_path, monkeypatch
):
    filters = rendered_filters(tmp_path, monkeypatch, media(854, 480), RenderOptions())
    assert filters.startswith("scale=1280:720:")
    assert "flags=lanczos" in filters
    assert "setsar=1" in filters
    assert filters.endswith("subtitles=filename='lyrics.ass'")


def test_source_at_720p_keeps_its_own_pixels(tmp_path, monkeypatch):
    filters = rendered_filters(
        tmp_path, monkeypatch, media(1920, 1080), RenderOptions()
    )
    assert filters == "pad=ceil(iw/2)*2:ceil(ih/2)*2,subtitles=filename='lyrics.ass'"


def test_bundled_typefaces_are_loaded_from_the_render_directory(tmp_path, monkeypatch):
    (tmp_path / "fonts").mkdir()
    filters = rendered_filters(tmp_path, monkeypatch, media(1280, 720), RenderOptions())
    assert filters.endswith("subtitles=filename='lyrics.ass':fontsdir=fonts")


def test_explicit_canvas_still_wins_over_the_floor(tmp_path, monkeypatch):
    filters = rendered_filters(
        tmp_path,
        monkeypatch,
        media(1920, 1080),
        RenderOptions(width=1280, height=720),
    )
    assert filters.startswith("scale=1280:720:")
