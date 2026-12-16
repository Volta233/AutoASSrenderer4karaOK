import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ktv_app.backend.app import create_app
from ktv_app.config import Settings
from ktv_app.lyrics import preprocess
from ktv_app.singers import line_style, normalize_style_singers, split_singers
from ktv_app.subtitles import ass_color, write_bundle
from ktv_app.timeline import Line, SingerStyle, Style, Timeline, Unit, quality

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def test_split_singers_and_preset_normalization():
    assert split_singers("张三、李四") == ["张三", "李四"]
    assert split_singers("A / B & C") == ["A", "B", "C"]
    assert split_singers("Simon feat. Garfunkel") == ["Simon", "Garfunkel"]
    assert split_singers("张三，张三") == ["张三"]
    assert split_singers("单人") == ["单人"]
    assert split_singers("") == []

    base = Style(base="#FFFFFF", highlight="#FFD53D")
    single = normalize_style_singers(
        Style(singers=[{"name": "旧", "base": "#111111"}]), "单人"
    )
    assert single.singers == []

    multi = normalize_style_singers(base, "张三、李四")
    assert [s.name for s in multi.singers] == ["张三", "李四"]
    assert all(s.base == "#FFFFFF" and s.highlight == "#FFD53D" for s in multi.singers)

    custom = Style(
        singers=[
            {"name": "张三", "base": "#112233", "highlight": "#445566"},
            {"name": "李四", "base": "#778899", "highlight": "#AABBCC"},
        ]
    )
    merged = normalize_style_singers(custom, "李四、张三、王五")
    assert [(s.name, s.base, s.highlight) for s in merged.singers] == [
        ("李四", "#778899", "#AABBCC"),
        ("张三", "#112233", "#445566"),
        ("王五", "#FFFFFF", "#FFD53D"),
    ]
    assert line_style(merged, "张三").base == "#112233"
    assert line_style(merged, "张 三").highlight == "#445566"
    assert line_style(merged, "王五").base == "#FFFFFF"
    assert line_style(merged, "") is merged
    assert line_style(base, "张三") is base

    with pytest.raises(Exception):
        SingerStyle(name="   ")
    with pytest.raises(Exception):
        SingerStyle(name="张三", base="red")


def test_lrc_singer_tags_prefill_and_plain_colons_stay():
    text = (
        "[ar:合唱团]\n"
        "[00:01.00]张三：第一句\n"
        "[00:03.00][李四]第二句\n"
        "[00:05.00]合：一起唱\n"
        "[00:07.00]李四: 第四句\n"
        "[00:09.00]A：第一段别名\n"
        "[00:11.00]爱：不是歌手标签\n"
        "作词：某人"
    )
    lines = preprocess(text, "zh", ["张三", "李四"])
    assert [(l.text, l.singer) for l in lines] == [
        ("第一句", "张三"),
        ("第二句", "李四"),
        ("一起唱", ""),
        ("第四句", "李四"),
        ("第一段别名", "张三"),
        ("爱：不是歌手标签", ""),
    ]
    # Without credited names, the same LRC stays literal text instead of guessing.
    plain = preprocess("[00:01.00]张三：第一句", "zh")
    assert plain[0].text == "张三：第一句" and plain[0].singer == ""
    # Single-singer credits have no multi-singer assignments.
    solo = preprocess("[00:01.00]张三：第一句", "zh", ["张三"])
    assert solo[0].text == "第一句" and solo[0].singer == "张三"


def test_api_multi_singer_presets_and_line_assignments(tmp_path):
    app = create_app(Settings(projects=tmp_path / "projects"))
    video = tmp_path / "song.mp4"
    video.touch()
    with TestClient(app) as client:
        store = app.state.projects
        pid = store.create(video, "合唱曲", "张三、李四", "zh")["id"]
        url = f"/api/projects/{pid}"
        payload = client.get(url).json()
        assert payload["singers"] == ["张三", "李四"]
        presets = payload["style"]["singers"]
        assert [p["name"] for p in presets] == ["张三", "李四"]
        assert all(
            p["base"] == payload["style"]["base"]
            and p["highlight"] == payload["style"]["highlight"]
            for p in presets
        )

        style = dict(payload["style"])
        style["singers"] = [
            {"name": "张三", "base": "#112233", "highlight": "#445566"},
            {"name": "李四", "base": "#778899", "highlight": "#AABBCC"},
        ]
        saved = client.put(f"{url}/style", json=style)
        assert saved.status_code == 200
        assert saved.json()["style"]["singers"] == style["singers"]

        updated = client.put(
            f"/api/workflows/{pid}/information",
            json={"song": "合唱曲", "artist": "张三、李四、王五", "language": "zh"},
        ).json()
        assert updated["singers"] == ["张三", "李四", "王五"]
        assert updated["style"]["singers"][0] == style["singers"][0]
        assert updated["style"]["singers"][2]["base"] == updated["style"]["base"]

        lyrics = client.post(
            f"{url}/lyrics",
            json={
                "text": "[00:01.00]张三：第一句\n[00:03.00][李四]第二句\n[00:05.00]合：一起唱"
            },
        ).json()
        assert [(l["text"], l["singer"]) for l in lyrics["lyrics"]] == [
            ("第一句", "张三"),
            ("第二句", "李四"),
            ("一起唱", ""),
        ]

        lines = [Line.model_validate(l) for l in lyrics["lyrics"]]
        for line, start in zip(lines, [1, 3, 5]):
            line.units = [
                Unit(
                    id=line.id + "-u",
                    text=line.text,
                    source_start=0,
                    source_end=len(line.text),
                    start=start,
                    end=start + 1.5,
                )
            ]
        lines[1].singer = " 李四 "
        timeline = quality(Timeline(duration=20, lines=lines))
        stored = client.put(
            f"{url}/timeline",
            json={"revision": lyrics["revision"], "timeline": timeline.model_dump()},
        )
        assert stored.status_code == 200
        assert [l["singer"] for l in stored.json()["timeline"]["lines"]] == [
            "张三",
            "李四",
            "",
        ]

        single_pid = store.create(video, "独唱", "某人", "zh")["id"]
        single = client.get(f"/api/projects/{single_pid}").json()
        assert single["singers"] == ["某人"]
        assert single["style"]["singers"] == []


def test_ass_and_preview_render_singer_presets(tmp_path):
    lines = []
    for index, (text, singer, start) in enumerate(
        [("第一句", "张三", 1), ("第二句", "李四", 3), ("合唱句", "", 5)]
    ):
        line = Line(id=f"line-{index}", text=text, singer=singer, language="zh")
        line.units = [
            Unit(
                id=f"unit-{index}",
                text=text,
                source_start=0,
                source_end=len(text),
                start=start,
                end=start + 1.5,
            )
        ]
        lines.append(line)
    timeline = quality(Timeline(duration=12, lines=lines))
    style = Style(
        mode="single",
        base="#FFFFFF",
        highlight="#FFD53D",
        ruby_mode="kana",
        singers=[
            {"name": "张三", "base": "#112233", "highlight": "#445566"},
            {"name": "李四", "base": "#778899", "highlight": "#AABBCC"},
        ],
    )
    ruby = {
        lines[0].id: [{"start": 0, "end": 2, "text": "第一", "reading": "だいいち"}]
    }
    bundle = tmp_path / "bundle"
    ass = write_bundle(timeline, style, bundle, ruby=ruby).read_text(
        encoding="utf-8-sig"
    )
    dialogues = [row for row in ass.splitlines() if row.startswith("Dialogue:")]
    first = next(
        row for row in dialogues if "第一句" in row and row.startswith("Dialogue: 0,")
    )
    second = next(
        row for row in dialogues if "第二句" in row and row.startswith("Dialogue: 0,")
    )
    chorus = next(
        row for row in dialogues if "合唱句" in row and row.startswith("Dialogue: 0,")
    )
    assert rf"\1c{ass_color('#445566')}\2c{ass_color('#112233')}" in first
    assert rf"\1c{ass_color('#AABBCC')}\2c{ass_color('#778899')}" in second
    assert r"\1c" not in chorus
    ruby_row = next(row for row in dialogues if "だいいち" in row)
    assert rf"\1c{ass_color('#112233')}" in ruby_row

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional locally; CI installs it for frontend checks")
    script = f"""
import assert from 'node:assert/strict';
import {{ lineStyle, splitSingers }} from {json.dumps((FRONTEND / "singers.js").as_uri())};
import {{ buildOverlayPlan }} from {json.dumps((FRONTEND / "display-timing.js").as_uri())};
import {{ paintOverlayLine }} from {json.dumps((FRONTEND / "subtitle-style.js").as_uri())};
assert.deepEqual(splitSingers('张三、李四'), ['张三', '李四']);
let input = '';
for await (const chunk of process.stdin) input += chunk;
const {{ timeline, style }} = JSON.parse(input);
const plan = buildOverlayPlan(timeline, style, {{}});
assert.deepEqual(plan.map((line) => line.singer), ['张三', '李四', '']);
const sung = lineStyle(style, '张三');
assert.equal(sung.base, '#112233');
assert.equal(lineStyle(style, '李四').highlight, '#AABBCC');
const fills = [];
const ctx = {{
  canvas: {{ width: 1280, height: 720 }},
  save() {{}}, restore() {{}}, translate() {{}}, scale() {{}},
  beginPath() {{}}, rect() {{}}, clip() {{}},
  measureText(text) {{ return {{ width: [...text].length * 10 }}; }},
  fillText(text) {{ fills.push([text, ctx.fillStyle]); }},
  strokeText() {{}},
  font: '', letterSpacing: '', textBaseline: '', lineJoin: '',
  fillStyle: '', strokeStyle: '', shadowColor: '', shadowOffsetX: 0,
  shadowOffsetY: 0, lineWidth: 1, filter: 'none', globalAlpha: 1,
}};
paintOverlayLine(
  ctx,
  {{
    text: '第一句',
    slot: 0,
    singer: '张三',
    spans: [{{ from: '', to: '第一句', start: 0, end: 100 }}],
    ruby: [],
  }},
  style,
  1,
);
assert.ok(fills.some(([text, color]) => text === '第一句' && color === '#112233'));
assert.ok(fills.some(([text, color]) => text === '第一句' && color === '#445566'));
console.log('ok');
"""
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        input=json.dumps(
            dict(timeline=timeline.model_dump(), style=style.model_dump())
        ),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


def test_saved_style_normalizes_singer_names_through_api(tmp_path):
    app = create_app(Settings(projects=tmp_path / "projects"))
    video = tmp_path / "song.mp4"
    video.touch()
    with TestClient(app) as client:
        store = app.state.projects
        pid = store.create(video, "歌", "甲、乙", "zh")["id"]
        url = f"/api/projects/{pid}"
        payload = client.get(url).json()
        style = dict(payload["style"])
        style["singers"] = [
            {"name": "乙", "base": "#010203", "highlight": "#040506"},
            {"name": "甲", "base": "#070809", "highlight": "#0A0B0C"},
            {"name": "多余", "base": "#111111", "highlight": "#222222"},
        ]
        saved = client.put(f"{url}/style", json=style)
        assert saved.status_code == 200
        assert saved.json()["style"]["singers"] == [
            {"name": "甲", "base": "#070809", "highlight": "#0A0B0C"},
            {"name": "乙", "base": "#010203", "highlight": "#040506"},
        ]
