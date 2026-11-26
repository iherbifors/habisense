import {
  api, behaviors, byId, cameraState, characterImage, demo, duration, friends, habitOfBehavior, notice, number,
  poll, sideName, tag,
} from './dashboard_common.js';

// Friendly wording for the monitoring cards (state -> badge, message).
const friendly = {
  NORMAL: [['괜찮아요', 'good'], '잘 참고 있어요.'],
  CANDIDATE: [['살펴보는 중', 'warn'], '습관이 나오려는지 지켜보고 있어요.'],
  DETECTED: [['감지 중', 'danger'], null],
  UNKNOWN: [['확인 필요', 'warn'], null],
  disabled: [['꺼짐', ''], '설정에서 이 습관 감지를 꺼 두었어요.'],
};
const unseen = {
  left_leg_shaking: '왼쪽 다리가 화면에 잘 안 보여요. 카메라를 조금 뒤로 옮겨 주세요.',
  right_leg_shaking: '오른쪽 다리가 화면에 잘 안 보여요. 카메라를 조금 뒤로 옮겨 주세요.',
  nail_biting: '얼굴이나 손이 잘 안 보여요. 화면 가운데에 앉아 주세요.',
  face_touching: '얼굴이 잘 안 보여요. 화면 가운데에 앉아 주세요.',
};
const detectedText = {
  left_leg_shaking: '지금 왼쪽 다리를 떨고 있어요.', right_leg_shaking: '지금 오른쪽 다리를 떨고 있어요.',
  nail_biting: '지금 입 근처에서 손이 감지되고 있어요.', face_touching: '지금 손이 얼굴에 닿아 있어요.',
};
let alertPolicy = null;

const jointLabel = {visible: '정상 인식', missing: '미검출', out_of_frame: '화면 밖', low_confidence: '신뢰도 낮음'};
const features = {
  distance: '손끝–입 주변 정규화 거리', near_seconds: '입 근처 체류 (초)', near_ratio: '입 주변 관측 비율',
  continuous_near_seconds: '같은 손끝의 연속 체류 (초)', dwell_seconds: '관심 구역 체류 (초)',
  zone_distance: '관심 구역 중심까지의 정규화 거리',
  knee_amplitude: '무릎 진폭', ankle_amplitude: '발목 진폭', foot_amplitude: '발끝 진폭',
  frequency_hz: '반복 주파수 (Hz)', sample_fps: '관절 표본 FPS', valid_ratio: '유효 관측 비율',
};
const reasons = {
  low_fps: '유효 FPS 부족', leg_landmarks: '다리 관절 부족', torso_landmarks: '몸통 관절 부족',
  leg_window: '다리 관측 수집 중', leg_rhythm: '반복 동작 감지', leg_not_repetitive: '반복 조건 미충족',
  body_motion: '몸통 대비 움직임 부족', hand_landmarks: '손 관절 부족', face_landmarks: '유효한 얼굴 검출 없음',
  mouth_window: '손끝 관측 수집 중', mouth_pattern: '입 주변 반복 동작', mouth_away: '입에서 떨어짐',
  mouth_motion: '입 주변 움직임 부족', mouth_proximity: '접근 기준 미충족', mouth_covered: '입 가림',
  mouth_dwell: '같은 손끝의 입 주변 체류 확인 중', mouth_landmarks: '입꼬리 인식 부족',
  face_eyes: '양쪽 눈 인식 부족', face_too_small: '얼굴이 너무 작게 보임', face_direction: '얼굴 방향 기준 미충족',
  face_dwell: '얼굴 영역 체류', face_away: '얼굴에서 떨어짐', frame_gap: '프레임 간격 초과',
  awaiting_frame: '입력 대기', disabled: '감지 꺼짐', face_motion: '손끝 이동 중', face_settling: '체류 확인 중',
  nail_priority: '입 주변 의심 행동 우선', tracking_lost: '관절 추적 손실', camera_stopped: '카메라 중지',
};
const round = value => value == null ? '—' : Number(value).toFixed(2);
const running = new Set(['starting', 'running']);

function renderDebug(status) {
  for (const table of document.querySelectorAll('[data-joints]')) {
    const joints = status.legs?.[table.dataset.joints]?.joints;
    for (const row of table.querySelectorAll('[data-joint]')) {
      const joint = joints?.[row.dataset.joint];
      row.cells[1].textContent = jointLabel[joint?.state] ?? '—';
      row.cells[2].textContent = round(joint?.visibility);
      row.cells[3].textContent = round(joint?.presence);
    }
  }
  const fragment = document.createDocumentFragment();
  for (const [key, habit] of Object.entries(status.habits?.behaviors ?? {})) {
    for (const [side, details] of Object.entries(habit.sides)) {
      if (!Object.keys(details.debug).length) continue;
      const group = document.createElement('section');
      group.className = 'behavior';
      const heading = document.createElement('h3');
      heading.textContent = behaviors[key] + (key.endsWith('leg_shaking') ? '' : ' · ' + sideName[side] + ' 손');
      const entries = document.createElement('ul');
      const reason = document.createElement('li');
      reason.textContent = reasons[details.reason] ?? details.reason;
      entries.append(reason);
      for (const [name, label] of Object.entries(features)) {
        if (!Object.hasOwn(details.debug, name)) continue;
        const row = document.createElement('li');
        const value = details.debug[name];
        row.textContent = label + ' · ' +
          (value != null && name.endsWith('_ratio') ? Math.round(value * 100) + '%' : round(value));
        entries.append(row);
      }
      group.append(heading, entries);
      fragment.append(group);
    }
  }
  byId('live-features').replaceChildren(fragment);
}

export function setupLive() {
  const start = byId('camera-start'), stop = byId('camera-stop'), reset = byId('session-reset');
  const video = byId('live-video'), placeholder = byId('video-placeholder');
  const debug = byId('live-debug');
  const readouts = [...document.querySelectorAll('[data-behavior]')];
  let status = null;
  let today = {};
  let streamingSession = null;
  let busy = false;
  let version = 0;

  function clearVideo() {
    streamingSession = null;
    video.hidden = true;
    video.removeAttribute('src');
    placeholder.hidden = false;
  }

  function showState(next) {
    const knownDeviceState = next.device_present ?? status?.device_present;
    status = {...next, device_present: knownDeviceState};
    start.disabled = busy || running.has(status.state) || status.state === 'stopping';
    stop.disabled = busy || !running.has(status.state);
    reset.disabled = busy;
    const indicator = tag(cameraState(status));
    indicator.id = 'camera-pill';
    indicator.classList.add('tag');
    byId('camera-pill').replaceWith(indicator);
    byId('live-badge').hidden = status.state !== 'running';
    byId('live-device').textContent = demo ? '합성 입력 · 실제 카메라 미사용'
      : status.device + ' · 요청 ' + status.requested_size.join(' × ');
    byId('live-fps').textContent = Number(status.fps).toFixed(1) + ' / ' + status.target_fps + (demo ? ' · 가상' : '');
    byId('live-size').textContent = status.capture_size
      ? status.capture_size.join(' × ') + ' / ' + status.output_size.join(' × ') : '—';
    byId('live-landmarks').textContent = status.pose_points + ' · ' + status.face_points + ' · ' + status.hand_points + '점';
    for (const side of ['left', 'right']) {
      const valid = status.legs?.[side]?.usable_points;
      byId('live-' + side).textContent = valid == null ? '—' : valid + '/5점';
    }
    notice(status.error ? status.error + ' 장치 연결을 확인한 뒤 다시 시작하세요.' : '', true, byId('camera-error'));

    if (!demo && status.state === 'running') {
      if (streamingSession !== status.session_id) {
        streamingSession = status.session_id;
        video.src = '/video_feed?session=' + encodeURIComponent(streamingSession) + '&t=' + Date.now();
      }
    } else {
      clearVideo();
      const title = placeholder.querySelector('strong');
      title.textContent = demo && status.state === 'running' ? '가상 행동 재생 중'
        : status.state === 'error' ? '입력 장치를 확인하세요' : demo ? '가상 모니터링 대기 중' : '카메라 대기 중';
    }
    showBehaviors();
    if (debug.open) renderDebug(status);
  }

  function showFriend(activeKeys, isRunning) {
    const image = byId('friend-img');
    let habit = 'leg_shaking', mood = 'happy', title, text;
    if (activeKeys.length) {
      habit = habitOfBehavior[activeKeys[0]];
      mood = 'angry';
      const seconds = alertPolicy?.[habit]?.threshold_seconds;
      title = friends[habit].short + '를 하면 ' + friends[habit].name + '가 아파해요';
      text = seconds ? number(seconds) + '초 이상 이어지면 폰으로 알려 드릴게요.' : '조금만 참아 볼까요?';
    } else if (isRunning) {
      habit = 'face_touching';
      title = '모두 잘 참고 있어요!';
      text = '친구들이 함께 지켜보고 있어요.';
    } else {
      title = '카메라를 켜면 친구들이 함께 지켜봐요';
      text = '습관이 이어지면 폰으로 알려 드릴게요.';
    }
    const src = characterImage(habit, mood);
    if (image.getAttribute('src') !== src) image.src = src;
    image.className = mood;
    image.alt = friends[habit].name + (mood === 'angry' ? ' · 속상한 표정' : ' · 기뻐하는 표정');
    byId('friend-card').dataset.mood = mood;
    byId('friend-title').textContent = title;
    byId('friend-text').textContent = text;
  }

  function showBehaviors() {
    const active = [];
    const activeKeys = [];
    const isRunning = status?.state === 'running';
    for (const card of readouts) {
      const key = card.dataset.behavior;
      const item = status?.habits?.behaviors[key];
      const state = item?.enabled === false ? 'disabled' : item?.state ?? 'UNKNOWN';
      let [label, message] = friendly[state] ?? friendly.UNKNOWN;
      if (state === 'DETECTED') message = detectedText[key];
      if (state === 'UNKNOWN') {
        if (!isRunning) {
          label = ['확인 전', ''];
          message = '카메라를 시작하면 확인해요.';
        } else {
          message = unseen[key];
        }
      }
      const badge = tag(label);
      badge.classList.add('tag');
      badge.setAttribute('data-state', '');
      card.querySelector('[data-state]').replaceWith(badge);
      card.querySelector('[data-message]').textContent = message;
      card.classList.toggle('alert', state === 'DETECTED' && isRunning);
      card.querySelector('[data-duration]').textContent = duration(item?.duration_seconds);
      card.querySelector('[data-session]').textContent = item ? number(item.count) + '건' : '—';
      card.querySelector('[data-today]').textContent = today[key] == null ? '—' : number(today[key]) + '건';
      if (state === 'DETECTED' && isRunning) {
        active.push(behaviors[key]);
        activeKeys.push(key);
      }
    }
    showFriend(activeKeys, isRunning);
    const highlight = byId('active-behaviors');
    highlight.textContent = active.join(' · ');
    highlight.hidden = active.length === 0;
  }

  async function control(path) {
    if (busy) return;
    version++;
    busy = true;
    start.disabled = stop.disabled = reset.disabled = true;
    notice();
    try {
      showState(await api(path, 'POST'));
    } catch (error) {
      notice(error.message, true);
    } finally {
      busy = false;
      if (status) showState(status);
    }
  }

  video.addEventListener('load', () => {
    if (streamingSession !== null) {
      video.hidden = false;
      placeholder.hidden = true;
    }
  });
  video.addEventListener('error', clearVideo);
  document.addEventListener('visibilitychange', () => { if (document.hidden) clearVideo(); });
  debug.addEventListener('toggle', () => { if (debug.open && status) renderDebug(status); });
  start.addEventListener('click', () => control('/api/camera/start'));
  stop.addEventListener('click', () => control('/api/camera/stop'));
  reset.addEventListener('click', () => control('/api/habits/reset'));

  const layers = [...document.querySelectorAll('[data-layer]')];
  const synchronizeLayers = values => {
    for (const input of layers) if (!input.disabled) input.checked = values[input.dataset.layer];
  };
  api('/api/dashboard/overlay').then(synchronizeLayers).catch(error => notice(error.message, true));
  for (const input of layers) input.addEventListener('change', async () => {
    input.disabled = true;
    try {
      await api('/api/dashboard/overlay', 'PATCH', {[input.dataset.layer]: input.checked});
    } catch (error) {
      input.checked = !input.checked;
      notice(error.message, true);
    } finally {
      input.disabled = false;
    }
  });

  poll(async () => {
    if (busy) return;
    const current = version;
    try {
      const next = await api('/api/camera/status');
      if (current === version && !busy) showState(next);
    } catch (error) {
      if (current !== version || busy) return;
      clearVideo();
      start.disabled = stop.disabled = reset.disabled = true;
      const indicator = tag(['서버 연결 끊김', '']);
      indicator.id = 'camera-pill';
      byId('camera-pill').replaceWith(indicator);
      notice(error.message, true, byId('camera-error'));
    }
  }, 1300);
  api('/api/settings').then(data => { alertPolicy = data.policy; }).catch(() => {});
  poll(async () => {
    const stats = await api('/api/stats/today');
    today = {
      left_leg_shaking: stats.leg_sides.left.count, right_leg_shaking: stats.leg_sides.right.count,
      nail_biting: stats.by_habit.nail_biting.count, face_touching: stats.by_habit.face_touching.count,
    };
    showBehaviors();
  }, 10000);
}
