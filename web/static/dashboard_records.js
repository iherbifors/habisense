import {api, byId, dateTime, deliveryLabel, deliveryReason, eventCells, fillRows, notice, number, tag} from './dashboard_common.js';

// kinds: 'events' (report page) and/or 'notifications' (settings developer section)
export function setupRecords(kinds = ['events'], form = byId('records-filters')) {
  const pagination = Object.fromEntries(kinds.map(kind => [kind, 1]));
  const version = Object.fromEntries(kinds.map(kind => [kind, 0]));
  const labels = {events: '기록', notifications: '알림'};
  let filters = new URLSearchParams();

  async function refresh(kind) {
    const requested = ++version[kind];
    const query = new URLSearchParams(kind === 'events' ? filters : undefined);
    query.set('page', pagination[kind]);
    query.set('per_page', 10);
    try {
      const data = await api('/api/' + kind + '?' + query);
      if (requested !== version[kind]) return;
      const meta = data.pagination;
      const pages = Math.max(1, Math.ceil(meta.total / meta.per_page));
      byId(kind + '-total').textContent = '전체 ' + number(meta.total) + '건';
      byId(kind + '-page').textContent = meta.page + ' / ' + pages + ' 페이지';
      byId(kind + '-previous').disabled = meta.page <= 1;
      byId(kind + '-next').disabled = meta.page >= pages;
      if (kind === 'events') {
        fillRows(byId('event-rows'), data.items.map(item => eventCells(item)), 6);
      } else {
        const rows = data.items.map(item => [
          dateTime(item.created_at), item.label, item.mode === 'dry_run' ? 'Dry Run' : 'ntfy',
          tag(deliveryLabel[item.status] ?? [item.status, '']),
          number(item.attempts), deliveryReason[item.reason] ?? item.reason ?? '—',
        ]);
        fillRows(byId('notification-rows'), rows, 6, '알림 전송 기록이 없습니다.');
      }
    } catch (error) {
      if (requested === version[kind]) notice(labels[kind] + ' 조회 · ' + error.message, true);
    }
  }

  function applyFilters() {
    notice();
    filters = new URLSearchParams();
    if (form) for (const [key, value] of new FormData(form)) if (value) filters.set(key, value);
    for (const kind of kinds) pagination[kind] = 1;
    const exportLink = byId('export-events');
    if (exportLink) exportLink.href = '/api/events/export.csv?' + filters;
    for (const kind of kinds) refresh(kind);
  }

  for (const kind of kinds) {
    for (const [name, diff] of [['previous', -1], ['next', 1]]) {
      byId(kind + '-' + name).addEventListener('click', () => {
        pagination[kind] += diff;
        for (const direction of ['previous', 'next']) byId(kind + '-' + direction).disabled = true;
        refresh(kind);
      });
    }
  }
  form?.addEventListener('submit', event => { event.preventDefault(); applyFilters(); });
  applyFilters();
  return () => kinds.forEach(refresh);
}
