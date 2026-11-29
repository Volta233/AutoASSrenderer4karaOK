import json
from types import SimpleNamespace

import pytest

from ktv_app.rendering import RenderOptions, bitrate_floor, render


def media(width, height):
    return {
        "width": width,
        "height": height,
        "raw": {
            "streams": [
                {"codec_type": "video", "width": width, "height": height},
                {"codec_type": "audio", "codec_name": "aac"},
            ]
        },
    }


@pytest.mark.parametrize(
    "size,expected",
    [
        ((1280, 720), 2200),
        ((720, 1280), 2200),
        ((854, 480), 2200),
        ((1920, 1080), 3300),
        ((1080, 1920), 3300),
        ((3840, 2160), None),
        ((None, None), None),
    ],
)
def test_bitrate_floor_follows_the_published_quality_tiers(size, expected):
    assert bitrate_floor(*size) == expected


def capture(monkeypatch, info, measured_kbps, options=None):
    calls = []
    events = []

    def run(cmd, **kwargs):
        calls.append(list(cmd))
        if cmd[0] == "ffprobe":
            return json.dumps(
                {"format": {"bit_rate": str(measured_kbps * 1000), "duration": "30"}}
            )
        return ""

    monkeypatch.setattr("ktv_app.rendering.run", run)
    settings = SimpleNamespace(tool=lambda name: name)
    render(
        "input.mp4",
        ".",
        info,
        settings,
        options or RenderOptions(),
        "成片.mp4",
        event=events.append,
    )
    encodes = [c for c in calls if c[0] == "ffmpeg"]
    probes = [c for c in calls if c[0] == "ffprobe"]
    return encodes, probes, events


def test_low_bitrate_export_is_encoded_again_at_the_floor(monkeypatch, tmp_path):
    encodes, probes, events = capture(monkeypatch, media(1280, 720), 217)
    assert len(probes) == 1 and len(encodes) == 2
    assert "-crf" in encodes[0]
    second = encodes[1]
    assert second[second.index("-b:v") + 1] == "2200k"
    assert second[second.index("-minrate") + 1] == "2200k"
    assert second[second.index("-maxrate") + 1] == "2200k"
    # Still pictures cannot spend an average bitrate on their own, so the floor
    # pass asks x264 for filler-held CBR.
    assert second[second.index("-x264-params") + 1] == "filler=1"
    assert "-crf" not in second
    assert len(events) == 1 and "2200 kbps" in events[0] and "217" in events[0]


def test_export_already_above_the_floor_is_not_encoded_twice(monkeypatch):
    encodes, probes, events = capture(monkeypatch, media(1280, 720), 4200)
    assert len(probes) == 1 and len(encodes) == 1
    assert "-crf" in encodes[0]
    assert "-b:v" not in encodes[0]
    assert events == []


def test_unknown_size_needs_no_bitrate_check(monkeypatch):
    info = {"raw": {"streams": [{"codec_type": "audio", "codec_name": "aac"}]}}
    encodes, probes, events = capture(monkeypatch, info, 217)
    assert probes == [] and len(encodes) == 1
    assert events == []


def test_floor_is_measured_on_the_encoded_canvas_not_the_source(monkeypatch):
    # A 480p source is exported at 720p, so the 720P floor applies.
    encodes, _, _ = capture(monkeypatch, media(854, 480), 900)
    assert len(encodes) == 2
    assert "-crf" in encodes[0]
    assert encodes[1][encodes[1].index("-b:v") + 1] == "2200k"


def test_canvas_above_1080p_gets_no_floor_pass(monkeypatch):
    encodes, probes, events = capture(monkeypatch, media(3840, 2160), 900)
    assert probes == [] and len(encodes) == 1 and events == []
