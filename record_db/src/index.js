// 検算とオッズの記録の保管庫（Cloudflare Workers ＋ D1）。
// GitHub Actions（record_db.yml → record_db.py）だけが読み書きする。消す口は作らない。
//
//   POST /rows  … [{kind, day, at, race_id, payload}] を書く。同じ鍵の行は中身が違うときだけ直す
//   GET  /rows?kind=&day=[&after_at=&after_race=] … その日の行を at, race_id の順に最大 PAGE 行

import { AuthError, fetchKeys, verify } from './oidc.js';

export const PAGE = 100;

const CREATE = `CREATE TABLE IF NOT EXISTS records (
  kind TEXT NOT NULL,
  day TEXT NOT NULL,
  at TEXT NOT NULL,
  race_id TEXT NOT NULL,
  payload TEXT NOT NULL CHECK (json_valid(payload)),
  written_at TEXT NOT NULL,
  PRIMARY KEY (kind, day, at, race_id)
) WITHOUT ROWID`;

// 1つの変数に全行を JSON で渡し、SQL の中でほどく（D1 の「変数は1文100個まで」に当たらない）。
const UPSERT = `INSERT INTO records (kind, day, at, race_id, payload, written_at)
SELECT value->>'kind', value->>'day', value->>'at', value->>'race_id', value->>'payload', ?2
FROM json_each(?1) WHERE true
ON CONFLICT (kind, day, at, race_id) DO UPDATE
SET payload = excluded.payload, written_at = excluded.written_at
WHERE records.payload <> excluded.payload`;

const SELECT = `SELECT at, race_id, payload FROM records
WHERE kind = ?1 AND day = ?2 AND (at, race_id) > (?3, ?4)
ORDER BY at, race_id LIMIT ${PAGE}`;

export function createHandler(getKeys = fetchKeys) {
  return {
    async fetch(request, env) {
      const url = new URL(request.url);
      if (url.pathname !== '/rows') return new Response('not found', { status: 404 });
      try {
        const token = (request.headers.get('Authorization') || '').replace(/^Bearer /i, '');
        await verify(token, env, { getKeys });
      } catch (err) {
        if (err instanceof AuthError) return Response.json({ error: err.message }, { status: 401 });
        console.log(`認証の確認に失敗: ${err.message}`);
        return Response.json({ error: err.message }, { status: 503 });
      }
      try {
        if (request.method === 'POST') {
          const [, result] = await env.DB.batch([
            env.DB.prepare(CREATE),
            env.DB.prepare(UPSERT).bind(await request.text(), new Date().toISOString()),
          ]);
          return Response.json({ changed: result.meta.changes });
        }
        if (request.method === 'GET') {
          const q = (name) => url.searchParams.get(name) || '';
          const [, result] = await env.DB.batch([
            env.DB.prepare(CREATE),
            env.DB.prepare(SELECT).bind(q('kind'), q('day'), q('after_at'), q('after_race')),
          ]);
          return Response.json({ rows: result.results, more: result.results.length === PAGE });
        }
      } catch (err) {
        console.log(`DB の処理に失敗: ${err.message}`);
        return Response.json({ error: err.message }, { status: 500 });
      }
      return new Response('method not allowed', { status: 405 });
    },
  };
}

export default createHandler();
