'use strict';

const habitCards = [...document.querySelectorAll('[data-habit]')];
const habitNames = Object.fromEntries(habitCards.map(card => [card.dataset.habit, card.querySelector('h3').textContent]));
const habitStates = {NORMAL: '정상', CANDIDATE: '후보', DETECTED: '감지 중', UNKNOWN: '판정 보류'};
const habitSides = {left: '왼쪽', right: '오른쪽'};
const habitReasons = {
  awaiting_frame: '프레임 대기', disabled: '탐지 비활성화', enabled: '관측 대기',
  leg_landmarks: '다리 관절 인식 부족', torso_landmarks: '어깨 관절 인식 부족',
  torso_too_small: '몸통이 너무 작게 보임', leg_window: '다리 움직임 관측 중',
  low_fps: '촬영 간격상 반복 주파수를 확인하기 어려움', leg_rhythm: '반복 움직임',
  leg_not_repetitive: '반복성·진폭 기준 미충족', body_motion: '몸통 이동에 비해 다리 움직임이 작음',
  mouth_window: '입 주변 움직임 관측 중', mouth_away: '손끝이 입에서 떨어짐',
  mouth_dwell: '같은 손끝의 입 주변 체류 확인 중', mouth_landmarks: '입꼬리 인식 부족',
  mouth_proximity: '입 주변 거리·체류 기준 미충족', mouth_motion: '물어뜯기 의심 움직임 부족',
  mouth_covered: '손바닥 또는 여러 손끝이 입을 가림', mouth_pattern: '입 근처 체류와 반복 움직임',
  face_away: '손끝이 얼굴 관심 구역 밖에 있음', face_settling: '손끝과 관심 구역 확인 중',
  face_motion: '손끝 이동 속도가 높음', face_dwell: '손끝이 얼굴 관심 구역에 머무름',
  nail_priority: '같은 손의 입 주변 행동을 손톱 물어뜯기 의심으로 우선 분석',
  face_landmarks: '유효한 얼굴 검출 없음', face_eyes: '양쪽 눈 인식 부족',
  face_too_small: '얼굴이 너무 작게 보임', face_direction: '얼굴 방향 기준 미충족',
  hand_landmarks: '해당 손 또는 손끝 인식 부족', lip_landmarks: '입술 관절 인식 부족',
  frame_gap: '관측 프레임 간격 초과', tracking_lost: '장시간 관측 불가',
  normal: '정상 상태로 복귀', camera_stopped: '카메라 중지', camera_error: '카메라 처리 오류'
};
const featureLabels = {
  distance: '정규화 손끝–입 주변 거리', mean_distance: '평균 거리', min_distance: '최소 거리',
  near_seconds: '입 주변 체류 시간', near_ratio: '유효 시간 중 입 주변 체류 비율',
  continuous_near_seconds: '같은 손끝의 연속 체류 (초)', dwell_seconds: '관심 구역 체류 (초)',
  zone_distance: '관심 구역 중심까지의 정규화 거리',
  mean_tip_speed: '평균 손끝 속도', tip_speed: '현재 손끝 속도',
  tip_reversals: '손끝 방향 전환', mean_lip_opening: '평균 입술 벌어짐',
  lip_opening_range: '입술 벌어짐 변화량', cover_ratio: '입 가림 비율', valid_ratio: '분석 구간 유효 비율',
  sample_fps: '유효 관측 FPS', reliable_hz: '신뢰 가능한 최대 주파수',
  knee_amplitude: '무릎 진폭', ankle_amplitude: '발목 진폭', foot_amplitude: '발끝 진폭',
  amplitude: '선택 축 진폭', travel: '선택 축 이동 거리', axis: '선택 축', reversals: '방향 전환',
  frequency_hz: '추정 반복 주파수', period_variation: '주기 편차', torso_motion: '몸통 이동량',
  region: '관심 구역'
};
const regionLabels = {mouth: '입', eye: '눈', nose: '코', cheek: '볼', chin: '턱'};
const axisLabels = {knee_y: '무릎 상하', ankle_x: '발목 좌우', ankle_y: '발목 상하',
  heel_x: '뒤꿈치 좌우', heel_y: '뒤꿈치 상하', foot_x: '발끝 좌우', foot_y: '발끝 상하'};
const habitForm = byId('habit-settings');
const habitDebug = byId('habit-debug');
const habitSensitivity = byId('habit-sensitivity');
let latestHabits = null;
let settingsDirty = false;

function renderHabitSettings(settings) {
  if (!settings || settingsDirty) return;
  habitSensitivity.value = settings.sensitivity.toFixed(2);
  for (const [key, enabled] of Object.entries(settings.enabled)) {
    habitForm.elements.namedItem(key).checked = enabled;
  }
}

function showHabits(status) {
  latestHabits = status?.habits ?? null;
  const active = [];
  renderHabitSettings(latestHabits?.settings);
  for (const card of habitCards) {
    const key = card.dataset.habit;
    const habit = latestHabits?.behaviors[key];
    const state = card.querySelector('[data-field="state"]');
    state.dataset.state = habit?.state ?? 'UNKNOWN';
    state.textContent = habit?.enabled === false ? '꺼짐' : habitStates[state.dataset.state];
    let totals = habit ? `관측 지속 ${habit.duration_seconds.toFixed(1)}초 · 세션 ${habit.count}건` : '—';
    if (habit && key.endsWith('leg_shaking')) totals += ` · 진동 ${habit.repetitions}회`;
    card.querySelector('[data-field="totals"]').textContent = totals;
    card.querySelector('[data-field="reason"]').textContent = habitReasons[habit?.reason] ?? '프레임 대기';
    if (status?.state === 'running' && habit?.state === 'DETECTED') active.push(habitNames[key]);
  }
  const overlay = byId('active-habits');
  const label = active.join(' · ');
  if (overlay.textContent !== label) overlay.textContent = label;
  overlay.hidden = !active.length;
  if (habitDebug.open) renderHabitDebug();
}

function featureValue(key, value) {
  if (value == null) return '—';
  if (key === 'region') return regionLabels[value] ?? value;
  if (key === 'axis') return axisLabels[value] ?? value;
  if (key.endsWith('_ratio') || key === 'period_variation') return `${(value * 100).toFixed(0)}%`;
  if (key.endsWith('_hz')) return `${value.toFixed(2)} Hz`;
  if (key.endsWith('_seconds')) return `${value.toFixed(2)}초`;
  if (key.endsWith('reversals')) return `${value}회`;
  return value.toFixed(3);
}

function renderHabitDebug() {
  const face = latestHabits?.face_debug;
  byId('habit-face-geometry').textContent = face?.eye_distance_px != null
    ? `양쪽 눈 사이 ${face.eye_distance_px.toFixed(1)} px · 얼굴 기울기 ${face.roll_degrees.toFixed(1)}°` : '';
  const features = byId('habit-features');
  features.replaceChildren();
  for (const [key, habit] of Object.entries(latestHabits?.behaviors ?? {})) {
    if (!habit.enabled) continue;
    for (const [side, item] of Object.entries(habit.sides)) {
      const article = document.createElement('article');
      article.className = 'habit-card';
      const title = document.createElement('h3');
      title.textContent = key.endsWith('leg_shaking') ? habitNames[key] : `${habitNames[key]} · ${habitSides[side]} 손`;
      article.append(title);
      const state = document.createElement('p');
      state.textContent = `${habitStates[item.state]} · ${habitReasons[item.reason] ?? item.reason}`;
      article.append(state);
      for (const [name, label] of Object.entries(featureLabels)) {
        if (!Object.hasOwn(item.debug, name)) continue;
        const field = document.createElement('p');
        field.textContent = `${label} · ${featureValue(name, item.debug[name])}`;
        article.append(field);
      }
      features.append(article);
    }
  }

  const table = byId('habit-events');
  table.replaceChildren();
  for (const event of latestHabits?.recent_events ?? []) {
    const leg = event.habit_type === 'leg_shaking';
    const name = leg ? habitNames[`${event.side}_leg_shaking`] : `${habitNames[event.habit_type]} · ${habitSides[event.side]} 손`;
    const status = event.status === 'active' ? '진행 중' : habitReasons[event.end_reason] ?? '종료';
    const score = event.score_type === 'ml_probability' ? '분류 확률' : '규칙 점수';
    const row = table.insertRow();
    for (const value of [name, new Date(event.detected_at).toLocaleTimeString('ko-KR'),
      `${event.duration_seconds.toFixed(1)}초`, leg ? `${event.repetition_count}회` : '—',
      `${score} ${event.detection_score.toFixed(2)}`, status]) {
      row.insertCell().textContent = value;
    }
  }
  byId('habit-events-empty').hidden = Boolean(table.rows.length);
}

habitForm.addEventListener('input', () => { settingsDirty = true; });
habitForm.addEventListener('submit', async event => {
  event.preventDefault();
  const enabled = Object.fromEntries(Object.keys(habitNames).map(key => [key, habitForm.elements.namedItem(key).checked]));
  if (await control('/api/habits/settings', {sensitivity: habitSensitivity.valueAsNumber, enabled})) {
    settingsDirty = false;
    renderHabitSettings(latestHabits?.settings);
    byId('habit-message').textContent = '감지 설정을 적용했습니다.';
  }
});
byId('habit-reset').addEventListener('click', async () => {
  if (await control('/api/habits/reset')) byId('habit-message').textContent = '세션 통계를 초기화했습니다.';
});
habitDebug.addEventListener('toggle', () => { if (habitDebug.open) renderHabitDebug(); });
document.addEventListener('camera-status', event => showHabits(event.detail));
if (currentStatus) showHabits(currentStatus);
