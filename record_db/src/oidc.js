// GitHub Actions の身分証（OIDC トークン）を確かめる。
// 合言葉を発行して GitHub と Cloudflare の両方に貼る作業を無くすため、GitHub が実行ごとに
// 署名して渡す短命のトークンを使う。漏れても数分で切れ、ほかのリポジトリからは作れない。

export const ISSUER = 'https://token.actions.githubusercontent.com';
const LEEWAY = 60; // 秒。時計のずれの許容

export class AuthError extends Error {}

function bytes(b64url) {
  const b64 = b64url.replace(/-/g, '+').replace(/_/g, '/');
  return Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
}

function parse(part) {
  try {
    return JSON.parse(new TextDecoder().decode(bytes(part)));
  } catch {
    throw new AuthError('トークンの形が違います');
  }
}

export async function fetchKeys() {
  const res = await fetch(`${ISSUER}/.well-known/jwks`, { cf: { cacheTtl: 3600, cacheEverything: true } });
  if (!res.ok) throw new Error(`GitHub の公開鍵が取れません HTTP ${res.status}`);
  return (await res.json()).keys;
}

// 正しければ中身（claims）を返し、少しでも違えば AuthError。
export async function verify(token, env, { getKeys = fetchKeys, now = Date.now() / 1000 } = {}) {
  const parts = (token || '').split('.');
  if (parts.length !== 3) throw new AuthError('トークンがありません');
  const header = parse(parts[0]);
  const claims = parse(parts[1]);
  if (header.alg !== 'RS256') throw new AuthError('署名の方式が違います');
  const jwk = (await getKeys()).find((k) => k.kid === header.kid && k.kty === 'RSA');
  if (!jwk) throw new AuthError('署名の鍵が見つかりません');
  const algorithm = { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' };
  const key = await crypto.subtle.importKey('jwk', { kty: 'RSA', n: jwk.n, e: jwk.e }, algorithm, false, ['verify']);
  const signed = new TextEncoder().encode(`${parts[0]}.${parts[1]}`);
  let ok = false;
  try {
    ok = await crypto.subtle.verify(algorithm, key, bytes(parts[2]), signed);
  } catch {
    // 署名の部分が base64 として読めない
  }
  if (!ok) throw new AuthError('署名が合いません');
  if (!(claims.exp > now - LEEWAY)) throw new AuthError('期限切れです');
  if (claims.nbf && claims.nbf > now + LEEWAY) throw new AuthError('まだ有効ではありません');
  const want = {
    iss: ISSUER,
    aud: env.AUDIENCE,
    repository_id: env.REPOSITORY_ID,
    repository_owner_id: env.REPOSITORY_OWNER_ID,
    ref: env.REF,
  };
  for (const [name, value] of Object.entries(want)) {
    if (!value || claims[name] !== value) throw new AuthError(`${name} が違います`);
  }
  return claims;
}
