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
  quiet(refresh);
  setInterval(() => { clock(); quiet(refresh); }, 60e3);
  document.addEventListener('visibilitychange', () => { clock(); quiet(refresh); });
})();
