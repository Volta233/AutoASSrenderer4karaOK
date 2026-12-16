// Pure timing rules mirrored by subtitles.py; no DOM or network access.
export function roundToEven(value) {
  const floor = Math.floor(value);
  return value - floor === 0.5 ? floor + (Math.abs(floor) % 2) : Math.round(value);
}

function displayedBounds(line, style) {
  const units = line.units.filter(
    (u) => u.start !== null && (style.auto_complete || u.timing_source !== 'estimated'),
  );
  return units.length
    ? {
        start: Math.min(...units.map((u) => u.start)),
        end: Math.max(...units.map((u) => u.end)),
      }
    : null;
}

function lyricWeight(text) {
  return [...text.normalize('NFKC')].filter((c) => /[\p{L}\p{N}]/u.test(c)).length;
}

function sweepMidpoint(line, bounds, s) {
  const chars = [...line.text];
  const target = lyricWeight(line.text) / 2;
  for (const u of line.units) {
    if (u.start === null || (!s.auto_complete && u.timing_source === 'estimated')) continue;
    const before = lyricWeight(chars.slice(0, u.source_start).join('')),
      weight = lyricWeight(chars.slice(u.source_start, u.source_end).join(''));
    if (weight && before <= target && target <= before + weight)
      return u.start + ((u.end - u.start) * (target - before)) / weight;
  }
  return (bounds.start + bounds.end) / 2;
}
export function overlayWindows(timeline, s) {
  const rows = timeline.lines
    .map((line) => ({
      line,
      bounds: displayedBounds(line, s),
    }))
    .filter((r) => r.bounds && r.line.display_kind !== 'review');
  const midpoints = rows.map(({ line, bounds }) => sweepMidpoint(line, bounds, s));
  const result = new Map();
  let cursor = 0;
  const starts = rows.map((r, i) => {
    let start =
      i < 2
        ? Math.max(0, rows[0].bounds.start - s.lead)
        : Math.max(
            0,
            Math.min(r.bounds.start, midpoints[i - 1]),
          );
    if (i && r.bounds.start - rows[i - 1].bounds.end > 4)
      start = Math.max(start, r.bounds.start - 2);
    return start;
  });
  rows.forEach((r, i) => {
    const start = s.mode === 'double' ? starts[i] : Math.max(cursor, 0, r.bounds.start - s.lead);
    let end =
      s.mode === 'double'
        ? i + 2 < rows.length
          ? starts[i + 2]
          : i + 1 < rows.length
            ? Math.max(r.bounds.end, midpoints[i + 1])
            : r.bounds.end + s.tail
        : Math.min(r.bounds.end + s.tail, rows[i + 1]?.bounds.start ?? Infinity);
    if (s.mode === 'double' && i + 1 < rows.length && rows[i + 1].bounds.start - r.bounds.end > 4)
      end = Math.min(end, r.bounds.end + Math.max(0.5, s.tail));
    if (
      s.mode === 'double' &&
      i + 2 < rows.length &&
      rows[i + 2].bounds.start - rows[i + 1].bounds.end > 4
    )
      end = Math.min(end, Math.max(r.bounds.end, rows[i + 1].bounds.end) + Math.max(0.5, s.tail));
    result.set(r.line.id, {
      start,
      end: Math.min(timeline.duration, end),
      slot: s.mode === 'double' ? i % 2 : 0,
    });
    cursor = end;
  });
  timeline.lines
    .filter((l) => l.display_kind === 'review')
    .forEach((l) => {
      const b = displayedBounds(l, s);
      if (b)
        result.set(l.id, {
          ...b,
          slot: 'review',
        });
    });
  return result;
}

export function karaokeSpans(line, window, style) {
  const spans = [];
  const chars = [...line.text];
  const limit = roundToEven(window.end * 100);
  const centiseconds = (time) => roundToEven(time * 100);
  let cursor = centiseconds(window.start);
  let pos = 0;
  for (const unit of line.units) {
    const from = chars.slice(0, pos).join('');
    pos = unit.source_end;
    if (unit.start === null || (!style.auto_complete && unit.timing_source === 'estimated')) continue;
    const start = Math.max(cursor, centiseconds(unit.start));
    const end = Math.min(limit, centiseconds(unit.end));
    if (end <= start) continue;
    spans.push({ from, to: chars.slice(0, pos).join(''), start, end });
    cursor = end;
  }
  if (pos < chars.length) {
    spans.push({ from: chars.slice(0, pos).join(''), to: line.text, start: cursor, end: cursor });
  }
  return spans;
}

export function buildOverlayPlan(timeline, style, ruby = {}) {
  const windows = overlayWindows(timeline, style);
  const centisecond = (time) => roundToEven(time * 100) / 100;
  const annotations = style.ruby_mode && style.ruby_mode !== 'none' ? ruby || {} : {};
  return timeline.lines.flatMap((line) => {
    const window = windows.get(line.id);
    if (!window) return [];
    const review = window.slot === 'review' || window.end <= window.start;
    const start = centisecond(review ? line.start ?? window.start : window.start);
    const end = centisecond(review ? line.end ?? window.end : window.end);
    const slot = review ? 'review' : window.slot;
    return [{
      start, end, slot,
      text: review ? `未定位 · ${line.text}` : line.text,
      translation: review ? '' : line.translation,
      singer: review ? '' : line.singer || '',
      spans: review ? [] : karaokeSpans(line, window, style),
      ruby: review ? [] : annotations[line.id] || [],
    }];
  });
}
