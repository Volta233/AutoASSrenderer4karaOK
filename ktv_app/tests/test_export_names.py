from pathlib import Path

import pytest
from pydantic import ValidationError

from types import SimpleNamespace

from ktv_app.rendering import (
    RenderOptions,
    off_vocal_filename,
    render,
    replace_audio,
    video_filename,
)


@pytest.mark.parametrize(
    "song,artist,video,expected",
    [
        ("发如雪", "周杰伦", "input.mp4", "发如雪 - 周杰伦_KTV.mp4"),
        (" 绿光 ", "", "input.mp4", "绿光_KTV.mp4"),
        ("", "", "我的视频.mp4", "我的视频_KTV.mp4"),
        ("a/b:c?", "x\\y*", "input.mp4", "a_b_c_ - x_y__KTV.mp4"),
        ("CON", None, "input.mp4", "CON_KTV.mp4"),
        ("\x00. .", "", "input.mp4", "歌曲_KTV.mp4"),
    ],
)
def test_readable_portable_video_name(song, artist, video, expected):
    assert video_filename(song, artist, video) == expected


def test_filename_is_bounded_and_cannot_escape_export_folder(tmp_path):
    name = video_filename("../" + "歌" * 300, "歌手", "input.mp4")
    assert Path(name).name == name
    assert len(name) <= 148
    for unsafe in ("../outside.mp4", str(tmp_path.parent / "outside.mp4"), "file.txt"):
        with pytest.raises(ValueError, match="文件名"):
            render("input.mp4", tmp_path, {}, None, RenderOptions(), unsafe)


def test_removed_preview_parameters_are_not_silently_accepted():
    with pytest.raises(ValidationError):
        RenderOptions(preview_start=10, preview_duration=20)


def test_export_folder_is_a_saved_setting_not_a_render_option():
    with pytest.raises(ValidationError):
        RenderOptions(output_dir="D:/成品")


def test_accompaniment_name_sits_beside_the_export_and_stays_bounded():
    name = video_filename("发如雪", "周杰伦", "input.mp4")
    assert off_vocal_filename(name) == "发如雪 - 周杰伦_KTV_伴奏.mp4"
    assert Path(off_vocal_filename("my_song_KTV.mp4")).name == "my_song_KTV_伴奏.mp4"


def test_accompaniment_keeps_the_encoded_picture_instead_of_re_encoding(
    tmp_path, monkeypatch
):
    captured = {}

    def run(cmd, **kwargs):
        captured["cmd"] = cmd

    monkeypatch.setattr("ktv_app.rendering.run", run)
    settings = SimpleNamespace(tool=lambda name: name)
    video, audio = tmp_path / "song.mp4", tmp_path / "instrumental.wav"
    target = replace_audio(video, audio, tmp_path / "song_伴奏.mp4", settings)
    cmd = captured["cmd"]
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert cmd[cmd.index("-c:a") + 1] == "aac"
    assert [cmd[i + 1] for i, item in enumerate(cmd) if item == "-map"] == [
        "0:v:0",
        "1:a:0",
    ]
    assert target == tmp_path / "song_伴奏.mp4"
    assert RenderOptions(off_vocal=True).off_vocal is True
    assert RenderOptions().off_vocal is False
