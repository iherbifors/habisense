import {
  api, behaviors, byId, cameraState, dateTime, deliveryLabel, deliveryReason, field, friends, notice, poll, tag,
} from './dashboard_common.js';
import {setupRecords} from './dashboard_records.js';

const preferenceUrl = '/api/dashboard/settings';
const policyUrl = '/api/settings';
const alertKeys = ['leg_shaking', 'nail_biting', 'face_touching'];
const advancedNames = {
  release_s: '정상 복귀 (초)', lost_s: '추적 손실 종료 (초)', max_gap_s: '최대 관측 간격 (초)',
  min_valid_ratio: '최소 유효 관측 비율', window_s: '분석 창 (초)', ema_s: '평활화 시간 (초)',
  min_amplitude: '최소 진폭', max_amplitude: '최대 진폭', min_hz: '최소 주파수 (Hz)',
  max_hz: '최대 주파수 (Hz)', max_period_variation: '최대 주기 편차', min_relative_motion: '최소 상대 진폭',
  min_torso_px: '최소 몸통 크기 (px)', min_eye_distance_px: '최소 눈 사이 거리 (px)',
  mouth_distance: '손끝–입술 거리', min_near_ratio: '최소 입 주변 비율',
  tip_reversal_distance: '손끝 반전 최소 변위', min_tip_speed: '최소 손끝 속도',
  max_tip_speed: '최대 손끝 속도', min_lip_opening_range: '최소 입술 벌어짐 변화 (MediaPipe)',
  max_cover_ratio: '최대 입 가림 비율', touch_radius_scale: '얼굴 영역 반경 배율', touch_max_speed: '얼굴 만지기 최대 속도',
};

function option(value, text) {
  const entry = document.createElement('option');
  entry.value = value;
  entry.textContent = text;
  return entry;
}

function displayCamera(form, data) {
  const values = data.camera;
  const size = field(form, 'size');
  size.replaceChildren(...data.capture_sizes.map(pair => option(pair.join(','), pair.join(' × '))));
  size.value = [values.width, values.height].join(',');
  field(form, 'device').value = values.device;
  field(form, 'fps').value = values.fps;
  if (data.available_devices) {
    byId('camera-devices').replaceChildren(...data.available_devices.map(name => option(name, name)));
  }
}

function displayDelivery(form, data) {
  const values = data.delivery;
  field(form, 'mode').value = values.mode;
  field(form, 'ntfy_server').value = values.ntfy_server;
  field(form, 'topic').value = '';
  field(form, 'clear_topic').checked = false;
  byId('topic-state').textContent = values.topic_configured ? '토픽이 설정되어 있습니다.' : '토픽 미설정';
}

function displayDetection(form, data) {
  const values = data.habits;
  for (const key of Object.keys(behaviors)) {
    field(form, 'enabled-' + key).checked = values.enabled[key];
    field(form, 'sensitivity-' + key).value = values.sensitivities[key];
  }
  field(form, 'confirm_s').value = values.confirm_s;
  const section = byId('advanced-habits');
  section.replaceChildren();
  for (const [group, label] of [['habits', '공통'], ['leg', '다리'], ['face', '얼굴과 손']]) {
    const set = document.createElement('fieldset');
    const legend = document.createElement('legend');
    legend.textContent = label;
    const grid = document.createElement('div');
    grid.className = 'form-grid';
    for (const [key, [min, max]] of Object.entries(data.ranges[group])) {
      if (key === 'confirm_s') continue;
      const row = document.createElement('label');
      row.append(advancedNames[key] ?? key);
      const input = document.createElement('input');
      input.type = 'number';
      input.name = group + '.' + key;
      input.min = min;
      input.max = max;
      input.step = 'any';
      input.required = true;
      input.value = group === 'habits' ? values[key] : values[group][key];
      input.dataset.threshold = group;
      grid.appendChild(row).append(input);
    }
    set.append(legend, grid);
    section.append(set);
  }
}

function displayProfile(form, data) {
  field(form, 'nickname').value = data.profile.nickname;
  for (const input of form.querySelectorAll('[name=avatar]')) input.checked = input.value === data.profile.avatar;
}

function displayGoals(form, data) {
  for (const key of Object.keys(friends)) field(form, 'goal-' + key).value = data.profile.goals[key];
  field(form, 'main_goal').value = data.profile.main_goal;
}

function displayQuickAlerts(form, {policy}) {
  field(form, 'enabled').checked = policy.enabled;
  const select = field(form, 'cooldown_seconds');
  const value = String(policy.cooldown_seconds);
  if (![...select.options].some(item => item.value === value)) {
    const extra = document.createElement('option');
    extra.value = value;
    extra.textContent = value + '초';
    select.append(extra);
  }
  select.value = value;
}

function showSystem(status, confirm) {
  const running = status.state === 'running';
  const state = tag(running ? ['● 정상 동작', 'good'] : cameraState(status));
  state.id = 'system-state';
  state.classList.add('tag', 'push');
  byId('system-state').replaceWith(state);
  byId('sys-fps').textContent = running ? Number(status.fps).toFixed(1) + ' / ' + status.target_fps : '— / ' + status.target_fps;
  byId('sys-size').textContent = (status.capture_size ?? status.requested_size).join('×');
  byId('sys-points').textContent = status.pose_points + ' · ' + status.face_points + ' · ' + status.hand_points + '점';
  byId('sys-device').textContent = status.demo ? '가상 입력' : status.device;
  for (const side of ['left', 'right']) {
    const valid = status.legs?.[side]?.usable_points;
    byId('sys-' + side).textContent = !running || valid == null ? '—' : valid >= 5 ? '정상' : '관절 부족 (' + valid + '/5)';
  }
  if (confirm != null) byId('sys-confirm').textContent = confirm + '초';
}

function displayPolicy(form, {policy}) {
  field(form, 'enabled').checked = policy.enabled;
  field(form, 'cooldown_seconds').value = policy.cooldown_seconds;
  for (const key of alertKeys) {
    field(form, 'enabled-' + key).checked = policy[key].enabled;
    field(form, 'threshold-' + key).value = policy[key].threshold_seconds;
  }
}

function detectionChange(form) {
  const values = {confirm_s: field(form, 'confirm_s').valueAsNumber, enabled: {}, sensitivities: {}, leg: {}, face: {}};
  for (const key of Object.keys(behaviors)) {
    values.enabled[key] = field(form, 'enabled-' + key).checked;
    values.sensitivities[key] = field(form, 'sensitivity-' + key).valueAsNumber;
  }
  for (const input of form.querySelectorAll('[data-threshold]')) {
    const [group, key] = input.name.split('.');
    (group === 'habits' ? values : values[group])[key] = input.valueAsNumber;
  }
  return values;
}

export function setupSettings() {
  const camera = byId('camera-settings'), detection = byId('detection-settings');
  const delivery = byId('delivery-settings'), policy = byId('alert-settings');
  const restore = byId('restore-habits'), test = byId('test-notification');
  const profile = byId('profile-settings'), goals = byId('goal-settings'), quick = byId('quick-alerts');
  let notificationPoll;
  let confirmSeconds = null;
  const refreshHistory = setupRecords(['notifications'], null);

  function bind(form, path, changes, render, message) {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const button = form.querySelector('[type=submit]');
      if (button.disabled) return;
      button.disabled = true;
      try {
        render(form, await api(path, 'PATCH', changes(form)));
        notice(message);
      } catch (error) {
        notice(error.message, true);
      } finally {
        button.disabled = false;
      }
    });
  }
  bind(camera, preferenceUrl, form => {
    const [width, height] = field(form, 'size').value.split(',').map(Number);
    return {camera: {device: field(form, 'device').value.trim(), width, height, fps: field(form, 'fps').valueAsNumber}};
  }, displayCamera, '카메라 설정을 저장했습니다. 다음 시작부터 적용됩니다.');
  bind(detection, preferenceUrl, form => ({habits: detectionChange(form)}), displayDetection,
    '감지 설정을 저장했습니다. 다음 시작부터 적용됩니다.');
  bind(delivery, preferenceUrl, form => {
    const result = {mode: field(form, 'mode').value, ntfy_server: field(form, 'ntfy_server').value.trim()};
    const topic = field(form, 'topic').value.trim();
    if (topic || field(form, 'clear_topic').checked) result.topic = field(form, 'clear_topic').checked ? '' : topic;
    return {delivery: result};
  }, displayDelivery, '알림 전송 설정을 적용했습니다.');
  bind(policy, policyUrl, form => {
    const change = {enabled: field(form, 'enabled').checked, cooldown_seconds: field(form, 'cooldown_seconds').valueAsNumber};
    for (const key of alertKeys) change[key] = {
      enabled: field(form, 'enabled-' + key).checked, threshold_seconds: field(form, 'threshold-' + key).valueAsNumber,
    };
    return change;
  }, (form, data) => { displayPolicy(form, data); displayQuickAlerts(quick, data); }, '경고 정책을 적용했습니다.');
  bind(profile, preferenceUrl, form => ({profile: {
    nickname: field(form, 'nickname').value.trim(),
    avatar: form.querySelector('[name=avatar]:checked')?.value ?? 'female',
  }}), displayProfile, '프로필을 저장했어요.');
  bind(goals, preferenceUrl, form => ({profile: {
    goals: Object.fromEntries(Object.keys(friends).map(key => [key, field(form, 'goal-' + key).valueAsNumber])),
    main_goal: field(form, 'main_goal').value,
  }}), displayGoals, '하루 목표를 저장했어요.');
  bind(quick, policyUrl, form => ({
    enabled: field(form, 'enabled').checked, cooldown_seconds: Number(field(form, 'cooldown_seconds').value),
  }), (form, data) => { displayQuickAlerts(form, data); displayPolicy(policy, data); }, '알림 설정을 저장했어요.');

  restore.addEventListener('click', async () => {
    restore.disabled = true;
    try {
      displayDetection(detection, await api(preferenceUrl + '/reset', 'POST'));
      notice('감지 기본값을 복원했습니다. 다음 카메라 시작부터 적용됩니다.');
    } catch (error) {
      notice(error.message, true);
    } finally {
      restore.disabled = false;
    }
  });

  async function showLatest(id, checks = 0) {
    const target = byId('delivery-state');
    try {
      const data = await api('/api/notifications?per_page=10');
      const latest = id == null ? data.items[0] : data.items.find(item => item.id === id);
      const reason = deliveryReason[latest?.reason] ?? latest?.reason;
      target.textContent = latest
        ? dateTime(latest.updated_at) + ' · ' + deliveryLabel[latest.status][0] + (reason ? ' · ' + reason : '')
        : '전송 기록 없음';
      if (id != null && checks < 16 && latest && ['pending', 'sending'].includes(latest.status)) {
        notificationPoll = setTimeout(() => showLatest(id, checks + 1), 2000);
      } else if (id != null) {
        refreshHistory();
      }
    } catch (error) {
      target.textContent = '전송 기록을 조회하지 못했습니다.';
    }
  }
  test.addEventListener('click', async () => {
    clearTimeout(notificationPoll);
    test.disabled = true;
    try {
      const result = await api('/api/notifications/test', 'POST');
      notice('테스트 알림을 등록했습니다.');
      showLatest(result.id);
    } catch (error) {
      notice(error.message, true);
    } finally {
      test.disabled = false;
    }
  });
  byId('clear-demo')?.addEventListener('click', async event => {
    if (!window.confirm('현재 데모의 합성 습관 기록과 알림을 모두 지울까요?')) return;
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await api('/api/dashboard/demo/reset', 'POST', {confirm: true});
      clearTimeout(notificationPoll);
      showLatest();
      refreshHistory();
      notice('데모 기록과 알림을 지웠습니다.');
    } catch (error) {
      notice(error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  api(preferenceUrl).then(data => {
    displayCamera(camera, data);
    displayDetection(detection, data);
    displayDelivery(delivery, data);
    displayProfile(profile, data);
    displayGoals(goals, data);
    confirmSeconds = data.habits.confirm_s;
    restore.disabled = false;
    for (const form of [camera, detection, delivery, profile, goals]) form.querySelector('[type=submit]').disabled = false;
  }).catch(error => notice(error.message, true));
  api(policyUrl).then(data => {
    displayPolicy(policy, data);
    displayQuickAlerts(quick, data);
    for (const form of [policy, quick]) form.querySelector('[type=submit]').disabled = false;
  }).catch(error => notice(error.message, true));
  poll(async () => showSystem(await api('/api/camera/status'), confirmSeconds), 3000);
  showLatest();
}
