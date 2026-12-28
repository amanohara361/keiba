"""repair_scan.py（毎朝の修理キックの入口）のテスト。"""
import datetime
import json

import repair_scan

NOW = datetime.datetime(2026, 12, 28, 21, 43, tzinfo=datetime.timezone.utc)      # 12-29 06:43 JST


def run(id_, name, conclusion, at):
    return {'id': id_, 'name': name, 'conclusion': conclusion, 'created_at': at, 'html_url': f'u/{id_}'}


def test_failed_run_followed_by_success_is_recovered():
    todo, recovered = repair_scan.failed_runs([
        run(1, 'バイアス蓄積', 'failure', '2026-12-20T12:37:58Z'),
        run(2, 'バイアス蓄積', 'success', '2026-12-20T17:00:00Z'),
        run(3, '直前検算', 'success', '2026-12-20T01:00:00Z'),
        run(4, '直前検算', 'failure', '2026-12-20T02:00:00Z'),
        run(5, '直前検算', 'timed_out', '2026-12-20T03:00:00Z'),
        run(6, '直前検算', None, '2026-12-20T04:00:00Z'),                       # 実行中は数えない
        run(7, 'pages build and deployment', 'failure', '2026-12-20T05:00:00Z'),
    ])
    assert [(t['key'], t['failures']) for t in todo] == [('run:5', 2)]
    assert [r['key'] for r in recovered] == ['run:1']


def test_bad_laps_reports_race_with_unusable_rows(tmp_path):
    race = {'race_id': 'R1', 'race': '有馬記念', 'source': 's', 'horses': [
        {'umaban': 1, 'usable': False, 'checks': ['範囲外']}, {'umaban': 2, 'usable': True}]}
    (tmp_path / 'R1.json').write_text(json.dumps(race), encoding='utf-8')
    found = repair_scan.bad_laps(str(tmp_path))
    assert found[0]['key'] == 'laps:R1' and '2頭中1頭' in found[0]['what'] and found[0]['reasons'] == ['範囲外']


def _scan(monkeypatch, runs, known=None, laps=(), nar=()):
    monkeypatch.setattr(repair_scan, 'bad_laps', lambda: list(laps))
    monkeypatch.setattr(repair_scan, 'nar_missing', lambda day: list(nar))
    return repair_scan.scan(NOW, 26, known or {}, lambda path: {'workflow_runs': runs})


def test_verdicts_and_known_items(monkeypatch):
    lap = {'key': 'laps:R1', 'what': 'x'}
    assert _scan(monkeypatch, [])['verdict'] == 'OK'
    assert _scan(monkeypatch, [], laps=[lap])['verdict'] == 'REPAIR'
    assert _scan(monkeypatch, [], laps=[lap], known={'laps:R1': '2026-12-29 PDFが欠けている'})['verdict'] == 'OK'


def test_unreadable_check_is_not_ok(monkeypatch):
    """点検できなかったのに「問題なし」と言わない。"""
    monkeypatch.setattr(repair_scan, 'bad_laps', lambda: [])
    monkeypatch.setattr(repair_scan, 'nar_missing', lambda day: [])

    def broken(path):
        raise OSError('403')
    report = repair_scan.scan(NOW, 26, {}, broken)
    assert report['verdict'] == 'UNKNOWN' and '403' in report['errors'][0]


def test_nar_day_is_japan_date(monkeypatch):
    seen = []
    monkeypatch.setattr(repair_scan, 'bad_laps', lambda: [])
    monkeypatch.setattr(repair_scan, 'nar_missing', lambda day: seen.append(day) or [])
    repair_scan.scan(NOW, 26, {}, lambda path: {'workflow_runs': []})
    assert seen == [datetime.date(2026, 12, 29)]


def test_fetch_runs_reads_next_page():
    pages = []

    def api(path):
        pages.append(path)
        return {'workflow_runs': [{}] * (100 if len(pages) == 1 else 3)}
    assert len(repair_scan.fetch_runs(NOW, api)) == 103 and 'page=2' in pages[1]
