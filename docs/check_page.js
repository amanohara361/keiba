// 検算ページ（report_html.py が作る）の動き。オッズや判定には触らず、見せ方だけを受け持つ。
(() => {
  const root = document.currentScript.dataset.root;
  const onLatest = root === '.';           // docs/index.html を開いているか
  const fresh = (url) => fetch(url, { cache: 'no-store' });
  const today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);   // 日本時間の日付
  const shown = document.querySelector('h1').textContent.slice(0, 10);

  // 日付を選ぶ
  async function dayNav() {
    const days = await (await fresh(`${root}/history/days.json`)).json();
    const nav = document.querySelector('.daynav');
    const select = nav.querySelector('select');
    const link = (day) => (day === days.at(-1) ? `${root}/index.html` : `${root}/history/${day}.html`);
    for (const day of [...days].reverse()) {
      const week = '日月火水木金土'[new Date(`${day}T00:00:00Z`).getUTCDay()];
      select.add(new Option(`${day}（${week}）`, day, false, day === shown));
    }
    select.addEventListener('change', () => { location.href = link(select.value); });
    const at = days.indexOf(shown);
    if (at > 0) nav.querySelector('.prev').href = link(days[at - 1]);
    if (at >= 0 && at < days.length - 1) nav.querySelector('.next').href = link(days[at + 1]);
    nav.hidden = false;
  }

  // 発走済みを薄くし、発走までの時間を出す
  function clock() {
    for (const el of document.querySelectorAll('[data-start]')) {
      const minutes = Math.ceil((new Date(el.dataset.start) - Date.now()) / 60e3);
      el.classList.toggle('started', minutes <= 0);
      const left = el.querySelector('.buy-left');
      if (!left) continue;
      if (minutes <= 0) left.textContent = '発走済み';
      else if (minutes < 60) left.textContent = `あと${minutes}分`;
      else left.textContent = '';
    }
  }

  // 結果（day_results.py が書く）を重ねる。まだ無いレースはそのまま
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  const yen = (n) => `${n.toLocaleString('ja-JP')}円`;
  const signed = (n) => `${n > 0 ? '+' : n < 0 ? '−' : '±'}${yen(Math.abs(n))}`;
  const placeOf = (r, umaban) => (r.ranks[umaban] ? `${r.ranks[umaban]}着` : r.out[umaban] || '');

  function showRace(block, r) {
    const box = el('div', 'result');
    box.append(el('div', 'section-label', '結果'));
    if (r.cancelled) box.append(el('div', 'note-line', 'レースは取りやめになりました（買い目は返還）'));
    const list = el('ol');
    for (const h of r.top) {
      const li = el('li');
      li.append(el('span', '', `${h.rank}着`), el('span', '', h.mark), el('span', '', h.umaban),
        el('span', 'name', h.name), el('span', 'ninki', h.ninki ? `${h.ninki}番人気` : ''));
      list.append(li);
    }
    box.append(list);
    if (r.payouts.length) {
      const more = el('details');
      const table = el('div', 'pay');
      r.payouts.forEach(([kind, horses, amount], i) => {
        const same = i > 0 && r.payouts[i - 1][0] === kind;
        table.append(el('span', '', same ? '' : kind), el('span', '', horses), el('span', '', yen(amount)));
      });
      more.append(el('summary', '', '払戻（100円あたり）'), table);
      box.append(more);
    }
    block.querySelector('.race-head').after(box);
    for (const tile of block.querySelectorAll('.mark[data-umaban]')) {
      const place = placeOf(r, tile.dataset.umaban);
      if (place) tile.append(el('div', `mark-rank${r.ranks[tile.dataset.umaban] <= 3 ? ' placed' : ''}`, place));
      if (tile.dataset.mark !== '◎' || !place) continue;
      const jump = document.querySelector(`.jump a[href="#${block.id}"]`);
      if (jump) jump.append(` ◎${place}`);
    }
  }

  function showBuy(item, r) {
    const back = r.bets.reduce((sum, b) => sum + b.back, 0);
    const text = r.bets.map((b) => `${b.bet} ${b.label}${b.back ? ` ${yen(b.back)}` : ''}`).join('／');
    item.classList.add('settled');
    item.append(el('div', `buy-result${back ? ' hit' : ''}`, text));
  }

  const filled = new Set();
  async function results() {
    const res = await fresh(`${root}/history/results/${shown}.json`);
    if (!res.ok) return;   // まだ1レースも終わっていない日・2026-12-30 以前
    const all = await res.json();
    for (const [id, r] of Object.entries(all)) {
      if (filled.has(id)) continue;
      filled.add(id);
      const block = document.getElementById(`r${id}`);
      if (block) showRace(block, r);
      const item = document.querySelector(`.buy-race[data-race="${id}"]`);
      if (item && r.bets.length) showBuy(item, r);
    }
    const lines = Object.values(all).flatMap((r) => r.bets);
    if (!lines.length) return;
    const stake = lines.reduce((sum, b) => sum + b.stake, 0);
    const back = lines.reduce((sum, b) => sum + b.back, 0);
    const buy = document.querySelector('.buy');
    const sum = buy.querySelector('.buy-sum') || buy.appendChild(el('div', 'buy-sum'));
    const waiting = [...buy.querySelectorAll('.buy-race:not(.stopped)')]
      .filter((e) => e.querySelector('.buy-line') && !all[e.dataset.race]).length;
    sum.textContent = `買い目どおりなら 購入 ${yen(stake)} → 払戻 ${yen(back)}（${signed(back - stake)}）`
      + (waiting ? `・結果待ち ${waiting}レース` : '');
  }

  // 新しい検算が出ていたら読み直す（スマホで開いたままでも古いオッズを見続けないように）
  async function refresh() {
    if (document.hidden || !(onLatest || shown === today())) return;
    const text = await (await fresh(location.pathname)).text();
    const version = text.match(/<body data-version="([^"]*)"/);
    if (!version || version[1] === document.body.dataset.version) return;
    if (sessionStorage.getItem('reloaded') === version[1]) return;   // 同じ版で読み直しを繰り返さない
    sessionStorage.setItem('reloaded', version[1]);
    location.reload();
  }

  const quiet = (work) => work().catch((err) => console.log(err));   // 圏外でも表示はそのまま使える
  clock();
  quiet(dayNav);
  const tick = () => {
    clock();
    if (document.hidden) return;
    quiet(refresh);
    if (onLatest || shown === today()) quiet(results);
  };
  quiet(results);
  quiet(refresh);
  setInterval(tick, 60e3);
  document.addEventListener('visibilitychange', tick);
})();
