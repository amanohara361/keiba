// 身分証の確認のテスト。ネットワークには接続しない。
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { AuthError, ISSUER, verify } from '../src/oidc.js';

const NOW = 1_800_000_000;
const ENV = { AUDIENCE: 'keiba-record-db', REPOSITORY_ID: '1', REPOSITORY_OWNER_ID: '2', REF: 'refs/heads/main' };
const GOOD = {
  iss: ISSUER, aud: 'keiba-record-db', repository_id: '1', repository_owner_id: '2',
  ref: 'refs/heads/main', nbf: NOW - 10, exp: NOW + 300,
};
const ALG = { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]) };
const pair = await crypto.subtle.generateKey(ALG, true, ['sign', 'verify']);
const jwk = { ...(await crypto.subtle.exportKey('jwk', pair.publicKey)), kid: 'k1' };

const enc = (v) => Buffer.from(typeof v === 'string' ? v : JSON.stringify(v)).toString('base64url');

async function sign(claims, header = { alg: 'RS256', kid: 'k1' }) {
  const body = `${enc(header)}.${enc(claims)}`;
  const sig = await crypto.subtle.sign('RSASSA-PKCS1-v1_5', pair.privateKey, new TextEncoder().encode(body));
  return `${body}.${Buffer.from(sig).toString('base64url')}`;
}
const check = (token, env = ENV) => verify(token, env, { getKeys: async () => [jwk], now: NOW });

test('このリポジトリの main なら通る', async () => {
  assert.equal((await check(await sign(GOOD))).repository_id, '1');
});

for (const [name, change] of Object.entries({
  発行元: { iss: 'https://example.com' },
  宛先: { aud: 'other' },
  ほかのリポジトリ: { repository_id: '9' },
  ほかの持ち主: { repository_owner_id: '9' },
  main以外の枝: { ref: 'refs/heads/x' },
  期限切れ: { exp: NOW - 61 },
  期限なし: { exp: undefined },
  まだ有効でない: { nbf: NOW + 61 },
})) {
  test(`通さない: ${name}`, async () => {
    await assert.rejects(check(await sign({ ...GOOD, ...change })), AuthError);
  });
}

test('通さない: 中身の書き換え・署名なし・壊れた形', async () => {
  const [h, , s] = (await sign(GOOD)).split('.');
  await assert.rejects(check(`${h}.${enc({ ...GOOD, extra: 1 })}.${s}`), AuthError);
  await assert.rejects(check(await sign(GOOD, { alg: 'none', kid: 'k1' })), AuthError);
  await assert.rejects(check(await sign(GOOD, { alg: 'RS256', kid: 'k2' })), AuthError);
  await assert.rejects(check(`${h}.${enc(GOOD)}.***`), AuthError);
  await assert.rejects(check(''), AuthError);
  await assert.rejects(check('a.b.c'), AuthError);
});

test('設定が欠けていれば誰も通さない', async () => {
  await assert.rejects(check(await sign({ ...GOOD, ref: undefined }), { ...ENV, REF: undefined }), AuthError);
});
