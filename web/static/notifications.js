'use strict';

const notificationPanel = byId('notification-panel');
const notificationRows = byId('notification-rows');
const notificationFeedback = byId('notification-feedback');
const notificationStates = {
  pending: '대기 중', sending: '전송 중', sent: 'ntfy 접수', mocked: '모의 전송', failed: '실패',
  uncertain: '전송 여부 불확실', suppressed: '쿨다운으로 억제', cancelled: '취소'
};
let notificationRefreshing = false;
let lastNotificationRefresh = 0;

async function refreshNotifications() {
  if (!notificationPanel.open || notificationRefreshing) return;
  notificationRefreshing = true;
  lastNotificationRefresh = Date.now();
  try {
    const response = await fetch('/api/notifications?per_page=5', {signal: AbortSignal.timeout(5000)});
    if (!response.ok) throw new Error();
    const {data} = await response.json();
    notificationRows.replaceChildren();
    for (const item of data.items) {
      const row = notificationRows.insertRow();
      const time = new Date(item.created_at).toLocaleString('ko-KR', {timeZone: 'Asia/Seoul'});
      const status = notificationStates[item.status];
      for (const value of [item.label, time, item.reason ? `${status} (${item.reason})` : status]) {
        row.insertCell().textContent = value;
      }
    }
    byId('notification-empty').textContent = data.items.length ? '' : '전송 기록이 없습니다.';
  } catch {
    notificationRows.replaceChildren();
    byId('notification-empty').textContent = '전송 기록을 불러오지 못했습니다.';
  } finally {
    notificationRefreshing = false;
  }
}

notificationPanel.addEventListener('toggle', refreshNotifications);
document.addEventListener('camera-status', () => {
  if (Date.now() - lastNotificationRefresh >= 5000) refreshNotifications();
});
byId('notification-test').addEventListener('click', async event => {
  const button = event.currentTarget;
  button.disabled = true;
  notificationFeedback.textContent = '';
  try {
    const response = await fetch('/api/notifications/test', {
      method: 'POST', headers: {'X-HabiSense': '1'}, signal: AbortSignal.timeout(5000)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error.message);
    notificationFeedback.textContent = `테스트 알림 요청 완료 · #${result.data.id}`;
    refreshNotifications();
  } catch (error) {
    notificationFeedback.textContent = `테스트 알림 요청 실패 · ${error.message}`;
  } finally {
    button.disabled = false;
  }
});
