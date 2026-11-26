import {
  api, avatarImage, byId, changeText, characterImage, duration, fillRows, friends, habitOfBehavior, josa,
  notice, number, poll, seoulDay, shiftDay, write,
} from './dashboard_common.js';
import {chart, dailyPoints} from './dashboard_charts.js';
import {setupLive} from './dashboard_live.js';
import {setupRecords} from './dashboard_records.js';
import {setupSettings} from './dashboard_settings.js';

const habits = Object.keys(friends);
const seoulParts = (options, date = new Date()) =>
  new Intl.DateTimeFormat('ko-KR', {timeZone: 'Asia/Seoul', ...options}).format(date);

function swapImage(element, src, mood) {
  if (!element) return;
  if (element.getAttribute('src') !== src) element.src = src;
  element.classList.toggle('happy', mood === 'happy');
  element.classList.toggle('angry', mood === 'angry');
}

function setHabitCards(byHabit, previous, periodLabel) {
  for (const card of document.querySelectorAll('[data-habit]')) {
    const key = card.dataset.habit;
    const count = byHabit[key]?.count ?? 0;
    card.querySelector('[data-count]').textContent = number(count);
    const note = card.querySelector('[data-change]');
    if (previous) {
      const [text, tone] = changeText(count - (previous[key]?.count ?? 0), '번', periodLabel);
      note.textContent = text;
      note.className = tone;
    } else {
      note.textContent = '—';
    }
  }
}

function tickClock() {
  const now = new Date();
  write('clock', seoulParts({hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}, now));
  write('today-long', seoulParts({dateStyle: 'full'}, now));
  const hour = Number(seoulParts({hour: 'numeric', hourCycle: 'h23'}, now).replace(/\D/g, ''));
  write('greeting', hour >= 5 && hour < 11 ? '좋은 아침이에요' : hour < 17 && hour >= 11 ? '좋은 오후예요'
    : hour >= 17 && hour < 22 ? '좋은 저녁이에요' : '오늘도 수고했어요');
}

function showStage(text, status, tone, habit, mood) {
  const pill = byId('stage-status');
  pill.className = 'status ' + tone;
  pill.querySelector('span').textContent = status;
  write('stage-bubble', text);
  write('stage-name', friends[habit].name);
  write('stage-role', friends[habit].short + ' 친구');
  const image = byId('stage-character');
  swapImage(image, characterImage(habit, mood), mood);
  image.alt = friends[habit].name + (mood === 'angry' ? ' · 속상한 표정' : ' · 기뻐하는 표정');
  byId('stage').dataset.mood = mood;
}

async function home() {
  const today = seoulDay(new Date());
  const requests = await Promise.allSettled([
    api('/api/dashboard/settings'), api('/api/stats/today'),
    api('/api/stats/today?date=' + shiftDay(today, -1)), api('/api/camera/status'),
  ]);
  const [settings, stats, yesterday, camera] = requests.map(item => item.value);
  if (!settings || !stats) {
    notice('오늘 기록을 불러오지 못했어요. 서버가 실행 중인지 확인하세요.', true);
    return;
  }
  notice();
  const profile = settings.profile;
  write('nickname', profile.nickname);
  const avatar = byId('profile-avatar');
  if (avatar.getAttribute('src') !== avatarImage(profile.avatar)) avatar.src = avatarImage(profile.avatar);

  const main = profile.main_goal;
  const goal = profile.goals[main];
  const count = stats.by_habit[main].count;
  const over = count - goal;
  const used = goal ? Math.min(1, count / goal) : count ? 1 : 0;
  write('goal-title', friends[main].short + ' 하루 ' + number(goal) + '회 이하');
  write('goal-meta', number(count) + ' / ' + number(goal) + '회 · ' + (over > 0 ? '목표를 넘었어요' : '목표 지키는 중'));
  write('goal-percent', Math.round(used * 100) + '%');
  byId('goal-fill').style.width = used * 100 + '%';
  byId('goal-bar').setAttribute('aria-valuenow', String(Math.round(used * 100)));
  byId('goal-bar').classList.toggle('over', over > 0);
  setHabitCards(stats.by_habit, yesterday?.by_habit, '어제');

  const detected = camera?.state === 'running'
    ? Object.entries(camera.habits?.behaviors ?? {}).filter(([, item]) => item.state === 'DETECTED')
      .map(([key]) => habitOfBehavior[key]).filter(Boolean)
    : [];
  if (detected.length) {
    const habit = detected.includes(main) ? main : detected[0];
    showStage(friends[habit].name + '가 아파해요! 지금 ' + friends[habit].short + ' 중이에요', '지금 감지 중',
      'danger', habit, 'angry');
  } else if (over > 0) {
    showStage('오늘은 목표를 ' + number(over) + '번 넘었어요. 내일은 같이 참아 봐요', '목표 초과', 'warn', main, 'angry');
  } else if (goal > 0 && over === 0) {
    showStage('이제 한 번만 더 하면 목표를 넘어요. 조금만 힘내요!', '아슬아슬해요', 'warn', main, 'happy');
  } else {
    showStage(count === 0 ? '오늘은 아직 한 번도 안 했어요. 최고예요!' : '오늘 정말 잘 참고 있어요!',
      '목표 달성 중', 'good', main, 'happy');
  }
}

function setupReport() {
  const periodLabel = {today: '어제', weekly: '그 전 7일', monthly: '그 전 30일'};
  const subject = {today: '오늘은', weekly: '최근 7일은', monthly: '최근 30일은'};
  const tabs = [...document.querySelectorAll('[data-period]')];
  let requestVersion = 0;
  const initial = new URLSearchParams(location.search).get('period');
  let period = periodLabel[initial] ? initial : 'weekly';

  async function load() {
    const version = ++requestVersion;
    for (const tab of tabs) tab.setAttribute('aria-pressed', String(tab.dataset.period === period));
    const end = seoulDay(new Date());
    const span = {today: 1, weekly: 7, monthly: 30}[period];
    try {
      const settings = await api('/api/dashboard/settings');
      const {main_goal: main, goals} = settings.profile;
      const [current, previous, mainOnly] = await Promise.all([
        api('/api/stats/' + period),
        period === 'today' ? api('/api/stats/today?date=' + shiftDay(end, -1))
          : api('/api/stats/weekly?start=' + shiftDay(end, 1 - 2 * span) + '&end=' + shiftDay(end, -span)),
        api('/api/stats/' + period + '?habit_type=' + main),
      ]);
      if (version !== requestVersion) return;
      notice();
      const now = current.totals.count, before = previous.totals.count, diff = now - before;
      let title, mood = diff > 0 ? 'angry' : 'happy';
      if (now === 0 && before === 0) title = '기록된 습관이 하나도 없어요!';
      else if (before === 0) title = subject[period] + ' 습관이 ' + number(now) + '번 기록됐어요';
      else if (diff === 0) title = subject[period] + ' ' + josa(periodLabel[period], '과', '와') + ' 습관 횟수가 같아요';
      else title = subject[period] + ' ' + periodLabel[period] + '보다 습관이 ' +
        Math.round(Math.abs(diff) * 100 / before) + '% ' + (diff < 0 ? '줄었어요!' : '늘었어요');
      const reduced = habits.map(key => [key, current.by_habit[key].count - previous.by_habit[key].count])
        .sort((a, b) => a[1] - b[1])[0];
      const parts = [];
      if (reduced && reduced[1] < 0) parts.push('가장 많이 줄어든 습관은 ' + friends[reduced[0]].short + '예요.');
      const goal = goals[main];
      if (period === 'today') {
        const over = mainOnly.totals.count - goal;
        parts.push(over > 0 ? friends[main].short + ' 목표를 ' + number(over) + '번 넘었어요.'
          : friends[main].short + ' 목표를 지키고 있어요.');
        if (over > 0) mood = 'angry';
      } else {
        const kept = mainOnly.daily.filter(day => day.count <= goal).length;
        parts.push(friends[main].short + ' 목표를 ' + mainOnly.daily.length + '일 중 ' + kept + '일 지켰어요.');
      }
      write('summary-title', title);
      write('summary-text', parts.join(' '));
      const image = byId('summary-character');
      swapImage(image, characterImage(main, mood), mood);
      image.alt = friends[main].name + (mood === 'angry' ? ' · 속상한 표정' : ' · 기뻐하는 표정');
      setHabitCards(current.by_habit, previous.by_habit, periodLabel[period]);

      if (period === 'today') {
        write('report-trend-title', '시간대별 습관 횟수');
        write('report-trend-hint', '오늘 몇 시에 습관이 나왔는지 확인해요');
        chart('report-trend', current.hourly.map(item => ({value: item.count, label: String(item.hour).padStart(2, '0') + '시'})), true);
      } else {
        write('report-trend-title', '날짜별 ' + friends[main].short + ' 횟수');
        write('report-trend-hint', '점선 아래는 하루 목표(' + goal + '회)를 지킨 날이에요 · 빨간 점은 넘은 날');
        chart('report-trend', dailyPoints(mainOnly.daily), false, {
          goal, goalPoints: mainOnly.daily.map(day => day.count),
        });
      }
      chart('report-hourly', current.hourly.map(item => ({
        value: item.count, label: String(item.hour).padStart(2, '0') + '시',
      })), true);
      const rows = ['left', 'right', 'unknown'].filter(side => side !== 'unknown' || current.leg_sides[side].count);
      fillRows(byId('leg-comparison'), rows.map(side => {
        const leg = current.leg_sides[side];
        return [{left: '왼쪽', right: '오른쪽', unknown: '좌우 미기록'}[side],
          number(leg.count) + '건', number(leg.repetition_count) + '회', duration(leg.total_duration_seconds)];
      }), 4);
      write('most-frequent', current.most_frequent_habit
        ? '가장 자주 감지된 습관 · ' + current.most_frequent_habit.label : '이 기간에는 기록이 없어요.');
    } catch (error) {
      if (version === requestVersion) notice(error.message, true);
    }
  }

  for (const tab of tabs) tab.addEventListener('click', () => {
    period = tab.dataset.period;
    const url = new URL(location.href);
    url.searchParams.set('period', period);
    history.replaceState(null, '', url);
    load();
  });
  const details = byId('details');
  details.addEventListener('toggle', () => {
    details.querySelector('.chev').textContent = details.open ? '접기' : '펼치기';
  });
  if (location.hash === '#history') details.open = true;
  load();
  setupRecords(['events']);
}

write('seoul-date', seoulParts({dateStyle: 'long'}));

switch (document.body.dataset.view) {
  case 'home': tickClock(); setInterval(tickClock, 1000); poll(home, 5000); break;
  case 'live': setupLive(); break;
  case 'report': setupReport(); break;
  case 'settings': setupSettings(); break;
}
