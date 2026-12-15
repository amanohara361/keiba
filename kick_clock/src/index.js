// キックの時計（Cloudflare Workers Cron）。毎分1回起き、plan.js の予定に当たる
// ワークフローを workflow_dispatch で起こす。取得・検算・メールは従来どおり Actions が行う。
//
// 環境変数（wrangler.toml の [vars]／ダッシュボード）
//   MODE   off    … 何もしない（緊急停止）
//          shadow … 起こすはずのものをログに書くだけ（既定。今の Routine と並走して照合する）
//          live   … 実際に起こす
//   REPO   amanohara361/keiba
//   REF    main
// シークレット（wrangler secret put）
//   GITHUB_TOKEN … このリポジトリだけ・Actions: Read and write・Contents: Read-only の fine-grained token
//   STATUS_KEY   … 任意。/status?key=… で今日の予定を見るときの合言葉

import { dayPlan, dueNow, jst, needsBets } from './plan.js';

const UA = 'kick-clock';

async function gh(env, path, init = {}) {
  return fetch(`https://api.github.com/repos/${env.REPO}${path}`, {
    ...init,
    headers: {
      Accept: 'application/vnd.github+json',
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': UA,
      ...(init.headers || {}),
    },
  });
}

// data/bets/<日付>.json。無い・読めないときは null（定時の分だけ起こす）。
async function loadBets(env, date) {
  const res = await gh(env, `/contents/data/bets/${date}.json?ref=${env.REF || 'main'}`, {
    headers: { Accept: 'application/vnd.github.raw+json' },
  });
  if (res.status === 404) return null;
  if (!res.ok) {
    console.log(`bets ${date}: HTTP ${res.status}`);
    return null;
  }
  try {
    return await res.json();
  } catch {
    console.log(`bets ${date}: JSON を読めません`);
    return null;
  }
}

async function dispatch(env, entry) {
  const body = JSON.stringify({ ref: env.REF || 'main', inputs: entry.inputs });
  for (let attempt = 1; attempt <= 2; attempt++) {
    const res = await gh(env, `/actions/workflows/${entry.workflow}/dispatches`, {
      method: 'POST', body, headers: { 'Content-Type': 'application/json' },
    });
    if (res.status === 204) return true;
    console.log(`dispatch ${entry.workflow} 失敗 HTTP ${res.status}: ${(await res.text()).slice(0, 300)}`);
  }
  return false;
}

export default {
  async scheduled(event, env, ctx) {
    const mode = env.MODE || 'shadow';
    if (mode === 'off') return;
    // 遅れて起きても、予定の1分（scheduledTime）で数える。
    const instant = new Date(event.scheduledTime);
    const now = jst(instant);
    const bets = needsBets(instant) ? await loadBets(env, now.date) : null;
    const due = dueNow(instant, bets);
    for (const e of due) {
      const label = `${now.date} ${e.at} ${e.kind} ${e.workflow} ${JSON.stringify(e.inputs)}`;
      if (mode !== 'live') {
        console.log(`[shadow] ${label}`);
        continue;
      }
      const ok = await dispatch(env, e);
      console.log(`[live] ${ok ? 'OK' : 'NG'} ${label}`);
    }
  },

  // 今日（?date=YYYY-MM-DD で指定日）の予定を返す。STATUS_KEY を設定したときだけ開く。
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname !== '/status' || !env.STATUS_KEY || url.searchParams.get('key') !== env.STATUS_KEY) {
      return new Response('not found', { status: 404 });
    }
    const today = jst(new Date());
    const date = url.searchParams.get('date') || today.date;
    const dow = new Date(`${date}T00:00:00Z`).getUTCDay();
    const bets = await loadBets(env, date);
    const plan = dayPlan(date, dow, bets).map(({ at, kind, workflow, inputs }) => ({ at, kind, workflow, inputs }));
    return Response.json({ mode: env.MODE || 'shadow', date, bets: bets ? 'あり' : 'なし', plan });
  },
};
