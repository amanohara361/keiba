// その日に何時、どのワークフローを起こすかを決める（判定はしない。時刻を数えるだけ）。
//
// 置き換える Routine（docs/検算キック手順.md・docs/収集キック手順.md）
//   収集キック・中央カード  card.yml      金土 21:07 / 土日 01:07・03:07
//   収集キック・バイアス    bias.yml      土日 11:37 / 21:37
//   収集キック・地方カード  nar_card.yml  毎日 04:07 / 06:07
//   検算キック・中央        check.yml     土日 10:07 / 12:07 / 13:07 / 14:07 / 15:07
//   検算キック・地方 昼・夜 nar_check.yml 毎日 14:07 / 16:07 / 18:37 / 19:37
// schedule だけで動いていた nar_bias.yml（毎日 18:07 / 19:07）・review.yml（火 09:17）も起こす。
// に加えて、check_follow.yml（目覚まし）の役を引き取る：
//   data/bets/<日付>.json の各レースの発走 LEAD 分前に検算を起こす（quiet=true）。
//
// 時計が起こす検算はすべて from_follow=true で起こす。check.yml / nar_check.yml は
// from_follow=true のとき follow.py kick を呼ばないので、目覚ましと二重にならない。

export const LEAD_MINUTES = 12;   // follow.py と同じ
export const MERGE_MINUTES = 4;   // これ以内に並ぶ検算は1回にまとめる（follow.py と同じ）

// dow: 0=日 … 6=土（JST）
const WEEKEND = [0, 6];
const EVERYDAY = [0, 1, 2, 3, 4, 5, 6];

export const FIXED_JOBS = [
  { name: 'card', workflow: 'card.yml', days: [5, 6], times: ['21:07'] },
  { name: 'card', workflow: 'card.yml', days: WEEKEND, times: ['01:07', '03:07'] },
  { name: 'bias', workflow: 'bias.yml', days: WEEKEND, times: ['11:37', '21:37'] },
  { name: 'nar_card', workflow: 'nar_card.yml', days: EVERYDAY, times: ['04:07', '06:07'] },
  // 以下2本は Routine が無く schedule だけで動いていた（遅れて着く）。時計で定時に起こす。
  { name: 'nar_bias', workflow: 'nar_bias.yml', days: EVERYDAY, times: ['18:07', '19:07'] },
  { name: 'review', workflow: 'review.yml', days: [2], times: ['09:17'] },
  // 中央の検算は土日に加え、買い目ファイルに中央のレースがある日（祝日開催）も起こす。
  { name: 'check', workflow: 'check.yml', days: WEEKEND, org: 'jra',
    times: ['10:07', '12:07', '13:07', '14:07', '15:07'] },
  { name: 'nar_check', workflow: 'nar_check.yml', days: EVERYDAY, org: 'nar',
    times: ['14:07', '16:07', '18:37', '19:37'] },
];

const CHECK_WORKFLOW = { jra: 'check.yml', nar: 'nar_check.yml' };

// Date（UTC の瞬間）→ JST の { date: 'YYYY-MM-DD', dow, hm: 'HH:MM', min: 0..1439 }
export function jst(instant) {
  const t = new Date(instant.getTime() + 9 * 3600 * 1000);
  const p = (n) => String(n).padStart(2, '0');
  const hh = t.getUTCHours();
  const mm = t.getUTCMinutes();
  return {
    date: `${t.getUTCFullYear()}-${p(t.getUTCMonth() + 1)}-${p(t.getUTCDate())}`,
    dow: t.getUTCDay(),
    hm: `${p(hh)}:${p(mm)}`,
    min: hh * 60 + mm,
  };
}

function toMin(hm) {
  const m = /^(\d{1,2}):(\d{2})/.exec(String(hm ?? ''));
  if (!m) return null;
  const v = Number(m[1]) * 60 + Number(m[2]);
  return v >= 0 && v < 24 * 60 ? v : null;
}

function toHm(min) {
  const p = (n) => String(n).padStart(2, '0');
  return `${p(Math.floor(min / 60))}:${p(min % 60)}`;
}

// bets: data/bets/<日付>.json の中身（無ければ null）。races[].org / start_time を使う。
// 返り値：[{ at: 'HH:MM', workflow, inputs, kind: 'fixed'|'post', job }]（時刻順）
export function dayPlan(date, dow, bets) {
  const posts = { jra: [], nar: [] };
  for (const r of bets?.races ?? []) {
    const org = r.org || 'jra';
    const m = toMin(r.start_time);
    if (m !== null && posts[org]) posts[org].push(m);
  }
  const out = [];

  for (const job of FIXED_JOBS) {
    const runs = job.days.includes(dow) || (job.org === 'jra' && posts.jra.length > 0);
    if (!runs) continue;
    for (const hm of job.times) {
      const inputs = job.org ? { date, from_follow: 'true', quiet: 'false' } : {};
      out.push({ at: hm, min: toMin(hm), workflow: job.workflow, inputs, kind: 'fixed', job: job.name });
    }
  }

  // 発走 LEAD 分前。同じ検算の定時（fixed）か、先に決めた発走前と MERGE 分以内なら足さない。
  for (const org of ['jra', 'nar']) {
    const wf = CHECK_WORKFLOW[org];
    const taken = out.filter((e) => e.workflow === wf).map((e) => e.min);
    for (const post of [...new Set(posts[org])].sort((a, b) => a - b)) {
      const wake = post - LEAD_MINUTES;
      if (wake < 0) continue;
      if (taken.some((t) => Math.abs(t - wake) <= MERGE_MINUTES)) continue;
      taken.push(wake);
      out.push({ at: toHm(wake), min: wake, workflow: wf,
        inputs: { date, from_follow: 'true', quiet: 'true' }, kind: 'post', job: `${org}_post` });
    }
  }

  out.sort((a, b) => a.min - b.min || a.workflow.localeCompare(b.workflow));
  return out;
}

// いまの1分（JST）に起こすもの。
export function dueNow(instant, bets) {
  const now = jst(instant);
  return dayPlan(now.date, now.dow, bets).filter((e) => e.min === now.min);
}

// 発走前の検算を数えるために、買い目ファイルを読む必要がある時間帯か
// （中央の最初の発走前〜地方の最終。無駄な GitHub API 呼び出しを減らすだけ）。
export function needsBets(instant) {
  const { min } = jst(instant);
  return min >= 9 * 60 && min <= 21 * 60 + 30;
}
