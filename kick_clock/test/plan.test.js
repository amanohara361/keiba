// node --test kick_clock/test
import test from 'node:test';
import assert from 'node:assert/strict';
import { dayPlan, dueNow, jst } from '../src/plan.js';

const at = (plan, wf) => plan.filter((e) => e.workflow === wf).map((e) => `${e.at}${e.kind === 'post' ? '*' : ''}`);

test('JST 換算', () => {
  const t = jst(new Date('2026-12-12T16:07:00Z')); // UTC 土 16:07 = JST 12/13(日) 01:07
  assert.equal(t.date, '2026-12-13');
  assert.equal(t.dow, 0);
  assert.equal(t.hm, '01:07');
});

test('平日・買い目なし：地方の収集と検算だけ（今の Routine と同じ）', () => {
  const p = dayPlan('2026-12-15', 2, null);
  assert.deepEqual(at(p, 'nar_card.yml'), ['04:07', '06:07']);
  assert.deepEqual(at(p, 'nar_check.yml'), ['14:07', '16:07', '18:37', '19:37']);
  assert.deepEqual(at(p, 'check.yml'), []);
  assert.deepEqual(at(p, 'card.yml'), []);
  assert.deepEqual(at(p, 'bias.yml'), []);
  assert.deepEqual(at(p, 'nar_bias.yml'), ['18:07', '19:07']);
  assert.deepEqual(at(p, 'review.yml'), []); // 週次レビューは schedule のまま
});

test('金曜：中央カードの前夜 21:07', () => {
  assert.deepEqual(at(dayPlan('2026-12-18', 5, null), 'card.yml'), ['21:07']);
});

test('土曜：カード3回・バイアス2回・中央の定時検算5回', () => {
  const p = dayPlan('2026-12-19', 6, null);
  assert.deepEqual(at(p, 'card.yml'), ['01:07', '03:07', '21:07']);
  assert.deepEqual(at(p, 'bias.yml'), ['11:37', '21:37']);
  assert.deepEqual(at(p, 'check.yml'), ['10:07', '12:07', '13:07', '14:07', '15:07']);
});

test('日曜は前夜カードが無い', () => {
  assert.deepEqual(at(dayPlan('2026-12-20', 0, null), 'card.yml'), ['01:07', '03:07']);
});

test('発走12分前を足し、定時と4分以内なら定時に任せる', () => {
  const bets = { races: [
    { org: 'jra', start_time: '15:10' },   // 14:58。定時から離れているので足す
    { org: 'jra', start_time: '12:20' },   // 12:08。定時 12:07 と1分 → 足さない
    { org: 'jra', start_time: '15:45' },   // 15:33
    { org: 'nar', start_time: '20:05' },   // 19:53
    { org: 'nar', start_time: '20:05' },   // 同じ時刻は1回
  ] };
  const p = dayPlan('2026-12-19', 6, bets);
  assert.deepEqual(at(p, 'check.yml'), ['10:07', '12:07', '13:07', '14:07', '14:58*', '15:07', '15:33*']);
  assert.deepEqual(at(p, 'nar_check.yml'), ['14:07', '16:07', '18:37', '19:37', '19:53*']);
  const post = p.find((e) => e.at === '14:58');
  assert.deepEqual(post.inputs, { date: '2026-12-19', from_follow: 'true', quiet: 'true' });
  const fixed = p.find((e) => e.at === '10:07');
  assert.equal(fixed.inputs.quiet, 'false');
  assert.equal(fixed.inputs.from_follow, 'true'); // 目覚ましの連鎖を起こさない
});

test('祝日想定の平日でも中央の買い目があれば中央の検算を起こす', () => {
  const p = dayPlan('2026-12-28', 1, { races: [{ org: 'jra', start_time: '15:25' }] });
  assert.deepEqual(at(p, 'check.yml'), ['10:07', '12:07', '13:07', '14:07', '15:07', '15:13*']);
  assert.deepEqual(at(p, 'card.yml'), []); // カードの収集は今と同じく土日だけ（祝日は spot-predict）
});

test('収集系は inputs 空（今の Routine と同じ）', () => {
  for (const e of dayPlan('2026-12-19', 6, null).filter((e) => !e.workflow.includes('check'))) {
    assert.deepEqual(e.inputs, {});
  }
});

test('dueNow はその1分のものだけ', () => {
  // 2026-12-19(土) 10:07 JST = 01:07 UTC
  const due = dueNow(new Date('2026-12-19T01:07:00Z'), null);
  assert.deepEqual(due.map((e) => e.workflow), ['check.yml']);
  assert.equal(dueNow(new Date('2026-12-19T01:08:00Z'), null).length, 0);
});
