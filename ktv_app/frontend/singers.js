// Multi-singer credit splitting and per-line colour preset matching.
// Mirrors ktv_app/singers.py so preview and export resolve the same colours.

const SINGER_SPLIT =
  /\s*(?:、|，|,|\/|／|&|＆|;|；|\||×|\s+(?:feat\.?|ft\.?)\s+)\s*/i;

export function normalizeSinger(name) {
  return [...String(name || '').normalize('NFKC')]
    .filter((char) => !/\s/.test(char))
    .join('')
    .toLowerCase();
}

export function splitSingers(artist) {
  const names = [];
  const seen = new Set();
  for (const part of String(artist || '').split(SINGER_SPLIT)) {
    const name = part.trim().replace(/\s+/g, ' ');
    const key = normalizeSinger(name);
    if (name && !seen.has(key)) {
      seen.add(key);
      names.push(name);
    }
  }
  return names;
}

export function singerPreset(style, singer) {
  if (!singer || !Array.isArray(style?.singers)) return null;
  const key = normalizeSinger(singer);
  return style.singers.find((preset) => normalizeSinger(preset.name) === key) || null;
}

export function lineStyle(style, singer) {
  const preset = singerPreset(style, singer);
  if (!preset) return style;
  return { ...style, base: preset.base, highlight: preset.highlight };
}
