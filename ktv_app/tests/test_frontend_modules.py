"""Check the served ES-module graph and browser/export timing agreement without a browser."""

import json
from pathlib import Path
import re
import shutil
import subprocess

from fastapi.testclient import TestClient
import pytest

from ktv_app.backend.app import create_app
from ktv_app import __version__
from ktv_app.config import Settings
from ktv_app.lyrics import preprocess
from ktv_app.subtitles import (
    display_windows,
    karaoke,
    lyric_fit_scale,
    subtitle_canvas,
    subtitle_placement,
)
from ktv_app.timeline import Timeline, Style, Unit, quality

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def test_lyric_candidates_keep_failure_diagnostics_and_fold_other_versions():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional locally; CI installs it for frontend checks")
    script = """
import assert from 'node:assert/strict';
class Element {
  children = []; dataset = {}; textContent = '';
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
}
const elements = new Map();
globalThis.document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  },
  createElement(tag) { return Object.assign(new Element(), {tag}); },
};
const { renderCandidates } = await import(MODULE_URL);
const attempts = [{provider:'LRCLIB',query:{track_name:'千本樱'},status:'failed',http_status:503}];
renderCandidates({candidates:{actual_query_attempts:attempts,candidates:[],retrieval_status:'unavailable'}}, {});
let box = elements.get('candidates');
assert.equal(box.children[0].tag, 'details');
assert.match(box.children[0].children[1].textContent, /503/);
assert.match(box.children[1].textContent, /来源暂不可用/);
renderCandidates({candidates:{candidates:[],verification:{web:{sources:[
 {title:'Actual source',url:'https://example.com/lyrics'},
 {title:'Unsafe',url:'javascript:alert(1)'}
]}}}}, {});
const sources = box.children.at(-1);
assert.equal(sources.tag, 'details');
assert.equal(sources.children.length, 2);
assert.equal(sources.children[1].children[0].href, 'https://example.com/lyrics');
const candidate = {id:'1',song:'千本桜',artist:'初音ミク',score:1,provider:'网易云音乐',
 source:'https://music.163.com/song?id=1',text:'original\\nsecond line',recommendation:'compare',
 recommendation_reasons:['未填写歌手'],evidence:{title_similarity:1,artist_similarity:null}};
renderCandidates({candidates:{actual_query_attempts:attempts,candidates:Array(5).fill(candidate)}}, {});
assert.equal(box.children.filter(n => n.className === 'candidate').length, 3);
const more = box.children.at(-1);
assert.equal(more.tag, 'details');
assert.equal(more.children.length, 3);
assert.match(more.children[0].textContent, /更多版本（2）/);
const card = box.children[1];
assert.equal(card.children[0].children[0].textContent, '千本桜 · 初音ミク');
assert.equal(card.children[0].children[0].children[0].textContent, '请确认演唱版本');
assert.match(card.children[1].textContent, /网易云音乐/);
assert.equal(card.children[2].className, 'candidate-excerpt');
assert.match(card.children[2].textContent, /second line/);
assert.equal(card.children[3].children[0].href, 'https://music.163.com/song?id=1');
assert.equal(card.children[4].children[0].textContent, '预览全文（2 行）');
assert.equal(card.children.at(-1).tag, 'details');
assert.equal(card.children.at(-1).children[0].textContent, '版本信息');
// Adopting a version marks the card so the choice stays visible after a reload.
const other = {...candidate, id:'2', text:'别的版本'};
renderCandidates({lyrics:[{text:'original'},{text:'second line'}],
 candidates:{actual_query_attempts:attempts,candidates:[candidate, other]}}, {});
assert.equal(box.children[1].className, 'candidate adopted');
assert.equal(box.children[1].children[0].children[1].textContent, '已采用');
assert.equal(box.children[2].className, 'candidate');
assert.equal(box.children[2].children[0].children[1].textContent, '采用');
""".replace("MODULE_URL", json.dumps((FRONTEND / "project-views.js").as_uri()))
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


def test_export_panel_reports_the_saved_path_without_a_download_link():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional locally; CI installs it for frontend checks")
    script = """
import assert from 'node:assert/strict';
class Element {
  children = []; dataset = {}; textContent = '';
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
}
const elements = new Map();
globalThis.document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  },
  createElement(tag) { return Object.assign(new Element(), { tag }); },
};
const { renderArtifacts } = await import(MODULE_URL);
const tags = (node) => [node.tag || 'root', ...(node.children || []).flatMap(tags)];
renderArtifacts({id: 'p1', artifacts: [{
  kind: 'export', path: 'renders/r1/a_KTV.mp4', bundle: 'renders/r1',
  saved: 'D:/成品/a_KTV.mp4', save_error: null,
  report: {rendered_lines: 2, total_lines: 3, unmatched_lines: 1},
}]});
const box = elements.get('artifacts');
assert.match(box.children[0].children[0].textContent, /D:\\/成品\\/a_KTV\\.mp4/);
assert.match(box.children[0].children[1].textContent, /2\\/3 行字幕/);
assert.ok(!tags(box.children[0]).includes('a'), 'no manual download link');
renderArtifacts({id: 'p2', artifacts: [{
  kind: 'export', path: 'renders/r1/a.mp4', bundle: 'renders/r1', saved: null,
  save_error: null,
}]});
assert.match(box.children[0].children[0].textContent, /保存在项目文件夹/);
renderArtifacts({id: 'p3', artifacts: [{
  kind: 'export', path: 'renders/r1/a.mp4', bundle: 'renders/r1', saved: null,
  save_error: '未能保存到下载目录：拒绝访问',
}]});
assert.match(box.children[0].children[1].textContent, /下载目录/);
""".replace("MODULE_URL", json.dumps((FRONTEND / "project-views.js").as_uri()))
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


def test_settings_picker_fills_the_chosen_folder_and_keeps_it_on_cancel():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional locally; CI installs it for frontend checks")
    script = """
import assert from 'node:assert/strict';
class Element {
  children = []; dataset = {}; textContent = ''; value = ''; disabled = false; style = {};
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  showModal() { this.open = true; }
  close() { this.open = false; }
}
const elements = new Map();
globalThis.document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  },
  createElement(tag) { return Object.assign(new Element(), { tag }); },
};
const chosen = 'D:/成品/KTV';
let pick = chosen;
globalThis.fetch = async (path) => ({
  ok: true,
  json: async () =>
    path === '/api/settings/directory' ? {download_dir: pick}
      : path === '/api/health' ? {checks: {}}
      : {download_dir: ''},
});
const { initSettings } = await import(MODULE_URL);
await initSettings({ onHealth: () => {} });
await elements.get('pickDownloadDir').onclick();
assert.equal(elements.get('downloadDir').value, chosen);
assert.match(elements.get('settingsStatus').textContent, /保存/);
pick = null;
await elements.get('pickDownloadDir').onclick();
assert.equal(elements.get('downloadDir').value, chosen, 'cancel keeps the field');
assert.equal(elements.get('pickDownloadDir').disabled, false);
""".replace("MODULE_URL", json.dumps((FRONTEND / "settings.js").as_uri()))
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


def test_page_serves_all_explicit_module_dependencies(tmp_path):
    with TestClient(create_app(Settings(projects=tmp_path / "projects"))) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert 'type="module"' in page.text
        for path in FRONTEND.glob("*.js"):
            response = client.get("/" + path.name)
            assert response.status_code == 200
            for dependency in re.findall(
                r"from\s+['\"]\./([^'\"]+)['\"]", response.text
            ):
                assert client.get("/" + dependency).status_code == 200


def test_served_ui_always_revalidates_so_an_old_page_never_meets_a_new_script(tmp_path):
    # The markup carries no build number, so heuristic caching could pair a
    # cached page with a newer module graph and leave the UI half wired.
    with TestClient(create_app(Settings(projects=tmp_path / "projects"))) as client:
        for path in ("/", "/app.js", "/style.css"):
            response = client.get(path)
            assert response.status_code == 200, path
            assert response.headers["cache-control"] == "no-cache", path


def test_extracted_editor_keeps_manual_times_and_reads_current_selection():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional locally; CI installs it for frontend checks")
    module = (FRONTEND / "timeline-editor.js").as_uri()
    script = """
import assert from 'node:assert/strict';
class Element {
  children = [];
  value = '';
  style = {};
  dataset = {};
  setAttribute(name, value) { this[name] = value; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  querySelectorAll() { return this.children.filter(n => n.tag === 'input'); }
}
const elements = new Map();
globalThis.document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  },
  createElement(tag) { return Object.assign(new Element(), { tag }); },
};
const { createTimelineEditor } = await import(MODULE_URL);
const unit = {text:'Hello', start:1, end:2, phones:['old'], readings:['old'], flags:[]};
const line = {id:'first', text:'Hello', normalized:'Hello', start:1, end:2, units:[unit], flags:[]};
let state = {project:{busy:false}, timeline:{duration:30, lines:[line]}, selected:'first'};
let changes = 0, refreshes = 0;
const editor = createTimelineEditor({
  getState: () => state,
  selectLine: id => { state.selected = id; },
  markDirty: () => changes++,
  onTimingChange: () => refreshes++,
});
editor.renderLines();
const row = elements.get('lineList').children[0];
const times = row.children[2];
times.children[0].value = '3';
times.children[1].value = '4';
times.children[0].oninput();
assert.equal(unit.start, 3);
assert.equal(unit.end, 4);
assert.equal(unit.timing_source, 'manual');
assert.deepEqual(unit.phones, []);
assert.deepEqual(unit.readings, []);
assert.equal(changes, 1);
assert.equal(refreshes, 1);
const updatedLine = { ...line, translation: '原译文' };
state.timeline = { ...state.timeline, lines: [updatedLine] };
editor.renderUnits();
const translation = elements.get('lineTranslation');
assert.equal(translation.value, '原译文');
translation.value = '新译文';
translation.oninput({ isComposing: true });
assert.equal(updatedLine.translation, '原译文');
translation.oninput({ isComposing: false });
assert.equal(updatedLine.translation, '新译文');
assert.equal(changes, 2);
assert.equal(refreshes, 1);
state = {...state, selected:null};
editor.renderUnits();
assert.equal(elements.get('units').children.length, 0);
assert.equal(elements.get('lineTranslationField').hidden, true);
""".replace("MODULE_URL", json.dumps(module))
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "mode,layout,translated,size,position,output",
    [
        ("single", "center", False, 48, 0.86, (1280, 720)),
        ("double", "center", False, 160, 0.1, (2560, 1080)),
        ("double", "staggered", True, 160, 0.1, (720, 1280)),
    ],
)
def test_preview_windows_and_placement_match_export(
    mode, layout, translated, size, position, output
):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional locally; CI installs it for frontend checks")
    lines = preprocess("春天你好\nHello music!\n再次相遇\nLong pause\n末句", "zh")
    for line, start in zip(lines, [2, 5, 8, 20, 24]):
        line.units = [
            Unit(
                id=line.id + "_0",
                text=line.text,
                source_start=0,
                source_end=len(line.text),
                start=start,
                end=start + 2,
            )
        ]
    # Completion is audible/visible evidence of estimation, not a reason to drop the row.
    lines[2].units[0].timing_source = "estimated"
    lines[4].display_kind = "review"
    timeline = quality(Timeline(duration=30, lines=lines))
    style = Style(
        mode=mode,
        double_layout=layout,
        show_translation=translated,
        lead=1,
        size=size,
        position=position,
    )
    clipped = preprocess("𠮷，月 亮！", "zh")[0]
    for i, (first, last, start, end) in enumerate(
        [(0, 1, 2.25, 3), (2, 3, None, None), (4, 5, 2.75, 4.5)]
    ):
        clipped.units.append(
            Unit(
                id=f"clipped-{i}",
                text=clipped.text[first:last],
                source_start=first,
                source_end=last,
                start=start,
                end=end,
            )
        )
    long_text = "𠮷月亮" * 18
    module = (FRONTEND / "display-timing.js").as_uri()
    placement_module = (FRONTEND / "subtitle-style.js").as_uri()
    script = f"""
import {{ karaokeSpans, overlayWindows }} from {json.dumps(module)};
import {{ automaticPreviewSize, lyricFitScale, subtitleCanvas, subtitlePlacement }} from {json.dumps(placement_module)};
let input = '';
for await (const chunk of process.stdin) input += chunk;
const {{timeline, style, clipped, longText, output}} = JSON.parse(input);
const canvas = subtitleCanvas(...output);
const windows = overlayWindows(timeline, style);
for (const window of windows.values())
  window.placement = subtitlePlacement(style, window.slot, canvas.width, canvas.height);
console.log(JSON.stringify({{
  canvas, automaticPortrait: automaticPreviewSize(480, 854),
  windows: Object.fromEntries(windows),
  spans: karaokeSpans(clipped, {{start: 2, end: 4.25}}, style),
  scale: lyricFitScale(longText, style.size),
  tracked: lyricFitScale(longText, style.size, 12),
}}));
"""
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        input=json.dumps(
            dict(
                timeline=timeline.model_dump(),
                style=style.model_dump(),
                clipped=clipped.model_dump(),
                longText=long_text,
                output=output,
            )
        ),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    result = json.loads(result.stdout)
    width, height = subtitle_canvas(*output)
    assert result["canvas"] == dict(width=width, height=height)
    assert result["automaticPortrait"] == [720, 1280]
    preview = result["windows"]
    exported = display_windows(timeline, style)
    assert preview.keys() == exported.keys()
    for line_id, window in preview.items():
        assert window["slot"] == exported[line_id]["slot"]
        assert window["start"] == pytest.approx(exported[line_id]["start"])
        assert window["end"] == pytest.approx(exported[line_id]["end"])
        x, y, anchor, translation_y = subtitle_placement(
            style, window["slot"], width, height
        )
        assert window["placement"] == dict(
            x=x, y=y, anchor=anchor, translationY=translation_y
        )
        assert y >= size
    assert result["scale"] == lyric_fit_scale(long_text, style.size) < 100
    assert result["tracked"] == lyric_fit_scale(long_text, style.size, 12)
    assert result["spans"] == [
        {"from": "", "to": "𠮷", "start": 225, "end": 300},
        {"from": "𠮷，月", "to": "𠮷，月 亮", "start": 300, "end": 425},
        {"from": "𠮷，月 亮", "to": "𠮷，月 亮！", "start": 425, "end": 425},
    ]
    assert re.findall(r"\\kf(\d+)", karaoke(clipped, 2, style, 4.25)) == [
        "75",
        "125",
        "0",
    ]
