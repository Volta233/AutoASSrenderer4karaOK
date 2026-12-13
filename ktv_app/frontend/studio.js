import { $, handler } from './ui.js';

const icons = {
  folder: 'M2 6a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2z M2 10h20',
  plus: 'M5 12h14M12 5v14',
  minus: 'M5 12h14',
  settings:
    'M9 3l1-1h4l1 3 2 1 3-.3 2 4-2.3 2v2l2 2-2 3-3-.2-2 1.3L14 22h-4l-1-2.8-2-1.1-3 .4-2-3.6 2-2v-2l-2-2 2-3.5 3 .4 2-1z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
  export: 'M12 16V3m-5 5 5-5 5 5M4 14v5q0 2 2 2h12q2 0 2-2v-5',
  film: 'M4 4h16q1 0 1 1v14q0 1-1 1H4q-1 0-1-1V5q0-1 1-1z M3 8h18M8 4l2 4m4-4 2 4M10 12v5l5-2.5z',
  lyrics: 'M4 5h16M4 10h10M4 15h6M19 10v8a3 2.5 0 1 1-3-2.5h3m0-5.5 3 1',
  wave: 'M2 10v4m4-8v12m4-15v18m4-13v8m4-11v14m4-9v4',
  text: 'M4 8V5h16v3M12 5v14m-4 0h8',
  eye: 'M2 12Q12-3 22 12 12 27 2 12z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  prev: 'M5 5v14M19 5 8 12l11 7z',
  next: 'M19 5v14M5 5l11 7-11 7z',
  play: 'M6 4v16l13-8z',
  pause: 'M6 5h3v14H6zM15 5h3v14h-3z',
  sound: 'M3 9h4l5-4v14l-5-4H3z M16 9q3 3 0 6m3-9q6 6 0 12',
  muted: 'M3 9h4l5-4v14l-5-4H3z M16 9l6 6m0-6-6 6',
  expand: 'M3 9V3h6m6 0h6v6m0 6v6h-6M9 21H3v-6',
  upload: 'M12 18V7m-4 4 4-4 4 4M6 18a5 5 0 0 1-1-10 7 7 0 0 1 14 2 4 4 0 0 1 0 8',
  save: 'M4 4h13l3 3v13H4zM8 4v6h8V4m-8 16v-6h8v6',
  close: 'M5 5l14 14m0-14L5 19',
};

function drawIcon(element, name) {
  const fill = ['play', 'pause', 'prev', 'next'].includes(name) ? 'currentColor' : 'none';
  element.innerHTML = `<svg viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7"
    stroke-linecap="round" stroke-linejoin="round" fill="${fill}"><path d="${icons[name]}"/></svg>`;
}

function buttonIcon(id, name, label) {
  const button = $(id);
  drawIcon(button.firstElementChild, name);
  button.title = label;
  button.setAttribute('aria-label', label);
}

function clock(time) {
  const ticks = Math.round(time * 100);
  const pad = (value) => String(value).padStart(2, '0');
  return (
    pad(Math.floor(ticks / 6000)) + ':' + pad(Math.floor(ticks / 100) % 60) + '.' + pad(ticks % 100)
  );
}

function paintTracks(canvas, duration, peaks, lines) {
  const width = canvas.clientWidth;
  if (!width || !duration) return;
  const scale = Math.min(2, devicePixelRatio, 16000 / width);
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(canvas.clientHeight * scale);
  const ctx = canvas.getContext('2d');
  ctx.scale(scale, scale);
  const pixels = width / duration;
  const interval =
    [1, 2, 5, 10, 15, 30, 60, 120, 300].find((step) => pixels * step >= 65) ||
    Math.ceil(65 / pixels);
  ctx.font = '11px Consolas, monospace';
  for (let index = 0; index * interval < duration * 5; index++) {
    const time = (index * interval) / 5;
    const left = time * pixels;
    ctx.fillStyle = '#52525f';
    ctx.fillRect(left, index % 5 ? 19 : 15, 1, index % 5 ? 4 : 8);
    if (index % 5 === 0) {
      ctx.fillStyle = '#a8a7b4';
      ctx.fillText(clock(time).split('.')[0], left + 3, 12);
    }
  }
  ctx.fillStyle = '#212127';
  ctx.fillRect(0, 29, width, 30);
  ctx.font = '12px "Microsoft YaHei",sans-serif';
  for (const line of lines) {
    if (line.start == null || line.end == null) continue;
    const left = line.start * pixels;
    const length = Math.max(1, (line.end - line.start) * pixels - 2);
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(left, 29, length, 30, 4);
    ctx.clip();
    ctx.fillStyle = '#503e79';
    ctx.fill();
    ctx.fillStyle = '#e4d9ff';
    if (length > 15) ctx.fillText(line.text, left + 6, 48);
    ctx.restore();
  }
  ctx.fillStyle = '#183439';
  ctx.fillRect(0, 65, width, 50);
  if (!peaks?.peaks.length) return;
  ctx.fillStyle = '#54b8b3';
  const samples = peaks.peaks;
  const stride = Math.max(1, Math.ceil((samples.length / width) * 2));
  const sampleWidth = (peaks.duration * pixels) / samples.length;
  for (let index = 0; index < samples.length; index += stride) {
    let height = 0.6;
    for (let offset = index; offset < Math.min(index + stride, samples.length); offset++) {
      height = Math.max(height, Math.min(24, samples[offset] * 24));
    }
    ctx.fillRect(
      peaks.origin * pixels + index * sampleWidth,
      90 - height,
      Math.max(1, sampleWidth * stride - 1),
      2 * height,
    );
  }
}

export function initStudio(getState, updatePreviewCanvas) {
  document.querySelectorAll('[data-icon]').forEach((node) => drawIcon(node, node.dataset.icon));
  const video = $('video');
  const wave = $('wave');
  const scroll = $('trackScroll');
  const zoom = $('zoom');
  $('toggleTimeline').onclick = (event) => {
    const button = event.currentTarget;
    button.setAttribute('aria-expanded', String(button.getAttribute('aria-expanded') !== 'true'));
  };
  const toggle = handler(async () => {
    if (!video.paused) video.pause();
    else if (video.hasAttribute('src')) await video.play();
  });
  const jump = (forward) => {
    const times =
      getState()
        .timeline?.lines.map((line) => line.start)
        .filter(Number.isFinite) || [];
    const time = forward
      ? times.find((start) => start > video.currentTime + 0.05)
      : times.reverse().find((start) => start < video.currentTime - 0.25);
    if (Number.isFinite(video.duration)) video.currentTime = time ?? (forward ? video.duration : 0);
  };
  $('previousLine').onclick = () => jump(false);
  $('nextLine').onclick = () => jump(true);
  $('play').onclick = toggle;
  video.onclick = toggle;
  video.onplay = () => buttonIcon('play', 'pause', '暂停');
  video.onpause = () => buttonIcon('play', 'play', '播放');
  $('rate').onchange = () => {
    video.playbackRate = Number($('rate').value);
  };
  $('mute').onclick = () => {
    video.muted = !video.muted;
    buttonIcon('mute', video.muted ? 'muted' : 'sound', video.muted ? '取消静音' : '静音');
  };
  const fullscreen = handler(async () => {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await $('playerBox').requestFullscreen();
  });
  $('fullscreen').onclick = fullscreen;
  video.ondblclick = fullscreen;
  document.addEventListener('keydown', (event) => {
    if (event.target !== document.body || event.code !== 'Space' || $('transport').hidden) return;
    event.preventDefault();
    toggle();
  });
  const seek = (event) => {
    const rect = wave.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    if (Number.isFinite(video.duration)) video.currentTime = ratio * video.duration;
  };
  wave.onpointerdown = (event) => {
    wave.setPointerCapture(event.pointerId);
    seek(event);
  };
  wave.onpointermove = (event) => {
    if (wave.hasPointerCapture(event.pointerId)) seek(event);
  };
  wave.onkeydown = (event) => {
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    video.currentTime += event.key === 'ArrowLeft' ? -0.1 : 0.1;
  };
  function updateHead() {
    if (!video.duration) return;
    $('time').textContent = clock(video.currentTime);
    const ratio = video.currentTime / video.duration;
    $('playhead').style.left = `calc(${ratio * 100}% - ${ratio * 2}px)`;
    const position = ratio * scroll.scrollWidth;
    if (
      !video.paused &&
      (position < scroll.scrollLeft || position >= scroll.scrollLeft + scroll.clientWidth)
    ) {
      scroll.scrollLeft = position - scroll.clientWidth / 4;
    }
  }
  function redraw() {
    const { project, timeline, peaks } = getState();
    const ready = !!project?.media;
    $('transport').hidden = $('timelinePanel').hidden = !ready;
    $('sampler').hidden = $('stylePreview').hidden = ready;
    if (!ready) return;
    $('duration').textContent = clock(project.media.duration);
    paintTracks(wave, project.media.duration, peaks, timeline?.lines || []);
    updateHead();
  }
  zoom.oninput = () => {
    $('trackContent').style.width = Number(zoom.value) * 100 + '%';
    scroll.scrollLeft =
      ((video.currentTime / video.duration) * Number(zoom.value) - 0.5) * scroll.clientWidth;
  };
  $('zoomIn').onclick = () => {
    zoom.stepUp();
    zoom.oninput();
  };
  $('zoomOut').onclick = () => {
    zoom.stepDown();
    zoom.oninput();
  };
  video.ontimeupdate = updateHead;
  video.onloadedmetadata = () => {
    video.playbackRate = Number($('rate').value);
    updatePreviewCanvas();
    redraw();
  };
  new ResizeObserver(redraw).observe(wave);
  return redraw;
}
