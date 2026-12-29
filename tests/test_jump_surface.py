"""障害戦が「芝」や空のまま記録に入り、平地の集計に混ざらないことを確かめる（2026-12-30）。

7〜8月の障害6レースが、芝4・空2で data_jra に入っていた。取り込みの直しと、たまった記録そのものの両方を見る。
"""
import glob
import json
import os
import re

import pytest

import jra_bias

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JUMP_NAME = re.compile(r'障害|ジャンプ|JS$')


def db_page(title, course):
    """db.netkeiba の結果ページの形（列は parse_race が使う分だけ）。"""
    return f"""<h1>netkeiba</h1><div class="data_intro"><dl><dt>9 R</dt><dd><h1>{title}</h1>
      <p><span>{course} / 天候 : 晴 / 芝 : 良 / 発走 : 16:55</span></p></dd></dl></div>
      <table class="race_table_01"><tr><th>着順</th><th>枠番</th><th>馬番</th><th>馬名</th><th>タイム</th><th>通過</th><th>上り</th></tr>
      <tr><td>1</td><td>6</td><td>7</td><td>ソレルビュレット</td><td>3:18.0</td><td>4-4-3-2</td><td>13.2</td></tr></table>"""


@pytest.mark.parametrize('title,course,want', [
    ('障害3歳以上未勝利', '障芝 左3000m', ('障', 3000)),
    ('障害3歳以上未勝利', '障芝 外-内2850m', ('障', 2850)),
    ('新潟JS', '障芝 外-内3250m', ('障', 3250)),
    ('障害3歳以上未勝利', '障芝 ダート2880m', ('障', 2880)),
    ('古都S', '芝右 外3000m', ('芝', 3000)),
    ('3歳以上1勝クラス', 'ダ左1800m', ('ダ', 1800)),
])
def test_dbの結果ページで障害を芝と読まない(title, course, want):
    race = jra_bias.parse_race(db_page(title, course), '202607020309')
    assert (race['馬場'], race['距離']) == want


def problems(races):
    """障害なのに障害と書かれていないレースと、芝ダ障・距離が空のレース。"""
    out = []
    for r in races:
        # 障害の上がりは1ハロン平均（13秒台）で入る。平地の3ハロンは30秒を切らないので、名前が無くても分かる
        jump = JUMP_NAME.search(r.get('レース名') or '') or (r.get('上がり3F') or 99) < 20
        if r.get('馬場') not in ('芝', 'ダ', '障') or not r.get('距離') or (jump and r['馬場'] != '障'):
            out.append((r['race_id'], r.get('レース名'), r.get('馬場'), r.get('距離')))
    return out


def test_たまった結果に_芝のままの障害が無い():
    bad = []
    for path in sorted(glob.glob(os.path.join(ROOT, 'data_jra', '*.json'))):
        with open(path, encoding='utf-8') as f:
            bad += problems(json.load(f))
    assert bad == []


def test_見張りは誤りを見つける():
    base = {'race_id': 'x', '馬場': '芝', '距離': 3000}
    assert problems([{**base, 'レース名': '障害3歳以上未勝利', '上がり3F': 13.2}])
    assert problems([{**base, 'レース名': '名前では分からない', '上がり3F': 13.2}])
    assert problems([{**base, 'レース名': '古都S', '上がり3F': 34.5, '馬場': None}])
    assert not problems([{**base, 'レース名': '古都S', '上がり3F': 34.5}])
