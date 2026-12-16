import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ktv_app import ruby
from ktv_app.aligners.ruby_worker import align_reading
from ktv_app.backend.app import create_app
from ktv_app.config import Settings
from ktv_app.lyrics import preprocess
from ktv_app.subtitles import subtitle_placement, write_bundle
from ktv_app.timeline import Style, Timeline, Unit, quality

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


@pytest.mark.parametrize(
    "kana, expected",
    [
        ("きょう", "kyou"),
        ("がっこう", "gakkou"),
        ("まっちゃ", "matcha"),
        ("コーヒー", "koohii"),
        ("しんぶん", "shinbun"),
        ("ふぁん", "fan"),
        ("いっしょ", "issho"),
        ("ラーメン", "raamen"),
        ("ティー", "tii"),
        ("ヴァイオリン", "vaiorin"),
    ],
)
def test_kana_to_romaji(kana, expected):
    assert ruby.kana_to_romaji(kana) == expected


def test_align_reading_strips_inflection_and_prefix_kana():
    assert align_reading("食べる", "タベル") == [
        {"start": 0, "end": 1, "text": "食", "kana": "た"}
    ]
    assert align_reading("今日", "キョウ") == [
        {"start": 0, "end": 2, "text": "今日", "kana": "きょう"}
    ]
    assert align_reading("お茶", "オチャ") == [
        {"start": 1, "end": 2, "text": "茶", "kana": "ちゃ"}
    ]
    assert align_reading("食べ物", "タベモノ") == [
        {"start": 0, "end": 1, "text": "食", "kana": "た"},
        {"start": 2, "end": 3, "text": "物", "kana": "もの"},
    ]


def test_build_ruby_supports_hiragana_and_romaji():
    raw = {
        "君の名前を呼ぶ": [
            {"start": 0, "end": 1, "text": "君", "kana": "きみ"},
            {"start": 2, "end": 4, "text": "名前", "kana": "なまえ"},
            {"start": 5, "end": 6, "text": "呼", "kana": "よ"},
        ]
    }
    assert ruby.build_ruby(raw, "kana") == {
        "君の名前を呼ぶ": [
            {"start": 0, "end": 1, "text": "君", "reading": "きみ"},
            {"start": 2, "end": 4, "text": "名前", "reading": "なまえ"},
            {"start": 5, "end": 6, "text": "呼", "reading": "よ"},
        ]
    }
    assert ruby.build_ruby(raw, "romaji") == {
        "君の名前を呼ぶ": [
            {"start": 0, "end": 1, "text": "君", "reading": "kimi"},
            {"start": 2, "end": 4, "text": "名前", "reading": "namae"},
            {"start": 5, "end": 6, "text": "呼", "reading": "yo"},
        ]
    }
    assert ruby.build_ruby(raw, "none") == {"君の名前を呼ぶ": []}


def test_collect_ruby_filters_japanese_lines_and_caches_both_modes(
    tmp_path, monkeypatch
):
    calls = []

    def fake_worker(texts, settings, folder):
        calls.append(texts)
        return {
            "君の名前を呼ぶ": [
                {"start": 0, "end": 1, "text": "君", "kana": "きみ"},
                {"start": 2, "end": 4, "text": "名前", "kana": "なまえ"},
            ]
        }

    monkeypatch.setattr(ruby, "_run_worker", fake_worker)
    lines = [
        {"id": "ja", "text": "君の名前を呼ぶ", "language": "ja"},
        {"id": "zh", "text": "中文歌词", "language": "zh"},
    ]
    settings = Settings(projects=tmp_path / "projects")
    kana = ruby.collect_ruby(lines, settings, tmp_path / "p", "kana")
    romaji = ruby.collect_ruby(lines, settings, tmp_path / "p", "romaji")
    assert kana == {
        "ja": [
            {"start": 0, "end": 1, "text": "君", "reading": "きみ"},
            {"start": 2, "end": 4, "text": "名前", "reading": "なまえ"},
        ]
    }
    assert romaji == {
        "ja": [
            {"start": 0, "end": 1, "text": "君", "reading": "kimi"},
            {"start": 2, "end": 4, "text": "名前", "reading": "namae"},
        ]
    }
    assert ruby.collect_ruby(lines, settings, tmp_path / "p", "none") == {}
    assert calls == [["君の名前を呼ぶ"]]


def test_style_ruby_fields_defaults_bounds_and_legacy_migration():
    default = Style()
    assert default.ruby_mode == "none"
    assert default.ruby_size == 24
    assert Style(show_romaji=True).ruby_mode == "romaji"
    assert (
        Style.model_validate(
            {"show_romaji": True, "ruby_mode": "kana", "ruby_size": 30}
        ).ruby_mode
        == "kana"
    )
    with pytest.raises(ValidationError):
        Style(ruby_size=4)
    with pytest.raises(ValidationError):
        Style(ruby_size=100)
    with pytest.raises(ValidationError):
        Style(ruby_mode="unknown")


def japanese_timeline():
    lines = preprocess("君の名前を呼ぶ\nHello world", "ja")
    for line, start, end in zip(lines, (1, 4), (3, 6)):
        line.units = [
            Unit(
                id=line.id + "-u",
                text=line.text,
                source_start=0,
                source_end=len(line.text),
                start=start,
                end=end,
            )
        ]
    return quality(Timeline(duration=10, lines=lines))


def test_write_bundle_renders_kana_romaji_and_adjusted_size(tmp_path):
    timeline = japanese_timeline()
    line = timeline.lines[0]
    kana = {
        line.id: [
            {"start": 0, "end": 1, "text": "君", "reading": "きみ"},
            {"start": 2, "end": 4, "text": "名前", "reading": "なまえ"},
            {"start": 5, "end": 6, "text": "呼", "reading": "よ"},
        ]
    }
    romaji = {
        line.id: [
            {"start": 0, "end": 1, "text": "君", "reading": "kimi"},
            {"start": 2, "end": 4, "text": "名前", "reading": "namae"},
            {"start": 5, "end": 6, "text": "呼", "reading": "yo"},
        ]
    }
    kana_ass = write_bundle(
        timeline,
        Style(ruby_mode="kana", ruby_size=32),
        tmp_path / "kana",
        ruby=kana,
    ).read_text(encoding="utf-8-sig")
    romaji_ass = write_bundle(
        timeline,
        Style(ruby_mode="romaji", ruby_size=40),
        tmp_path / "romaji",
        ruby=romaji,
    ).read_text(encoding="utf-8-sig")
    disabled = write_bundle(timeline, Style(), tmp_path / "off", ruby=romaji).read_text(
        encoding="utf-8-sig"
    )
    assert kana_ass.count("Dialogue: 3,") == 3
    assert r"\fs32\b0" in kana_ass
    for word in ("きみ", "なまえ", "よ"):
        assert "}" + word in kana_ass
    assert "kimi" not in kana_ass
    assert romaji_ass.count("Dialogue: 3,") == 3
    assert r"\fs40\b0" in romaji_ass
    for word in ("kimi", "namae", "yo"):
        assert "}" + word in romaji_ass
    assert "きみ" not in romaji_ass
    assert "Dialogue: 3," not in disabled


def test_placeholder_ruby_is_not_positioned_only_when_offsets_match():
    assert ruby.ruby_layout(
        "君の名前",
        [
            {"start": 0, "end": 1, "text": "君", "reading": "kimi"},
            {"start": 2, "end": 4, "text": "不同", "reading": "namae"},
            {"start": 0, "end": 9, "text": "君", "reading": "bad"},
        ],
        Style(size=48),
        640,
        2,
        1280,
    ) == [(568.0, "kimi")]


def test_ruby_size_controls_annotation_font_and_double_line_gap():
    base = Style(size=48, ruby_mode="kana", ruby_size=20)
    larger = Style(size=48, ruby_mode="kana", ruby_size=44)
    assert ruby.ruby_font_size(base) == 20
    assert ruby.ruby_font_size(larger) == 44
    assert ruby.double_line_step(larger) > ruby.double_line_step(base)
    assert ruby.double_line_step(Style(size=48, ruby_mode="none", ruby_size=96)) == (
        48 * 1.4
    )
    base_y = [subtitle_placement(base, slot, 1280, 720)[1] for slot in (0, 1)]
    large_y = [subtitle_placement(larger, slot, 1280, 720)[1] for slot in (0, 1)]
    assert base_y[1] - base_y[0] > 48 * 1.4
    assert large_y[1] - large_y[0] > base_y[1] - base_y[0]
    assert subtitle_placement(base, "review", 1280, 720)[1] >= 100


def test_style_and_ruby_api(tmp_path, monkeypatch):
    app = create_app(Settings(projects=tmp_path / "projects"))
    video = tmp_path / "song.mp4"
    video.touch()
    kana = {"line-1": [{"start": 0, "end": 1, "text": "君", "reading": "きみ"}]}
    romaji = {"line-1": [{"start": 0, "end": 1, "text": "君", "reading": "kimi"}]}

    def fake_collect(lines, settings, folder, mode="romaji"):
        if not lines:
            return {}
        return kana if mode == "kana" else romaji if mode == "romaji" else {}

    monkeypatch.setattr("ktv_app.backend.service.collect_ruby", fake_collect)
    with TestClient(app) as client:
        project = app.state.projects.create(video, "歌", "歌手", "ja")
        folder = app.state.projects.folder(project["id"])
        timeline = japanese_timeline()
        (folder / "timeline.json").write_text(
            timeline.model_dump_json(indent=2), encoding="utf-8"
        )
        url = f"/api/projects/{project['id']}"
        initial = client.get(url).json()
        assert initial["ruby"] == {}
        assert initial["style"]["ruby_mode"] == "none"
        saved = client.put(f"{url}/style", json=dict(ruby_mode="kana", ruby_size=34))
        assert saved.status_code == 200
        payload = saved.json()
        assert payload["style"]["ruby_mode"] == "kana"
        assert payload["style"]["ruby_size"] == 34
        assert payload["ruby"] == kana
        fetched = client.post(f"{url}/ruby?mode=romaji")
        assert fetched.status_code == 200
        assert fetched.json() == {"ruby": romaji, "mode": "romaji"}
        switched = client.put(
            f"{url}/style", json=dict(ruby_mode="romaji", ruby_size=34)
        )
        assert switched.json()["ruby"] == romaji
        cleared = client.put(f"{url}/style", json=dict(ruby_mode="none", ruby_size=34))
        assert cleared.json()["ruby"] == {}


def test_legacy_saved_style_migrates_to_romaji_mode(tmp_path):
    app = create_app(Settings(projects=tmp_path / "projects"))
    video = tmp_path / "song.mp4"
    video.touch()
    with TestClient(app) as client:
        project = app.state.projects.create(video, "歌", "歌手", "ja")
        folder = app.state.projects.folder(project["id"])
        path = folder / "project.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["style"] = {"show_romaji": True, "size": 54}
        path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        payload = client.get(f"/api/projects/{project['id']}").json()
        assert payload["style"]["ruby_mode"] == "romaji"
        assert payload["style"]["size"] == 54
        assert "show_romaji" not in payload["style"]


def test_preview_placement_and_ruby_plan_match_export():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional locally; CI installs it for frontend checks")
    timeline = japanese_timeline()
    style = Style(mode="double", ruby_mode="kana", ruby_size=36)
    ruby_map = {
        timeline.lines[0].id: [
            {"start": 0, "end": 1, "text": "君", "reading": "きみ"},
            {"start": 2, "end": 4, "text": "名前", "reading": "なまえ"},
        ]
    }
    script = f"""
import {{ buildOverlayPlan }} from {json.dumps((FRONTEND / "display-timing.js").as_uri())};
import {{
  subtitlePlacement,
  rubyFontSize,
  paintRuby,
}} from {json.dumps((FRONTEND / "subtitle-style.js").as_uri())};
let input = '';
for await (const chunk of process.stdin) input += chunk;
const {{ timeline, style, ruby }} = JSON.parse(input);
const plan = buildOverlayPlan(timeline, style, ruby);
const offPlan = buildOverlayPlan(timeline, {{ ...style, ruby_mode: 'none' }}, ruby);
const calls = [];
const ctx = {{
  font: '', letterSpacing: '', textBaseline: '', lineJoin: '',
  fillStyle: '', strokeStyle: '', shadowColor: '', shadowOffsetX: 0,
  shadowOffsetY: 0, lineWidth: 1, filter: 'none', globalAlpha: 1,
  save() {{}}, restore() {{}},
  measureText(t) {{ return {{ width: [...t].length * 12 }}; }},
  fillText(t) {{ calls.push(t); }},
  strokeText() {{}},
}};
paintRuby(ctx, '君の名前', ruby[Object.keys(ruby)[0]], 100, 200, style);
console.log(JSON.stringify({{
  plan,
  offPlan,
  size: rubyFontSize(style),
  calls,
  placements: [0, 1].map((slot) => subtitlePlacement(style, slot, 1280, 720)),
}}));
"""
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        input=json.dumps(
            dict(
                timeline=timeline.model_dump(), style=style.model_dump(), ruby=ruby_map
            )
        ),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    first = next(row for row in data["plan"] if row["text"] == "君の名前を呼ぶ")
    assert first["ruby"] == ruby_map[timeline.lines[0].id]
    assert data["size"] == 36
    assert data["calls"] == ["きみ", "なまえ"]
    for slot, placement in enumerate(data["placements"]):
        assert placement["y"] == subtitle_placement(style, slot, 1280, 720)[1]
    assert data["placements"][1]["y"] - data["placements"][0]["y"] >= 48 + 36
    off_first = next(row for row in data["offPlan"] if row["text"] == "君の名前を呼ぶ")
    assert off_first["ruby"] == []
