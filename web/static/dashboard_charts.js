import {byId, duration, fillRows, number} from './dashboard_common.js';

const plots = new WeakMap();
const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(entries => {
  for (const {target} of entries) paint(target, plots.get(target));
});

function paint(canvas, chart) {
  const ctx = canvas.getContext('2d');
  const {clientWidth: width, clientHeight: height} = canvas;
  if (!ctx || width < 30 || height < 30 || !chart) return;
  const {points, bars, extra} = chart;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const left = 34, right = width - 12, top = 10, bottom = height - 25;
  const max = Math.max(1, ...points.map(point => point.value), extra?.goal ?? 0);
  const step = Math.ceil(max / 4);
  const ceiling = step * 4;
  const count = points.length;
  const x = index => left + (right - left) * (bars ? (index + .5) / count : count === 1 ? .5 : index / (count - 1));
  const y = value => bottom - (bottom - top) * value / ceiling;
  ctx.font = '12px system-ui, sans-serif';
  ctx.lineWidth = 1;
  ctx.textAlign = 'right';
  for (let n = 0; n <= ceiling; n += step) {
    ctx.strokeStyle = '#E6ECF7';
    ctx.beginPath();
    ctx.moveTo(left, y(n));
    ctx.lineTo(right, y(n));
    ctx.stroke();
    ctx.fillStyle = '#6B7895';
    ctx.fillText(String(n), left - 7, y(n) + 3);
  }
  const space = Math.max(1, Math.ceil(count / Math.max(2, Math.floor((right - left) / 49))));
  ctx.textAlign = 'center';
  for (let i = 0; i < count; i += space) {
    const alignment = i === 0 && !bars ? 'left' : i === count - 1 && !bars ? 'right' : 'center';
    ctx.textAlign = alignment;
    ctx.fillText(points[i].label, x(i), bottom + 18);
  }
  if (bars) {
    const barWidth = Math.max(1, ((right - left) / count) * .65);
    ctx.fillStyle = '#3D7BF7';
    points.forEach((point, i) => {
      const h = bottom - y(point.value);
      if (!h) return;
      ctx.beginPath();
      ctx.roundRect ? ctx.roundRect(x(i) - barWidth / 2, y(point.value), barWidth, h, [4, 4, 0, 0])
        : ctx.rect(x(i) - barWidth / 2, y(point.value), barWidth, h);
      ctx.fill();
    });
    return;
  }
  if (!count) return;
  const line = () => {
    ctx.moveTo(x(0), y(points[0].value));
    for (let i = 1; i < count; i++) ctx.lineTo(x(i), y(points[i].value));
  };
  if (count > 1) {
    const fill = ctx.createLinearGradient(0, top, 0, bottom);
    fill.addColorStop(0, '#3D7BF738');
    fill.addColorStop(1, '#3D7BF705');
    ctx.beginPath();
    line();
    ctx.lineTo(x(count - 1), bottom);
    ctx.lineTo(x(0), bottom);
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.beginPath();
    line();
    ctx.lineWidth = 3;
    ctx.strokeStyle = '#3D7BF7';
    ctx.stroke();
  }
  if (extra?.goal != null) {
    ctx.save();
    ctx.setLineDash([6, 6]);
    ctx.strokeStyle = '#1F9A6E';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(left, y(extra.goal));
    ctx.lineTo(right, y(extra.goal));
    ctx.stroke();
    ctx.restore();
    ctx.fillStyle = '#1F9A6E';
    ctx.textAlign = 'right';
    ctx.fillText('목표 ' + extra.goal + '회', right, y(extra.goal) - 6);
  }
  if (count <= 31) {
    points.forEach((point, i) => {
      const kept = extra?.goalPoints ? extra.goalPoints[i] <= extra.goal : true;
      ctx.beginPath();
      ctx.arc(x(i), y(point.value), count > 12 ? 3.5 : 5.5, 0, Math.PI * 2);
      ctx.fillStyle = '#FFFFFF';
      ctx.fill();
      ctx.lineWidth = 3;
      ctx.strokeStyle = kept ? '#3D7BF7' : '#E36F86';
      ctx.stroke();
    });
  }
}

export function chart(id, points, bars = false, extra = null) {
  const canvas = byId(id);
  const options = {points, bars, extra};
  if (!plots.has(canvas)) observer?.observe(canvas);
  plots.set(canvas, options);
  paint(canvas, options);
  const table = document.createElement('table');
  table.className = 'data-table';
  const header = table.createTHead().insertRow();
  const goalColumn = extra?.goalPoints != null;
  for (const label of [bars ? '시간대' : '날짜', '감지 건수', ...(goalColumn ? ['대표 목표'] : [])]) {
    const cell = document.createElement('th');
    cell.scope = 'col';
    cell.textContent = label;
    header.append(cell);
  }
  fillRows(table.createTBody(), points.map((point, i) => [point.fullLabel ?? point.label, number(point.value),
    ...(goalColumn ? [extra.goalPoints[i] <= extra.goal ? '지킴' : '넘음'] : [])]), goalColumn ? 3 : 2);
  byId(id + '-data').replaceChildren(table);
}

export function dailyPoints(daily) {
  return daily.map(day => ({label: day.date.substring(5).replace('-', '/'), fullLabel: day.date, value: day.count}));
}

export function share(id, values, includeDuration = false) {
  const colors = ['#6E9A5B', '#E36F86', '#E58A3C', '#8daaff'];
  const habits = ['leg_shaking', 'nail_biting', 'face_touching', 'hand_to_face'];
  const rows = habits.map((key, index) => ({...values[key], color: colors[index]}))
    .filter((row, index) => index < 3 || row.count > 0);
  const total = rows.reduce((sum, row) => sum + row.count, 0);
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 320;
  canvas.setAttribute('aria-hidden', 'true');
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const center = canvas.width / 2;
    let start = -Math.PI / 2;
    const radius = 118;
    ctx.lineWidth = 27;
    ctx.strokeStyle = '#EEF2FA';
    ctx.beginPath();
    ctx.arc(center, center, radius, 0, Math.PI * 2);
    ctx.stroke();
    for (const row of rows) {
      if (!row.count || !total) continue;
      const end = start + row.count * Math.PI * 2 / total;
      const gap = row.count === total ? 0 : Math.min(.045, (end - start) * .15);
      ctx.strokeStyle = row.color;
      ctx.beginPath();
      ctx.arc(center, center, radius, start + gap, end - gap);
      ctx.stroke();
      start = end;
    }
    ctx.textAlign = 'center';
    ctx.fillStyle = '#142240';
    ctx.font = 'bold 61px system-ui, sans-serif';
    ctx.fillText(number(total), center, center + 12);
    ctx.fillStyle = '#6B7895';
    ctx.font = '23px system-ui, sans-serif';
    ctx.fillText('전체 건수', center, center + 53);
  }
  const list = document.createElement('ul');
  for (const row of rows) {
    const item = document.createElement('li');
    const dot = document.createElement('span');
    dot.className = 'legend-dot';
    dot.setAttribute('aria-hidden', 'true');
    const label = document.createElement('span');
    label.textContent = row.label;
    const value = document.createElement('strong');
    value.textContent = number(row.count) + '건 · ' + Math.round(total ? row.count / total * 100 : 0) + '%';
    item.append(dot, label, value);
    if (includeDuration) {
      const time = document.createElement('small');
      time.textContent = duration(row.total_duration_seconds);
      item.append(time);
    }
    list.append(item);
  }
  byId(id).replaceChildren(canvas, list);
}
