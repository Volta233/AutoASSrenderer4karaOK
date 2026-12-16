// Four-step UI controller: project state, editing, view updates and user actions.
import { $, api, notify, handler } from './ui.js';
import { buildOverlayPlan } from './display-timing.js';
import { splitSingers } from './singers.js';
import {
  automaticPreviewSize,
  setSubtitleFont,
  subtitleCanvas,
  paintOverlayLine,
  paintPresetSwatch,
  paintStyleSample,
  paintRenderCues,
} from './subtitle-style.js';
import { initStudio } from './studio.js';
import { initSettings } from './settings.js';
import {
  lyricKey,
  renderAlignmentStatus,
  renderCandidates,
  renderArtifacts,
  renderHealth,
} from './project-views.js';
import { createTimelineEditor, timelineProblem } from './timeline-editor.js';

// A page cached from an older release pairs badly with a newer bundle: every
// missing node would fail silently and leave the UI half wired. Say so instead.
const REQUIRED_NODES = [
  'projectList',
  'create',
  'lyricsSearch',
  'lyricsManual',
  'querySong',
  'queryArtist',
  'searchLyrics',
  'adoptedLyrics',
  'diagnostics',
  'subtitleStyle',
  'stylePreview',
  'stylePreset',
  'trackScroll',
  'exportDialog',
  'renderCueSummary',
  'double_layout',
  'show_translation',
  'lineTranslation',
  'lineTranslationField',
  'subtitle_effect',
  'effect_color',
  'count_in_style',
  'interlude_text',
  'ruby_mode',
  'ruby_size',
  'rubySizeSlider',
  'singerStyles',
  'singerStyleList',
  'singerHint',
];
const missingNodes = REQUIRED_NODES.filter((id) => !$(id));
if (missingNodes.length) {
  const banner = document.createElement('div');
  banner.className = 'stale-banner';
  banner.setAttribute('role', 'alert');
  banner.textContent =
    '这个页面是浏览器缓存里的旧版本，和当前脚本对不上。请按 Ctrl+F5（macOS 用 Cmd+Shift+R）强制刷新后再操作。';
  document.body.prepend(banner);
  throw new Error(`页面版本不匹配，缺少：${missingNodes.join('、')}`);
}

let currentStep = 1,
  locatorReady = false,
  sourceMode = 'video',
  backgroundURL = '';
let project = null,
  timeline = null,
  selected = null,
  dirty = false,
  saving = false,
  saveTimer = null,
  peaks = null,
  playbackFailed = false,
  playbackRequested = false,
  currentPlayback = '';
let overlayPlan = null;
let singerStyles = [];
let lastOverlayTime = null;
let lastOverlayCues = null;
let renderCues = [];
let renderCueSnapshot = '';
let savedStyleSnapshot = '';
let styleSave = null;
let navigating = false;
let polling = false;
let projectETag = null;
const subtitleTextFields = [
  'font',
  'base',
  'highlight',
  'outline_color',
  'double_layout',
  'subtitle_effect',
  'effect_color',
  'count_in_style',
  'interlude_text',
  'ruby_mode',
];
const subtitleNumberFields = [
  'size',
  'position',
  'outline',
  'shadow',
  'tail',
  'spacing',
  'ruby_size',
];
const subtitleCheckFields = ['bold', 'count_in', 'title_card', 'show_translation'];
const drawWave = initStudio(() => ({ project, timeline, peaks }), updatePreviewCanvas);
const stages = {
  created: '已创建',
  queued: '等待处理',
  media: '提取音频',
  download: '下载 B站视频',
  media_ready: '音频就绪',
  search: '联网查询歌词',
  choose_lyrics: '等待确认歌词',
  lyrics_ready: '歌词就绪',
  complete: '自动补齐中',
  align: '识别与细对齐中',
  aligned: '时间轴已生成',
  ready: '就绪',
  review: '待校对',
  edited: '修改已保存',
  render: '视频渲染中',
  playback: '准备兼容视频播放',
  failed: '处理失败',
  interrupted: '任务中断',
};

const { renderLines, renderUnits } = createTimelineEditor({
  getState: () => ({ project, timeline, selected }),
  selectLine: (id) => {
    selected = id;
  },
  markDirty,
  onTimingChange: () => renderAlignmentStatus(project, timeline),
});

function fileURL(name) {
  return `/api/projects/${project.id}/files/${name.split('/').map(encodeURIComponent).join('/')}`;
}

// The player stays empty until the media step has produced a playable file.
function playerSource(p) {
  if (!p.media) return '';
  return p.playback ? fileURL(p.playback) : `/api/projects/${p.id}/video`;
}

function setSourceMode(mode) {
  sourceMode = mode;
  document.querySelectorAll('[data-source]').forEach((button) => {
    const active = button.dataset.source === mode;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  $('videoSource').hidden = mode !== 'video';
  $('audioSource').hidden = mode !== 'audio_image';
  $('bilibiliSource').hidden = mode !== 'bilibili';
  $('sourceHint').textContent =
    mode === 'bilibili'
      ? '下载视频后继续准备歌词'
      : mode === 'video'
        ? '上传一个带画面的视频文件'
        : '一段音频 + 一张背景图，先合成视频';
  $('create').textContent =
    mode === 'bilibili' ? '下载视频并继续' : mode === 'video' ? '准备视频' : '合成视频并继续';
}

// Step two leads with the retrieved candidates; importing or pasting is the last option.
function setLyricsSource(mode) {
  document.querySelectorAll('[data-lyrics]').forEach((button) => {
    const active = button.dataset.lyrics === mode;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  $('lyricsSearch').hidden = mode !== 'search';
  $('lyricsManual').hidden = mode !== 'manual';
  $('lyricsHint').textContent =
    mode === 'search' ? '联网检索后从结果里挑一个最接近的版本' : '导入或粘贴的歌词会直接用于对齐';
}

function renderLyricsSummary(p) {
  const saved = (p?.lyrics || []).map((line) => line.text);
  $('lyricsSummary').textContent = saved.length ? `已保存 ${saved.length} 行` : '尚未保存';
  const box = $('adoptedLyrics');
  box.hidden = !saved.length;
  if (!saved.length) {
    box.textContent = '';
    return;
  }
  const chosen = lyricKey(saved.join('\n'));
  const match = (p?.candidates?.candidates || []).find((c) => lyricKey(c.text) === chosen);
  box.textContent = match
    ? `当前歌词来自 ${match.provider || '检索结果'}：${match.song} · ${match.artist || '未知歌手'}，共 ${saved.length} 行。可换一个候选，或在「导入或自己粘贴」里修改后重新保存。`
    : `当前歌词：已保存 ${saved.length} 行（自己导入、粘贴或修改过）。换候选会覆盖现有歌词。`;
}

function adoptLyrics(updated, candidate) {
  $('lyrics').value = (updated.lyrics || []).map((line) => line.text).join('\n');
  notify(`已采用「${candidate.song}」的歌词，可继续在导入或粘贴里修改`);
}

function clearBackgroundPreview() {
  if (backgroundURL) URL.revokeObjectURL(backgroundURL);
  backgroundURL = '';
  $('backgroundPreview').hidden = true;
  $('backgroundPreview').removeAttribute('src');
  $('backgroundSummary').textContent = '选择一张图后会在这里预览；字幕叠加在画面下方。';
}

function resetSourceInputs() {
  $('bilibiliURL').value = '';
  $('videoFile').value = '';
  $('videoPath').value = '';
  $('audioFile').value = '';
  $('backgroundFile').value = '';
  $('canvas').value = '';
  $('audioSummary').textContent = '选择音频后会显示时长';
  clearBackgroundPreview();
  setSourceMode('video');
}

function fileSize(bytes) {
  return bytes >= 1048576
    ? (bytes / 1048576).toFixed(1) + ' MB'
    : Math.max(1, Math.round(bytes / 1024)) + ' KB';
}

document.querySelectorAll('[data-source]').forEach((button) => {
  button.onclick = () => setSourceMode(button.dataset.source);
});
document.querySelectorAll('[data-lyrics]').forEach((button) => {
  button.onclick = () => setLyricsSource(button.dataset.lyrics);
});
$('audioFile').onchange = () => {
  const file = $('audioFile').files[0];
  if (!file) {
    $('audioSummary').textContent = '选择音频后会显示时长';
    return;
  }
  const size = fileSize(file.size);
  $('audioSummary').textContent = `${file.name} · ${size} · 读取时长…`;
  const probe = new Audio(),
    url = URL.createObjectURL(file);
  probe.preload = 'metadata';
  probe.onloadedmetadata = () => {
    $('audioSummary').textContent = `${file.name} · ${size} · ${probe.duration.toFixed(1)} 秒`;
    URL.revokeObjectURL(url);
  };
  probe.onerror = () => {
    $('audioSummary').textContent = `${file.name} · ${size} · 浏览器读不到时长，仍可合成`;
    URL.revokeObjectURL(url);
  };
  probe.src = url;
};
$('backgroundFile').onchange = () => {
  const file = $('backgroundFile').files[0];
  if (!file) {
    clearBackgroundPreview();
    return;
  }
  if (backgroundURL) URL.revokeObjectURL(backgroundURL);
  backgroundURL = URL.createObjectURL(file);
  const image = $('backgroundPreview');
  image.hidden = false;
  image.onload = () => {
    $('backgroundSummary').textContent =
      `${file.name} · ${image.naturalWidth} × ${image.naturalHeight} · ${fileSize(file.size)}`;
  };
  image.src = backgroundURL;
};
async function listProjects() {
  const list = await api('/projects');
  const options = list.map((p) => {
    const o = document.createElement('option');
    o.value = p.id;
    o.textContent = (p.song || '未命名歌曲') + ' · ' + new Date(p.created * 1000).toLocaleString();
    return o;
  });
  $('projectList').replaceChildren(new Option('打开项目…', ''), ...options);
  if (project) $('projectList').value = project.id;
}

function adoptRuby(previous, next) {
  if (next.ruby && Object.keys(next.ruby).length) {
    next.rubyMode = next.style?.ruby_mode || null;
  } else if (previous?.ruby && previous.rubyMode) {
    next.ruby = previous.ruby;
    next.rubyMode = previous.rubyMode;
  } else {
    next.ruby = next.ruby || {};
    next.rubyMode = null;
  }
  return next;
}

function rubyFor(style) {
  if (!project || style.ruby_mode === 'none' || project.rubyMode !== style.ruby_mode) return {};
  return project.ruby || {};
}

function cleanSingerStyles(list) {
  return (Array.isArray(list) ? list : []).map(({ name, base, highlight }) => ({
    name,
    base,
    highlight,
  }));
}

function renderSingerStyles() {
  const box = $('singerStyleList');
  $('singerStyles').hidden = singerStyles.length < 2;
  box.replaceChildren();
  if (singerStyles.length < 2) return;
  for (const preset of singerStyles) {
    const row = document.createElement('div');
    row.className = 'singer-row';
    const name = document.createElement('strong');
    name.textContent = preset.name;
    row.append(name);
    for (const [key, label] of [
      ['base', '未唱'],
      ['highlight', '已唱'],
    ]) {
      const wrap = document.createElement('label');
      const caption = document.createElement('span');
      caption.textContent = label;
      const input = document.createElement('input');
      input.type = 'color';
      input.value = preset[key];
      input.setAttribute('aria-label', `${preset.name} ${label}颜色`);
      input.oninput = () => {
        preset[key] = input.value;
        overlayPlan = null;
        drawStylePreview();
      };
      wrap.append(caption, input);
      row.append(wrap);
    }
    box.append(row);
  }
}

function setSingerStyles(list, force = false) {
  const next = cleanSingerStyles(list);
  const signature = (items) => items.map((item) => item.name).join('\u0001');
  if (!force && signature(next) === signature(singerStyles)) return;
  singerStyles = next;
  renderSingerStyles();
}

function updateSingerHint() {
  const hint = $('singerHint');
  const names = splitSingers($('artist').value || '');
  hint.hidden = names.length < 2;
  hint.textContent =
    names.length < 2
      ? ''
      : `检测到 ${names.length} 位歌手：${names.join('、')}。多歌手模式已开启：在「字幕设计 → 歌手样式」为每位歌手设置唱句配色，在「歌词同步」为每句选择歌手；LRC 中已标注歌手的句子会自动填入。`;
}

function applyProject(p, refresh = true) {
  const busyChanged = project?.busy !== p.busy;
  const previousRuby = project ? { ruby: project.ruby, rubyMode: project.rubyMode } : null;
  project = p;
  adoptRuby(previousRuby, project);
  const serverNames = cleanSingerStyles(p.style?.singers)
    .map((item) => item.name)
    .join('\u0001');
  if (serverNames !== singerStyles.map((item) => item.name).join('\u0001')) {
    setSingerStyles(p.style?.singers, true);
  }
  overlayPlan = null;
  const cues = p.render_cues || [];
  const cueSnapshot = JSON.stringify(cues);
  if (cueSnapshot !== renderCueSnapshot) {
    renderCueSnapshot = cueSnapshot;
    renderCues = cues;
  }
  $('workspace').hidden = false;
  document.querySelector('.statusbar').hidden = false;
  $('export').disabled = p.busy;
  $('exportStatus').textContent = p.error || (p.busy ? stages[p.stage] || '正在处理…' : '');
  $('projectTitle').textContent = (p.song || '未命名歌曲') + (p.artist ? ' · ' + p.artist : '');
  $('stage').textContent = stages[p.stage] || p.stage;
  $('stage').className = p.busy ? 'busy' : '';
  $('error').hidden = !p.error;
  $('error').textContent = p.error || '';
  $('logs').textContent = p.events
    .map((e) => new Date(e.time * 1000).toLocaleTimeString() + ' ' + e.message)
    .join('\n');
  document.querySelectorAll('#workspace button:not([data-tab])').forEach((button) => {
    if (p.busy || refresh || busyChanged) button.disabled = p.busy;
  });
  $('lineTranslation').disabled = p.busy;
  if (refresh) {
    timeline = p.timeline || null;
    overlayPlan = null;
  }
  if (refresh || busyChanged) {
    renderLines();
    renderUnits();
  }
  if (refresh) {
    drawWave();
    renderDiagnostics();
  }
  renderAlignmentStatus(project, timeline);
  renderCandidates(project, { flush, applyProject, onAdopt: adoptLyrics });
  renderLyricsSummary(project);
  renderArtifacts(project);
  refreshSteps();
  if (timeline) $('timelineDownload').href = fileURL('timeline.json');
}

function refreshSteps() {
  const steps = project?.workflow?.steps || [];
  $('openExport').disabled = !steps[3]?.available;
  document.querySelectorAll('[data-step]').forEach((b) => {
    const i = Number(b.dataset.step);
    b.disabled = i > 1 && !steps[i - 1]?.available;
    b.classList.toggle('active', i === currentStep);
    b.setAttribute('aria-current', i === currentStep ? 'step' : 'false');
  });
  document.querySelectorAll('[data-next]').forEach((b) => {
    const i = Number(b.dataset.next);
    b.disabled = !!project?.busy || (i > 1 && !steps[i - 1]?.available);
  });
  $('create').disabled = navigating || !!project?.busy;
  $('saveInfo').hidden = !project;
  $('saveInfo').disabled = !!project?.busy;
  $('retryMedia').hidden = !project;
  $('retryMedia').disabled = !!project?.busy;
  $('mediaSummary').textContent = project?.media
    ? `${project.media.duration.toFixed(1)} 秒 · ${
        project.media_source?.kind === 'audio_image' ? '音频 + 背景图已合成' : '视频已就绪'
      }`
    : '';
  const source = project?.media_source;
  $('downloadStatus').textContent =
    source?.kind === 'bilibili'
      ? project.error ||
        (project.busy
          ? project.events.at(-1)?.message || '等待下载…'
          : project.media
            ? '下载与素材准备已完成，可以确认歌词'
            : '点击下载视频并继续')
      : '';
  $('sourceCurrent').hidden = !source;
  $('sourceCurrent').textContent = source
    ? `当前素材：${source.kind === 'bilibili' ? 'B站视频' : source.kind === 'audio_image' ? '音频 + 背景图' : '视频'} · ${project.video_name || '未命名'}`
    : '';
  $('lyricsSummary').textContent = project?.lyrics?.length
    ? `已保存 ${project.lyrics.length} 行`
    : '尚未保存';
  $('searchLyrics').textContent =
    project?.busy && project?.task === 'search' ? '正在检索…' : '搜索歌词';
  $('searchLyrics').disabled = !!project?.busy;
  $('renderSnapshot').textContent = timeline
    ? `${timeline.lines.length} 行歌词 · 时间轴已保存`
    : '';
}
async function showStep(step) {
  if (step > 1 && !project?.workflow?.steps?.[step - 1]?.available) {
    notify('请先完成前一步');
    return;
  }
  await flush();
  currentStep = step;
  document.querySelector('aside').scrollTop = 0;
  document.querySelectorAll('.step-panel').forEach((p) => (p.hidden = p.id !== 'step' + step));
  refreshSteps();
  if (step === 4) {
    drawStylePreview();
    if ($('video').paused && $('video').currentTime === 0) seekFirstLyric();
  }
  if (project) {
    sessionStorage.setItem('ktvWorkflow', project.id);
    sessionStorage.setItem('ktvStep', String(step));
  }
  window.scrollTo({
    top: 0,
    behavior: 'smooth',
  });
}

async function navigateTo(action) {
  if (navigating) return;
  const editor = document.querySelector('aside');
  navigating = true;
  $('projectList').disabled = $('newWorkflow').disabled = true;
  refreshSteps();
  try {
    await flush();
    if (dirty) return;
    editor.inert = !$('subtitleStyle').querySelector(':invalid');
    if (styleSave) await styleSave;
    if (hasStyleChanges()) await saveStyle();
    await action();
  } finally {
    navigating = false;
    editor.inert = false;
    $('projectList').disabled = $('newWorkflow').disabled = false;
    $('projectList').value = project?.id || '';
    refreshSteps();
  }
}

const diagnosticsPanel = $('diagnostics').closest('details');
function renderDiagnostics() {
  if (diagnosticsPanel.open) {
    const text = JSON.stringify(timeline?.diagnostics || {}, null, 2);
    const limit = 8000;
    $('diagnostics').textContent =
      text.length <= limit ? text : text.slice(0, limit) + '\n… 完整数据见时间轴 JSON';
  }
}
diagnosticsPanel.addEventListener('toggle', renderDiagnostics);

async function requestProject(pid, etag = null) {
  const response = await fetch('/api/projects/' + pid, {
    cache: 'no-store',
    headers: etag ? { 'If-None-Match': etag } : {},
  });
  if (response.status === 304) return null;
  const snapshot = await response.json();
  if (!response.ok) throw new Error(snapshot.detail || '无法读取工程');
  return { snapshot, etag: response.headers.get('ETag') };
}

async function loadProject(pid) {
  const { snapshot, etag } = await requestProject(pid);
  selected = null;
  peaks = null;
  applyProject(snapshot);
  projectETag = etag;
  $('saveState').textContent = '已连接';
  playbackFailed = false;
  playbackRequested = false;
  currentPlayback = project.playback || '';
  resetSourceInputs();
  $('videoPath').value = project.media_source?.kind === 'audio_image' ? '' : project.video;
  if (project.media_source?.kind === 'audio_image') setSourceMode('audio_image');
  if (project.media_source?.kind === 'bilibili') {
    setSourceMode('bilibili');
    $('bilibiliURL').value = project.media_source.url;
  }
  $('video').pause();
  if (project.media) $('video').src = playerSource(project);
  else $('video').removeAttribute('src');
  updatePreviewCanvas();
  $('lyrics').value = (project.lyrics || project.timeline?.lines || [])
    .map((l) => l.text)
    .join('\n');
  for (const key of ['song', 'artist', 'language']) $(key).value = project[key];
  setSingerStyles(project.style?.singers, true);
  updateSingerHint();
  $('querySong').value = project.song || '';
  $('queryArtist').value = project.artist || '';
  setLyricsSource('search');
  const opts = timeline?.diagnostics?.alignment_options || {};
  $('vocalStart').value = opts.vocal_start ?? '';
  $('vocalEnd').value = opts.vocal_end ?? '';
  for (const key of [...subtitleTextFields, ...subtitleNumberFields])
    $(key).value = project.style[key];
  for (const key of subtitleCheckFields) $(key).checked = project.style[key];
  $('rubySizeSlider').value = project.style.ruby_size;
  if (project.style.mode === 'single') $('double_layout').value = 'single';
  savedStyleSnapshot = JSON.stringify(styleValues());
  overlayPlan = null;
  $('projectList').value = pid;
  updateModelHint();
  void loadWave();
}
async function loadWave() {
  if (!project?.media) return;
  const pid = project.id;
  let waveform = null;
  try {
    const response = await fetch(fileURL('waveform.json'));
    if (response.ok) waveform = await response.json();
  } catch {
    // The player still works without a waveform.
  }
  if (project?.id !== pid) return;
  peaks = waveform;
  drawWave();
}

function markDirty() {
  overlayPlan = null;
  drawWave();
  dirty = true;
  $('saveState').textContent = '有修改，正在自动保存…';
  clearTimeout(saveTimer);
  saveTimer = setTimeout(handler(flush), 700);
}
async function flush() {
  clearTimeout(saveTimer);
  if (saving) {
    await saving;
    return flush();
  }
  if (!dirty || !timeline) return;
  const problem = timelineProblem(timeline);
  if (problem) {
    $('saveState').textContent = `还没保存：${problem}`;
    notify(problem);
    return;
  }
  const snapshot = structuredClone(timeline);
  dirty = false;
  saving = (async () => {
    try {
      const p = await api(`/projects/${project.id}/timeline`, 'PUT', {
        revision: project.revision,
        timeline: snapshot,
      });
      adoptRuby(project, p);
      project = p;
      if (!dirty) {
        // The edit API keeps row order. Keep the objects referenced by the open editor.
        const lines = timeline.lines;
        p.timeline.lines.forEach((savedLine, i) => {
          const line = lines[i],
            units = line.units;
          savedLine.units.forEach((savedUnit, j) => Object.assign(units[j], savedUnit));
          Object.assign(line, savedLine, { units });
        });
        Object.assign(timeline, p.timeline, { lines });
        overlayPlan = null;
        drawWave();
        $('saveState').textContent = '已自动保存';
        renderDiagnostics();
      } else timeline.revision = p.revision;
    } catch (e) {
      dirty = true;
      $('saveState').textContent = '保存失败，请修正时间后重试';
      throw e;
    } finally {
      saving = false;
    }
  })();
  await saving;
  if (dirty) await flush();
}

function styleValues() {
  const style = { ...project.style, auto_complete: true, mode: 'double', lead: 0 };
  style.singers = cleanSingerStyles(singerStyles);
  for (const key of subtitleTextFields) style[key] = $(key).value;
  if (style.double_layout === 'single') {
    style.mode = 'single';
    style.double_layout = 'center';
  }
  style.interlude_text = style.interlude_text.trim().replace(/\s+/gu, ' ');
  for (const key of subtitleNumberFields) {
    const input = $(key);
    if (input.validity.valid) style[key] = input.valueAsNumber;
  }
  for (const key of subtitleCheckFields) style[key] = $(key).checked;
  return style;
}
function hasStyleChanges() {
  return (
    !!project &&
    ($('subtitleStyle').querySelector(':invalid') ||
      JSON.stringify(styleValues()) !== savedStyleSnapshot)
  );
}
async function saveStyle() {
  while (styleSave) await styleSave;
  const invalid = $('subtitleStyle').querySelector(':invalid');
  if (invalid) {
    await showStep(4);
    switchTab(invalid.closest('section').id);
    if ($('exportDialog').open) $('exportDialog').close();
    invalid.reportValidity();
    throw Error('请修正字幕样式中的数值');
  }
  const pid = project.id;
  const style = styleValues();
  styleSave = (async () => {
    const updated = await api(`/projects/${pid}/style`, 'PUT', style);
    if (project?.id === pid) {
      project.style = updated.style;
      project.ruby = updated.ruby || {};
      project.rubyMode = updated.style.ruby_mode || 'none';
      setSingerStyles(updated.style.singers, true);
      overlayPlan = null;
      savedStyleSnapshot = JSON.stringify(styleValues());
    }
  })();
  try {
    await styleSave;
  } finally {
    styleSave = null;
  }
}
$('saveSubtitleStyle').onclick = handler(async () => {
  await saveStyle();
  notify('字幕样式已保存');
});
$('subtitleStyle').addEventListener('input', drawStylePreview);
$('artist').addEventListener('input', updateSingerHint);
$('rubySizeSlider').addEventListener('input', () => {
  $('ruby_size').value = $('rubySizeSlider').value;
});
$('ruby_mode').addEventListener(
  'change',
  handler(async () => {
    overlayPlan = null;
    const mode = $('ruby_mode').value;
    if (!project || mode === 'none') return;
    const pid = project.id;
    const result = await api(`/projects/${pid}/ruby?mode=${encodeURIComponent(mode)}`, 'POST', {});
    if (project?.id !== pid || $('ruby_mode').value !== mode) return;
    if (result?.ruby) {
      project.ruby = result.ruby;
      project.rubyMode = mode;
      overlayPlan = null;
      drawStylePreview();
    }
  }),
);
const presets = await fetch('/presets.json').then((response) => response.json());
let sampleName = Object.keys(presets)[0];

function switchTab(id) {
  for (const tab of document.querySelectorAll('[data-tab]')) {
    const active = tab.dataset.tab === id;
    tab.setAttribute('aria-pressed', String(active));
    $(tab.dataset.tab).hidden = !active;
  }
}
for (const tab of document.querySelectorAll('[data-tab]')) {
  tab.onclick = () => switchTab(tab.dataset.tab);
}

function seekFirstLyric() {
  const first = timeline?.lines.find(
    (line) => line.start != null && line.display_kind !== 'review',
  );
  if (first && $('video').readyState) {
    $('video').currentTime = first.start + 0.48 * (first.end - first.start);
  }
}

function applyPreset(preset) {
  for (const [key, value] of Object.entries(preset)) {
    if (key === 'mode') continue;
    if (typeof value === 'boolean') $(key).checked = value;
    else $(key).value = value;
  }
  if (preset.mode === 'single') $('double_layout').value = 'single';
}

function showSample(name) {
  sampleName = name;
  for (const button of $('sampler').querySelectorAll('button')) {
    button.setAttribute('aria-pressed', String(button.dataset.preset === name));
  }
  paintStyleSample($('stylePreview').getContext('2d'), presets[name]);
}

for (const gallery of document.querySelectorAll('.gallery')) {
  for (const [name, preset] of Object.entries(presets)) {
    const button = document.createElement('button');
    button.dataset.preset = name;
    button.setAttribute('aria-label', name);
    button.title = name + ' · ' + preset.font;
    const canvas = document.createElement('canvas');
    canvas.width = 380;
    canvas.height = 164;
    button.append(canvas);
    gallery.append(button);
    button.onclick = () => {
      if (gallery.id !== 'stylePreset') {
        showSample(name);
        return;
      }
      applyPreset(preset);
      drawStylePreview();
    };
  }
}
const presetButtons = $('stylePreset').querySelectorAll('button');
function paintGallery() {
  for (const button of document.querySelectorAll('[data-preset]')) {
    const name = button.dataset.preset;
    paintPresetSwatch(button.firstElementChild.getContext('2d'), name, presets[name]);
  }
  showSample(sampleName);
  overlayPlan = null;
}
paintGallery();
document.fonts.ready.then(paintGallery);
document.fonts.addEventListener('loadingdone', paintGallery);
$('sizeSlider').oninput = () => {
  $('size').value = $('sizeSlider').value;
};
$('video').addEventListener('loadedmetadata', () => {
  if (currentStep === 4 && $('video').currentTime === 0) seekFirstLyric();
});
$('overlayEnabled').onchange = () => {
  $('stylePreview').style.visibility = $('overlayEnabled').checked ? 'visible' : 'hidden';
  overlayPlan = null;
};

async function task(action, options = {}) {
  const pid = project.id;
  await flush();
  if (dirty || project?.id !== pid) return;
  if (['align', 'complete'].includes(action)) options = alignmentOptions();
  if (action === 'export') await saveStyle();
  const step = {
    media: 1,
    search: 2,
    align: 3,
    segment: 3,
    complete: 3,
    export: 4,
  }[action];
  const updated = await api(
    step ? `/workflows/${pid}/steps/${step}` : `/projects/${pid}/tasks`,
    'POST',
    { action, options },
  );
  if (project?.id === pid) applyProject(updated, false);
}

function drawStylePreview() {
  if (!project || currentStep !== 4) return;
  overlayPlan = null;
  const style = styleValues();
  $('sizeSlider').value = style.size;
  $('rubySizeSlider').value = style.ruby_size;
  const rubyOff = style.ruby_mode === 'none';
  $('ruby_size').disabled = rubyOff;
  $('rubySizeSlider').disabled = rubyOff;
  document.querySelector('output[for="spacing"]').value = style.spacing;
  document.querySelector('output[for="position"]').value = Math.round(style.position * 100) + '%';
  $('effect_color').disabled = style.subtitle_effect === 'plain';
  $('count_in_style').disabled = !style.count_in;
  for (const button of presetButtons) {
    const matches = Object.entries(presets[button.dataset.preset]).every(
      ([key, value]) => style[key] === value,
    );
    button.setAttribute('aria-pressed', String(matches));
  }
  const cues = project.render_cues || [];
  const summary = [];
  if (style.count_in) {
    const entries = cues.filter((cue) => cue.kind === 'count_in' && cue.text === '3').length;
    summary.push(entries ? `将在 ${entries} 处入唱前倒数 3 秒` : '这首歌暂无适合倒数的入唱点');
  }
  if (style.title_card) {
    summary.push(
      cues.some((cue) => cue.kind === 'title_card') ? '片头会显示歌曲信息' : '无歌曲信息或前奏太短',
    );
  }
  if (style.interlude_text) {
    const breaks = cues.filter((cue) => cue.kind === 'interlude').length;
    summary.push(breaks ? `将在 ${breaks} 处长间奏显示提示` : '暂无可显示提示的长间奏');
  }
  const info = $('renderCueSummary');
  info.hidden = !summary.length;
  info.textContent = summary.length ? `${summary.join('。')}。` : '';
}

function drawOverlay() {
  requestAnimationFrame(drawOverlay);
  const canvas = $('overlay');
  if (!timeline || !$('overlayEnabled').checked) {
    if (lastOverlayTime !== null) {
      canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
      lastOverlayTime = null;
    }
    return;
  }
  const now = $('video').currentTime;
  const cues = renderCues;
  if (overlayPlan && now === lastOverlayTime && cues === lastOverlayCues) return;
  if (!overlayPlan) {
    const style = styleValues();
    overlayPlan = { style, lines: buildOverlayPlan(timeline, style, rubyFor(style)) };
  }
  lastOverlayTime = now;
  lastOverlayCues = cues;
  const { style, lines } = overlayPlan;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  setSubtitleFont(ctx, style);
  for (const line of lines) {
    if (now >= line.start && now < line.end) paintOverlayLine(ctx, line, style, now);
  }
  if (cues) paintRenderCues(ctx, cues, now, style);
}
$('create').onclick = handler(() =>
  navigateTo(async () => {
    const data = new FormData();
    for (const key of ['song', 'artist', 'language']) data.append(key, $(key).value);
    let p;
    if (sourceMode === 'bilibili') {
      const url = $('bilibiliURL').value.trim();
      if (!url) throw Error('请先输入 B站视频链接或 BV号');
      p = await api('/bilibili', 'POST', {
        url,
        song: $('song').value,
        artist: $('artist').value,
        language: $('language').value,
      });
    } else if (sourceMode === 'audio_image') {
      const audio = $('audioFile').files[0],
        background = $('backgroundFile').files[0];
      if (!audio) throw Error('请先选择音频文件');
      if (!background) throw Error('请先选择背景图');
      data.append('audio', audio);
      data.append('background', background);
      data.append('canvas', $('canvas').value);
      p = await api('/upload', 'POST', data);
    } else if ($('videoFile').files[0]) {
      data.append('video', $('videoFile').files[0]);
      p = await api('/upload', 'POST', data);
    } else if ($('videoPath').value.trim()) {
      p = await api('/projects', 'POST', {
        video: $('videoPath').value.trim(),
        song: $('song').value,
        artist: $('artist').value,
        language: $('language').value,
      });
    } else throw Error('请选择视频文件，或切换到「音频 + 背景图」');
    // Submit the job before refreshing the surrounding views: a failed view
    // update must not leave the project sitting at "created" with no task.
    await loadProject(p.id);
    if (sampleName !== Object.keys(presets)[0]) {
      applyPreset(presets[sampleName]);
      await saveStyle();
    }
    await task('media');
    await listProjects();
    await showStep(1);
  }),
);
$('projectList').onchange = handler(() => {
  const pid = $('projectList').value;
  return navigateTo(async () => {
    if (!pid || pid === project?.id) return;
    await loadProject(pid);
    await showStep(project.workflow?.recommended_step || 1);
  });
});
document
  .querySelectorAll('[data-task]')
  .forEach((b) => (b.onclick = handler(() => task(b.dataset.task))));
$('searchLyrics').onclick = handler(async () => {
  if (!project) return;
  const song = $('querySong').value.trim(),
    artist = $('queryArtist').value.trim();
  if (!song) throw Error('请先填写检索用的歌名');
  await flush();
  if (song !== project.song || artist !== project.artist) {
    applyProject(
      await api(`/workflows/${project.id}/information`, 'PUT', {
        song,
        artist,
        language: project.language,
      }),
    );
    $('song').value = song;
    $('artist').value = artist;
    updateSingerHint();
  }
  await task('search');
  notify('正在联网检索歌词，结果按原 MV 的时长比较');
});
for (const id of ['querySong', 'queryArtist'])
  $(id).onkeydown = (event) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    $('searchLyrics').click();
  };
$('lyricsFile').onchange = handler(async () => {
  const file = $('lyricsFile').files[0];
  if (!file) return;
  const data = new FormData();
  data.append('file', file);
  const result = await api('/lyrics/import', 'POST', data);
  $('lyrics').value = result.text;
  notify('已导入，请确认并保存歌词');
});
$('useLyrics').onclick = handler(async () => {
  await flush();
  const updated = await api(`/projects/${project.id}/lyrics`, 'POST', {
    text: $('lyrics').value,
  });
  applyProject(updated);
  $('lyrics').value = updated.lyrics.map((line) => line.text).join('\n');
  notify('歌词已保存');
});
$('undo').onclick = handler(async () => {
  await flush();
  applyProject(await api(`/projects/${project.id}/undo`, 'POST', {}));
  notify('已撤销最近一次修改');
});
$('addLine').onclick = () => {
  if (!timeline) {
    notify('请先导入歌词并完成一次对齐');
    return;
  }
  const id = crypto.randomUUID().replaceAll('-', '').slice(0, 12);
  timeline.lines.push({
    id,
    text: '新增歌词',
    normalized: '新增歌词',
    singer: '',
    language: project.language === 'auto' ? 'zh' : project.language,
    source_line: timeline.lines.length,
    start: null,
    end: null,
    units: [],
    flags: ['needs_review'],
  });
  selected = id;
  markDirty();
  renderLines();
  renderUnits();
};
$('shift').onclick = handler(async () => {
  await flush();
  applyProject(
    await api(`/projects/${project.id}/shift`, 'POST', {
      seconds: Number($('shiftSeconds').value),
      revision: project.revision,
    }),
  );
  notify('时间轴已平移');
});
$('segment').onclick = handler(async () => {
  const ids = [...document.querySelectorAll('.segmentCheck:checked')].map((c) => c.dataset.lineid);
  await task('segment', {
    start: Number($('segmentStart').value),
    end: Number($('segmentEnd').value),
    line_ids: ids,
  });
});

function renderOptions() {
  const options = {
    crf: Number($('crf').value),
    preset: $('preset').value,
    off_vocal: $('offVocal').checked,
  };
  if ($('resolution').value) {
    [options.width, options.height] = $('resolution').value.split('x').map(Number);
  }
  return options;
}
function updatePreviewCanvas() {
  const player = $('playerBox');
  const video = $('video');
  const output = $('resolution').value;
  const media = project?.media;
  if (!media) {
    player.style.removeProperty('--ratio');
    $('dimensions').textContent = '';
    return;
  }
  const videoWidth = video.videoWidth || media.width || 1280;
  const videoHeight = video.videoHeight || media.height || 720;
  const [width, height] = output
    ? output.split('x').map(Number)
    : automaticPreviewSize(videoWidth, videoHeight);
  const canvas = $('overlay');
  const logical = subtitleCanvas(width, height);
  player.style.setProperty('--ratio', width / height);
  $('dimensions').textContent = width + ' × ' + height;
  if (canvas.width !== logical.width || canvas.height !== logical.height) {
    canvas.width = logical.width;
    canvas.height = logical.height;
    overlayPlan = null;
  }
}
$('resolution').onchange = updatePreviewCanvas;
$('openExport').onclick = handler(async () => {
  await flush();
  if (dirty) return;
  $('exportDialog').showModal();
});
$('closeExport').onclick = () => $('exportDialog').close();
$('export').onclick = handler(async () => {
  try {
    await task('export', renderOptions());
  } catch (error) {
    $('exportStatus').textContent = error.message;
    throw error;
  }
});
window.addEventListener('beforeunload', (e) => {
  if (dirty || saving || styleSave || hasStyleChanges()) {
    e.preventDefault();
    e.returnValue = '';
  }
});
async function poll() {
  if (!project || polling || dirty || saving || styleSave || navigating) return;
  const before = project;
  const pid = before.id;
  polling = true;
  try {
    const result = await requestProject(pid, projectETag);
    if (dirty || saving || styleSave || navigating || project !== before) return;
    const p = result?.snapshot || before;
    if (result) {
      if (p.revision < before.revision) return;
      applyProject(p, p.revision !== before.revision);
      projectETag = result.etag;
      // A completed video download or audio/image composition advances to lyrics.
      if (
        currentStep === 1 && before.busy && !p.busy && !p.error && p.media && p.task === 'media'
      ) {
        await showStep(2);
        notify('素材已就绪，请从候选歌词里挑一个版本，或导入自己粘贴');
      }
    }
    if ($('saveState').textContent.startsWith('连接中断')) $('saveState').textContent = '已连接';
    if (!peaks && p.media) await loadWave();
    if (navigating || project?.id !== pid) return;
    if (p.media && !$('video').getAttribute('src')) $('video').src = playerSource(p);
    if (p.playback && currentPlayback !== p.playback) {
      currentPlayback = p.playback;
      $('video').src = fileURL(p.playback);
      playbackFailed = false;
    }
    if (playbackFailed && !playbackRequested && !p.busy) {
      playbackRequested = true;
      await task('playback');
    }
  } catch (e) {
    if (!navigating && project?.id === pid) $('saveState').textContent = '连接中断，正在重试';
  } finally {
    polling = false;
  }
}
handler(async () => {
  await listProjects();
  const h = await api('/health');
  locatorReady = !!h.locator_ready;
  updateModelHint();
  renderHealth(h);
  setInterval(poll, 1500);
  requestAnimationFrame(drawOverlay);
  const last = sessionStorage.getItem('ktvWorkflow');
  if (last) {
    try {
      await navigateTo(async () => {
        await loadProject(last);
        await showStep(
          Number(sessionStorage.getItem('ktvStep')) || project.workflow.recommended_step,
        );
      });
    } catch {
      sessionStorage.removeItem('ktvWorkflow');
    }
  }
})();

$('video').onerror = () => {
  if (!currentPlayback) {
    playbackFailed = true;
    notify('当前浏览器不支持输入编码，正在准备兼容播放副本…');
  } else notify('浏览器播放副本失败，请查看处理日志。');
};

function alignmentOptions() {
  return {
    vocal_start: $('vocalStart').value === '' ? null : Number($('vocalStart').value),
    vocal_end: $('vocalEnd').value === '' ? null : Number($('vocalEnd').value),
  };
}

function updateModelHint() {
  $('modelHint').textContent = locatorReady
    ? 'Kim 人声提取 → 歌词识别 → TIFA 同步'
    : '识别组件未安装，请按安装说明准备。';
  $('modelHint').closest('details').open = !locatorReady && !timeline;
}

document
  .querySelectorAll('[data-step],[data-next]')
  .forEach((b) => (b.onclick = handler(() => showStep(Number(b.dataset.step || b.dataset.next)))));
$('newWorkflow').onclick = handler(() =>
  navigateTo(async () => {
    project = null;
    projectETag = null;
    timeline = null;
    selected = null;
    peaks = null;
    $('video').pause();
    $('video').removeAttribute('src');
    updatePreviewCanvas();
    $('workspace').hidden = true;
    document.querySelector('.statusbar').hidden = true;
    $('projectTitle').textContent = '字幕试映';
    showSample(Object.keys(presets)[0]);
    drawWave();
    $('projectList').value = '';
    for (const key of ['song', 'artist']) $(key).value = '';
    setSingerStyles([]);
    updateSingerHint();
    resetSourceInputs();
    $('language').value = 'auto';
    sessionStorage.removeItem('ktvWorkflow');
    sessionStorage.removeItem('ktvStep');
    await showStep(1);
  }),
);
$('saveInfo').onclick = handler(async () => {
  await flush();
  applyProject(
    await api(`/workflows/${project.id}/information`, 'PUT', {
      song: $('song').value,
      artist: $('artist').value,
      language: $('language').value,
    }),
  );
  notify('歌曲信息已保存，查询结果将在重新查询后更新');
});

initSettings({ onHealth: renderHealth });
