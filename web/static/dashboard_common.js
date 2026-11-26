export const byId = id => document.getElementById(id);
export const demo = document.body.dataset.demo === 'true';
const localNumber = new Intl.NumberFormat('ko-KR');
export const number = value => localNumber.format(value);
export const seoulDay = value => new Intl.DateTimeFormat('sv-SE', {timeZone: 'Asia/Seoul'}).format(new Date(value));
const localDateTime = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', dateStyle: 'short', timeStyle: 'medium',
});
export const dateTime = value => value ? localDateTime.format(new Date(value)) : '—';
export const field = (form, name) => form.elements.namedItem(name);

export const behaviors = {
  left_leg_shaking: '왼쪽 다리 떨기', right_leg_shaking: '오른쪽 다리 떨기',
  nail_biting: '손톱 물어뜯기 의심 행동', face_touching: '얼굴 만지기',
};
export const sideName = {left: '왼쪽', right: '오른쪽', unknown: '미기록'};
export const stateLabel = {
  NORMAL: ['정상', 'good'], CANDIDATE: ['탐지 후보', 'warn'], DETECTED: ['감지 중', 'danger'],
  UNKNOWN: ['판정 보류', ''], disabled: ['꺼짐', ''],
};
export const eventLabel = {
  active: ['감지 중', 'danger'], ended: ['종료', ''], unobservable: ['관측 불가', ''],
};
export const deliveryLabel = {
  none: ['알림 없음', ''], pending: ['대기 중', 'warn'], sending: ['전송 중', 'info'],
  sent: ['ntfy 접수', 'good'], mocked: ['모의 전송', 'info'], failed: ['실패', 'danger'],
  uncertain: ['전송 불확실', 'warn'], suppressed: ['쿨다운 억제', ''], cancelled: ['취소', ''],
};
export const deliveryReason = {
  cooldown: '동일 습관 쿨다운', disabled: '경고 정책 비활성화', reclassified: '행동 범주 변경',
  delivery_changed: '알림 연결 설정 변경', program_interrupted: '프로그램 중단', tls_error: 'HTTPS 인증 오류',
  connect_error: '서버 연결 실패', response_unavailable: '전송 응답 확인 불가', transport_exception: '전송 작업 오류',
};
export const cameraLabel = {
  starting: ['장치 준비 중', 'warn'], running: ['카메라 동작 중', 'good'],
  stopping: ['자원 정리 중', 'warn'], stopped: ['시작 대기', ''], error: ['카메라 오류', 'danger'],
};

export function duration(seconds) {
  if (seconds == null) return '—';
  if (seconds < 60) return Number(seconds.toFixed(1)) + '초';
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? minutes + '분 ' + Math.floor(seconds % 60) + '초'
    : Math.floor(minutes / 60) + '시간 ' + minutes % 60 + '분';
}

export function cameraState(status) {
  if (demo) return status.state === 'running' ? ['가상 세션 실행 중', 'info'] : ['카메라 미연결 · 데모', ''];
  if (status.state === 'stopped' && status.device_present === false) return ['카메라 미연결', ''];
  return cameraLabel[status.state] ?? ['상태 확인 불가', ''];
}

export function tag([label, tone]) {
  const el = document.createElement('span');
  el.className = 'pill' + (tone ? ' tone-' + tone : '');
  el.textContent = label;
  return el;
}

export function notice(text = '', failed = false, element = byId('page-feedback')) {
  if (!element) return;
  element.textContent = text;
  element.classList.toggle('is-error', failed);
  element.hidden = !text;
}

export async function api(path, method = 'GET', body) {
  const headers = {'Accept': 'application/json'};
  if (method !== 'GET') {
    const camera = path.startsWith('/api/camera/') || path.startsWith('/api/habits/');
    headers[camera ? 'X-Camera-Test' : 'X-HabiSense'] = '1';
  }
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const options = {method, headers, signal: AbortSignal.timeout(20000), cache: 'no-store'};
  if (body !== undefined) options.body = JSON.stringify(body);
  const response = await fetch(path, options);
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(payload?.error?.message ?? payload?.error ?? '요청에 실패했습니다 (' + response.status + ').');
  }
  if (payload == null) throw new Error('서버 응답을 읽을 수 없습니다.');
  return payload.data ?? payload;
}

export function poll(update, milliseconds) {
  let timer;
  let running = false;
  async function tick() {
    clearTimeout(timer);
    if (document.hidden || running) return;
    running = true;
    try {
      await update();
    } catch (error) {
      notice(error.message, true);
    } finally {
      running = false;
      if (!document.hidden) timer = setTimeout(tick, milliseconds);
    }
  }
  document.addEventListener('visibilitychange', tick);
  tick();
}

export function fillRows(container, rows, columns, empty = '기록이 없습니다.') {
  const fragment = document.createDocumentFragment();
  for (const values of rows) {
    const row = document.createElement('tr');
    for (const value of values) {
      const cell = row.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value ?? '—';
    }
    fragment.append(row);
  }
  if (!rows.length) {
    const row = document.createElement('tr');
    const cell = row.insertCell();
    cell.colSpan = columns;
    cell.className = 'empty';
    cell.textContent = empty;
    fragment.append(row);
  }
  container.replaceChildren(fragment);
}

export function eventCells(record, compact = false) {
  const values = [dateTime(record.started_at), record.label, sideName[record.side] ?? '—',
    duration(record.duration_seconds)];
  if (!compact) {
    values.push(tag(eventLabel[record.status] ?? [record.status, '']),
      tag(deliveryLabel[record.notification_status] ?? ['알 수 없음', '']));
  }
  return values;
}

// Character friends: each habit has one friend who is hurt by it.
export const friends = {
  leg_shaking: {asset: 'leaf', name: '리프', short: '다리 떨기'},
  nail_biting: {asset: 'tori', name: '토리', short: '손톱 물어뜯기'},
  face_touching: {asset: 'pony', name: '포니', short: '얼굴 만지기'},
};
export const habitOfBehavior = {
  left_leg_shaking: 'leg_shaking', right_leg_shaking: 'leg_shaking',
  nail_biting: 'nail_biting', face_touching: 'face_touching',
};
const characterBase = document.body.dataset.static ?? '/static/characters/';
export const characterImage = (habit, mood) => characterBase + friends[habit].asset + '_' + mood + '.webp';
export const avatarImage = avatar => characterBase + 'avatar-' + avatar + '.svg';
export const write = (id, text) => { const el = byId(id); if (el) el.textContent = text; };

export function shiftDay(day, days) {
  const value = new Date(day + 'T00:00:00Z');
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().substring(0, 10);
}

// Korean particle helper: 와/과 depending on the final syllable.
export function josa(word, withBatchim, without) {
  const code = word.charCodeAt(word.length - 1) - 0xAC00;
  return word + (code >= 0 && code <= 11171 && code % 28 ? withBatchim : without);
}

export function changeText(change, unit, period) {
  if (change === 0) return [josa(period, '과', '와') + ' 같아요', ''];
  return [period + '보다 ' + number(Math.abs(change)) + unit + ' ' + (change < 0 ? '줄었어요' : '늘었어요'),
    change < 0 ? 'down' : 'up'];
}
