import { roundToEven } from './display-timing.js';
import { lineStyle } from './singers.js';

export function automaticPreviewSize(width, height) {
  const short = Math.min(width, height);
  if (short >= 720) return [width + (width % 2), height + (height % 2)];
  const scale = 720 / short;
  const even = (value) => 2 * Math.floor(roundToEven(value * scale) / 2);
  return [even(width), even(height)];
}

// Mirrors the design canvas and placement in subtitles.py.
export function subtitleCanvas(width, height) {
  return {
    width: Math.max(1280, roundToEven((720 * width) / height)),
    height: Math.max(720, roundToEven((1280 * height) / width)),
  };
}

export function subtitlePlacement(style, slot, width = 1280, height = 720) {
  const center = Math.floor(width / 2);
  const margin = 12 + style.outline + style.shadow;
  if (slot === 'review') {
    return { x: center, y: Math.max(100, style.size + margin), anchor: 2, translationY: null };
  }
  const double = style.mode === 'double';
  const staggered = double && style.double_layout === 'staggered';
  const x = staggered ? (slot === 0 ? 64 : width - 64) : center;
  const anchor = staggered ? (slot === 0 ? 1 : 3) : 2;
  let bottom = height * style.position;
  let step = double ? doubleLineStep(style) : 0;
  let offset = 0;
  if (style.show_translation) {
    offset = translationSize(style) + Math.max(6, style.size * 0.13);
    if (double) step += offset;
  }
  bottom = Math.min(height - margin, Math.max(bottom, step + offset + style.size + margin));
  const y = roundToEven(bottom - (1 - slot) * step);
  return { x, y: roundToEven(y - offset), anchor, translationY: offset ? y : null };
}

function translationSize(style, text = '') {
  const width = [...text].reduce(
    (total, char) => total + (char.charCodeAt(0) < 128 ? 0.85 : 1.1),
    0,
  );
  return Math.max(
    9,
    Math.min(Math.floor(style.size * 0.56), Math.floor(1152 / Math.max(1, width))),
  );
}

export function subtitleLeft(ctx, text, { x, anchor }) {
  return x - (ctx.measureText(text).width * (anchor - 1)) / 2;
}

export function lyricFitScale(text, size, spacing = 0) {
  let width = 0;
  for (const row of text.split('\n')) {
    let rowWidth = 0;
    for (const char of row) {
      const narrow = char.charCodeAt(0) < 128 && !'MW@%'.includes(char);
      rowWidth += narrow ? 0.85 : 1.1;
    }
    width = Math.max(width, rowWidth * size + [...row].length * spacing);
  }
  return Math.max(1, Math.min(100, Math.floor((1136 * 100) / Math.max(1, width))));
}

export function paintTranslation(ctx, text, placement, style) {
  if (!text || placement.translationY === null) return;
  const translationStyle = {
    ...style,
    size: translationSize(style, text),
    spacing: 0,
    bold: false,
    subtitle_effect: 'plain',
    outline: Math.min(2, style.outline),
    shadow: Math.min(1, style.shadow),
  };
  ctx.save();
  setSubtitleFont(ctx, translationStyle);
  paintSubtitle(
    ctx,
    text,
    subtitleLeft(ctx, text, placement),
    placement.translationY,
    translationStyle,
  );
  ctx.restore();
}

const emToWinHeight = {
  'Ma Shan Zheng': 1000 / 1373,
  'ZCOOL KuaiLe': 1000 / 1065,
  'Microsoft YaHei': 2048 / 2703,
};

export function setSubtitleFont(ctx, style, swatch = false) {
  const ratio = swatch ? 1 : (emToWinHeight[style.font] ?? 1);
  const pixels = style.size * ratio;
  ctx.font = `${style.bold ? 'bold ' : ''}${pixels}px "${style.font.replaceAll('"', '')}","Microsoft YaHei",sans-serif`;
  ctx.letterSpacing = `${style.spacing || 0}px`;
  ctx.textBaseline = 'bottom';
  ctx.lineJoin = 'round';
}

export function paintSubtitle(ctx, text, x, y, style) {
  const effect = style.subtitle_effect;
  if (effect !== 'plain') {
    ctx.save();
    ctx.strokeStyle = ctx.fillStyle = style.effect_color;
    ctx.lineWidth = (style.outline + 3) * 2;
    if (effect === 'offset') {
      ctx.translate(4, 5);
      ctx.lineWidth = (style.outline + 1) * 2;
    } else if (effect === 'soft') {
      ctx.globalAlpha *= 0.72;
      ctx.lineWidth = 8;
      ctx.filter = 'blur(8px)';
    } else if (effect === 'glow') {
      ctx.lineWidth = (style.outline + 4) * 2;
      ctx.filter = 'blur(6px)';
    }
    ctx.strokeText(text, x, y);
    ctx.fillText(text, x, y);
    ctx.restore();
  }
  ctx.shadowOffsetX = ctx.shadowOffsetY = style.shadow;
  if (style.shadow) ctx.shadowColor = '#00000080';
  if (style.outline) {
    ctx.strokeStyle = style.outline_color;
    ctx.lineWidth = style.outline * 2;
    ctx.strokeText(text, x, y);
    ctx.shadowColor = 'transparent';
  }
  ctx.fillStyle = style.base;
  ctx.fillText(text, x, y);
  ctx.shadowColor = 'transparent';
}

export function rubyFontSize(style) {
  return Math.max(8, style.ruby_size ?? 24);
}

export function doubleLineStep(style) {
  const base = style.size * 1.4;
  if (!style.ruby_mode || style.ruby_mode === 'none') return base;
  return Math.max(
    base,
    style.size + rubyFontSize(style) + Math.max(2, style.size * 0.06) + style.size * 0.15,
  );
}

export function paintRuby(ctx, text, ruby, x, y, style) {
  if (!ruby?.length) return;
  const chars = [...text];
  const positions = [];
  for (const segment of ruby) {
    if (!segment?.reading) continue;
    const { start, end } = segment;
    if (start < 0 || end > chars.length || end <= start) continue;
    const surface = chars.slice(start, end).join('');
    if (segment.text && segment.text !== surface) continue;
    const left = ctx.measureText(chars.slice(0, start).join('')).width;
    const right = ctx.measureText(chars.slice(0, end).join('')).width;
    positions.push({ reading: segment.reading, center: x + (left + right) / 2 });
  }
  if (!positions.length) return;
  const rubyStyle = {
    ...style,
    size: rubyFontSize(style),
    spacing: 0,
    bold: false,
    outline: Math.min(2, style.outline),
    shadow: 0,
    subtitle_effect: 'plain',
  };
  const rubyY = y - style.size - Math.max(2, style.size * 0.06);
  ctx.save();
  setSubtitleFont(ctx, rubyStyle);
  for (const item of positions) {
    const width = ctx.measureText(item.reading).width;
    paintSubtitle(ctx, item.reading, item.center - width / 2, rubyY, rubyStyle);
  }
  ctx.restore();
}

export function paintOverlayLine(ctx, line, style, now) {
  const sung = lineStyle(style, line.singer);
  const placement = subtitlePlacement(sung, line.slot, ctx.canvas.width, ctx.canvas.height);
  const { anchor } = placement;
  const y = -(sung.size * (1 - (emToWinHeight[sung.font] ?? 1))) / 2;
  const scale = lyricFitScale(line.text, sung.size, sung.spacing) / 100;
  const lyricStyle = line.slot === 'review' ? { ...sung, subtitle_effect: 'plain' } : sung;
  ctx.save();
  ctx.translate(placement.x, placement.y);
  ctx.scale(scale, scale);
  const x = subtitleLeft(ctx, line.text, { x: 0, anchor });
  paintSubtitle(ctx, line.text, x, y, lyricStyle);
  if (line.slot !== 'review' && line.ruby?.length) {
    paintRuby(ctx, line.text, line.ruby, x, y, lyricStyle);
  }
  const time = now * 100;
  ctx.beginPath();
  for (const { from, to, start, end } of line.spans) {
    if (time < start) continue;
    const left = ctx.measureText(from).width;
    const width = ctx.measureText(to).width - left;
    const progress = time >= end ? 1 : (time - start) / (end - start);
    ctx.rect(x + left, y - sung.size * 1.4, width * progress, sung.size * 1.6);
  }
  if (line.spans.length) {
    ctx.clip();
    ctx.fillStyle = sung.highlight;
    ctx.fillText(line.text, x, y);
  }
  ctx.restore();
  paintTranslation(ctx, line.translation, placement, sung);
}

function paintSampleLyric(ctx, text, x, y, style) {
  paintSubtitle(ctx, text, x, y, style);
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, 0, ctx.measureText(text).width * 0.54, ctx.canvas.height);
  ctx.clip();
  ctx.fillStyle = style.highlight;
  ctx.fillText(text, x, y);
  ctx.restore();
}

export function paintPresetSwatch(ctx, text, style) {
  const { width, height } = ctx.canvas;
  ctx.clearRect(0, 0, width, height);
  const sample = { ...style, size: Math.min(68, style.size + 4) };
  setSubtitleFont(ctx, sample, true);
  const bounds = ctx.measureText(text);
  const baseline = (height + bounds.actualBoundingBoxAscent - bounds.actualBoundingBoxDescent) / 2;
  paintSampleLyric(ctx, text, (width - bounds.width) / 2, baseline, sample);
}

const sampleRuby = {
  kana: {
    first: [
      { start: 0, end: 1, text: '君', reading: 'きみ' },
      { start: 2, end: 4, text: '名前', reading: 'なまえ' },
      { start: 5, end: 6, text: '呼', reading: 'よ' },
    ],
    second: [
      { start: 0, end: 1, text: '風', reading: 'かぜ' },
      { start: 2, end: 3, text: '吹', reading: 'ふ' },
    ],
  },
  romaji: {
    first: [
      { start: 0, end: 1, text: '君', reading: 'kimi' },
      { start: 2, end: 4, text: '名前', reading: 'namae' },
      { start: 5, end: 6, text: '呼', reading: 'yo' },
    ],
    second: [
      { start: 0, end: 1, text: '風', reading: 'kaze' },
      { start: 2, end: 3, text: '吹', reading: 'fu' },
    ],
  },
};

export function paintStyleSample(ctx, style) {
  ctx.clearRect(0, 0, 1280, 720);
  setSubtitleFont(ctx, style);
  const annotations = sampleRuby[style.ruby_mode] || null;
  const japanese = !!annotations;
  const singers = Array.isArray(style.singers) && style.singers.length > 1 ? style.singers : [];
  const text = japanese ? '君の名前を呼ぶ' : '海风吹过了整个夏天';
  paintOverlayLine(
    ctx,
    {
      text,
      slot: 0,
      singer: singers[0]?.name || '',
      spans: [{ from: '', to: text, start: 0, end: 100 }],
      ruby: annotations ? annotations.first : [],
    },
    style,
    0.54,
  );
  if (style.mode === 'double') {
    const second = japanese ? '風が吹いている' : '把思念留在海岸线';
    paintOverlayLine(
      ctx,
      {
        text: second,
        slot: 1,
        singer: singers[1]?.name || '',
        spans: [],
        ruby: annotations ? annotations.second : [],
      },
      style,
      0,
    );
  }
}

export function paintRenderCues(ctx, cues, now, style) {
  const { width, height } = ctx.canvas;
  const center = Math.floor(width / 2);
  for (const cue of cues) {
    const { kind, start, end } = cue;
    if (now < start || now >= end) continue;
    const interlude = kind === 'interlude';
    const text = interlude ? style.interlude_text?.trim() : cue.text;
    if (!text || (!interlude && !style[kind])) continue;
    const title = kind === 'title_card';
    const y = title
      ? height - 70
      : roundToEven(Math.max(48, height * style.position - style.size * 2.5));
    if (kind === 'count_in' && style.count_in_style === 'lights') {
      ctx.save();
      ctx.fillStyle = style.highlight;
      ctx.strokeStyle = style.outline_color;
      ctx.lineWidth = 2;
      const fading = 3 - Number(text);
      const fade = Math.max(0, (now - start - 0.75) / 0.25);
      for (let i = 0; i < 3; i++) {
        ctx.globalAlpha = i < fading ? 1 / 3 : 1 - (i === fading ? (fade * 2) / 3 : 0);
        ctx.beginPath();
        ctx.arc(center - 22 + i * 22, y - 6, 6, 0, Math.PI * 2);
        ctx.stroke();
        ctx.fill();
      }
      ctx.restore();
      continue;
    }
    const cueStyle = {
      ...style,
      spacing: 0,
      size: title ? 28 : interlude ? 26 : 36,
      base: title || interlude ? style.base : style.highlight,
      bold: !interlude && style.bold,
      outline: 2,
      shadow: 1,
      subtitle_effect: 'plain',
    };
    ctx.save();
    if (title || interlude) ctx.globalAlpha = Math.min(1, (now - start) / 0.22, (end - now) / 0.26);
    setSubtitleFont(ctx, cueStyle);
    const x = title ? 64 : center - ctx.measureText(text).width / 2;
    paintSubtitle(ctx, text, x, y, cueStyle);
    ctx.restore();
  }
}
