#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""docs/コース特性_地方.md のコース表を作る（2026-12-16）。

入力：raw_nar/*.json（地方競馬総合ガイド2026・各主催者の公式と、うまめしのコース別ページを WebFetch で読み取ったもの）。
数字の扱い・印の意味は中央の build_table.py と同じ。地方は全部ダートで、距離で逃げの勝率が大きく変わるので、
勝ちパターン・前後比の基準（中央値）は芝ダ別ではなく距離帯別（〜1000／1100〜1300／1400〜1600／1650〜）に取る。

    python docs/調査/コース特性/build_table_nar.py
"""

import glob
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_table as bt  # noqa: E402

DOC = os.path.join(HERE, '..', '..', 'コース特性_地方.md')
TRACK_ORDER = ['門別', '盛岡', '水沢', '浦和', '船橋', '大井', '川崎', '金沢', '笠松', '名古屋', '園田', '姫路', '高知', '佐賀']
BANDS = ((1000, '〜1000m'), (1300, '1100〜1300m'), (1600, '1400〜1600m'), (99999, '1650m〜'))

# 場ごとの主の資質（形状から）。コースごとの足し引きは下の SHITSU。
TRACK = {
    '大井': ['瞬発力【形】外回りはゴールまで386m（地方最長級）・砂厚9cm'],
    '川崎': ['器用さ【形】1周1200m・タイトなコーナー'],
    '船橋': ['持続力（ロングスパート）【形】スパイラルカーブ（入口が緩く出口がきつい）・ゴールまで308m'],
    '浦和': ['先行力【形】1周1200m・ゴールまで220m', '器用さ【形】小回り'],
    '門別': ['瞬発力【説】外回りは直線が長くカーブが緩い。公式「追い込み馬でも届く」'],
    '盛岡': ['パワー（坂）【形】高低差4.4m（地方で最大級）・直線に上り坂', 'スタミナ【説】公式「スタミナが鍵」'],
    '水沢': ['先行力【形】1周1200m・ゴールまで245m・平坦', '器用さ【形】コーナーが多い'],
    '金沢': ['先行力【形】1周1200m・ゴールまで236m・平坦'],
    '笠松': ['先行力【形】1周1100m・ゴールまで201m', '器用さ【説】公式「コーナーを使っての追い込みが難しい」'],
    '名古屋': ['先行力【形】1周1180m・ゴールまで240m（2022年の弥富移転後）'],
    '園田': ['先行力【形】1周1051m・ゴールまで213m', '器用さ【形】小回り・3〜4角はスパイラル'],
    '姫路': ['先行力【説】3〜4コーナーがきつく馬群がばらけにくい（ゴールまで230m）'],
    '高知': ['持続力（ロングスパート）【説】向正面と大きな3〜4コーナーを使って長くスパートできる馬', 'パワー（砂）【説】内ラチ沿いの砂が深い（公式）'],
    '佐賀': ['パワー（砂）【説】砂の粒が大きい（公式）・インほど砂が深い', '先行力【形】ゴールまで200m'],
}

# コースごとの足し（先頭に入れたいものは '!' を付ける）
SHITSU = {
    '大井1400': ['!先行力【説】ゲートとダッシュ力・1角まで150m'],
    '大井1500': ['!先行力【形】内回り（ゴールまで286m）'],
    '大井1600': ['!先行力【形】内回り（ゴールまで286m）', '持続力（ロングスパート）【説】良い脚を長く使えるタイプ'],
    '大井1650': ['スタミナ【説】1700〜1800mでも持つくらい', '先行力【説】ゲートの出と序盤のダッシュ'],
    '大井2000': ['スタミナ【形】2000m'],
    '大井2400': ['スタミナ【形】2400m'],
    '川崎900': ['!先行力【説】スピードはあるがスタミナが無い馬に向く'],
    '川崎1500': ['先行力【説】楽に好位抜け出しができるか'],
    '川崎2100': ['スタミナ【形】2100m・小回りを1周半'],
    '船橋1200': ['先行力【説】3コーナーで2番手にスムーズに付けられる'],
    '船橋1500': ['!先行力【説】ゲートの反応とダッシュ力（1角まで150m）'],
    '船橋1600': ['!先行力【説】先行力の無い馬には厳しい'],
    '船橋2200': ['スタミナ【形】2200m'],
    '浦和1400': ['持続力（ロングスパート）【説】差し・追込は向正面からスパートして外を回っても持つタイプ'],
    '浦和1500': ['先行力【形】1角まで100m'],
    '浦和1600': ['先行力【説】ゲートの反応速度・ダッシュ力'],
    '浦和2000': ['スタミナ【形】2000m・小回りを2周近く'],
    '門別1000': ['!先行力【説】外回りの短距離'],
    '門別1500': ['!先行力【形】内回り（ゴールまで218m）'],
    '門別1600': ['!先行力【形】内回り（ゴールまで218m）', '持続力（ロングスパート）【説】後方からはコーナーで外をまくれる脚'],
    '門別1800': ['スタミナ【形】1800m'],
    '門別2000': ['スタミナ【形】2000m'],
    '盛岡1000': ['!先行力【説】ゲートとダッシュのスピード'],
    '盛岡1200': ['!先行力【説】圧倒的に逃げ馬が有利'],
    '盛岡1600': ['瞬発力【説】切れる末脚を持つ馬に有利'],
    '盛岡1800': ['スタミナ【説】高低差で差し馬が消耗しやすい'],
    '盛岡2000': ['スタミナ【説】先行馬は相当なタフさが要る'],
    '盛岡芝1000': ['!先行力【説】ゲートの上手さとダッシュのスピード'],
    '盛岡芝1700': ['スタミナ【説】激しい先行争いで消耗が大きい'],
    '盛岡芝2400': ['スタミナ【形】2400m'],
    '水沢850': ['!先行力【説】「逃げ警戒」'],
    '水沢1800': ['スタミナ【形】1800m'],
    '水沢1900': ['スタミナ【形】1900m'],
    '水沢2000': ['スタミナ【形】2000m'],
    '金沢1500': ['器用さ【説】内枠で先行したい馬は外枠より距離的に有利'],
    '金沢1700': ['スタミナ【説】1700mをバテずに走るスタミナ'],
    '金沢2000': ['スタミナ【形】2000m'],
    '金沢2100': ['スタミナ【形】2100m'],
    '笠松800': ['!先行力【説】とにかくスピード'],
    '笠松1580': ['先行力【説】外枠の先行馬はトップスタートが要る'],
    '笠松1600': ['先行力【説】外枠の先行馬はスタートダッシュが要る'],
    '笠松1800': ['スタミナ【形】1800m'],
    '笠松1900': ['スタミナ【形】1900m'],
    '名古屋920': ['スタミナ【説】若干のスタミナ（1角まで350mで先行争いが長引く）'],
    '名古屋1700': ['器用さ【説】内枠から先行できる馬が有利'],
    '名古屋2000': ['スタミナ【形】2000m'],
    '園田1700': ['パワー（砂）【説】ゲート・パワー・ダッシュ', 'スタミナ【説】スタミナが乏しいスプリンターは苦戦'],
    '園田1870': ['スタミナ【形】1870m'],
    '園田2400': ['スタミナ【形】2400m'],
    '姫路1800': ['スタミナ【形】1800m'],
    '姫路2000': ['スタミナ【形】2000m'],
    '高知1900': ['スタミナ【形】1900m'],
    '佐賀1750': ['スタミナ【説】スタミナ'],
    '佐賀1800': ['スタミナ【形】1800m'],
    '佐賀1860': ['スタミナ【形】1860m'],
    '佐賀2000': ['!スタミナ【説】長距離でスタミナが絶対に必要'],
}

NOTES = {
    '大井2400': '集計は東京記念の10回分の度数だけ',
    '大井1500': 'ページに脚質・枠の成績が無い',
    '浦和1600': 'ページに成績が無い。umameshi は「1500mに変更」とするが公式の距離設定には残っている',
    '水沢1800': 'ページに成績が無い', '水沢1900': 'ページに成績が無い', '水沢2000': 'ページに成績が無い',
    '金沢1300': '2018年以降使われていない',
    '笠松1400': '元ページの脚質の表が場全体の表と同じ数字なので、脚質と前後比は使わない',
    '笠松1800': '脚質別の率が無い',
    '園田2400': '集計は六甲盃の10年（2400m8回・1870m2回）の度数だけ',
    '門別1000': '1角までの距離は概要ページと距離別ページで食い違う（要確認）',
    '門別1800': '1角までの距離は概要ページと距離別ページで食い違う（要確認）',
    '門別2000': '1角までの距離は概要ページと距離別ページで食い違う（要確認）',
    '盛岡芝1600': '逃げの連対率25%（勝率23%）は元ページのまま',
}


# 元ページの脚質の表がこのコースの数字ではない（場全体の表と同じ）。脚質・前後比・中央値に使わない。
WHOLE_TRACK_SHITSU = {'笠松1400'}


def band(dist):
    return next(label for top, label in BANDS if dist <= top)


def key(r):
    return f"{r['場']}{'芝' if r['芝ダ'] == '芝' else ''}{r['距離']}"


def load():
    rows, tracks = [], {}
    for f in sorted(glob.glob(os.path.join(HERE, 'raw_nar', '*.json'))):
        d = json.load(open(f, encoding='utf-8'))
        for r in d['courses']:
            if not r.get('距離'):
                continue
            k = r.get('脚質') or {}
            if any(not v or None in v[:3] for v in k.values()) or key(r) in WHOLE_TRACK_SHITSU:
                r['脚質'] = None
            rows.append(r)
        tracks.update(d['tracks'])
    return rows, tracks


def shitsu_for(r):
    k = key(r)
    extra = SHITSU.get(k, [])
    head = [x[1:] for x in extra if x.startswith('!')]
    tail = [x for x in extra if not x.startswith('!')]
    if r['芝ダ'] == '芝':
        base = ['パワー（坂）【形】芝コースの高低差4.6m'] if r['場'] == '盛岡' else []
    elif r.get('内外') == '内' and r['場'] in ('大井', '門別'):
        base = []   # 内回りは外回りの長い直線を使わない（先行力はコースごとの足しで入れる）
    else:
        base = list(TRACK.get(r['場'], []))
    out, seen = [], set()
    for s in head + base + tail:
        name = s.split('【')[0]
        if name not in seen:
            seen.add(name)
            out.append(s)
    return out


def build():
    rows, _tracks = load()
    dirt = [r for r in rows if r['芝ダ'] != '芝']
    groups = {lab: [r for r in dirt if band(r['距離']) == lab] for _top, lab in BANDS}
    fb_med = {lab: statistics.median([v for v in (bt.front_back(r) for r in g) if v]) for lab, g in groups.items()}
    kmed = {lab: {x: [statistics.median([r['脚質'][x][i] for r in g if (r.get('脚質') or {}).get(x) and r['脚質'][x][i] is not None])
                      for i in range(3)] for x in ('逃げ', '先行', '差し', '追込')} for lab, g in groups.items()}
    rows.sort(key=lambda r: (TRACK_ORDER.index(r['場']), r['芝ダ'] == '芝', r['距離']))
    out = ['勝ちパターンと前後比の基準（ダートの距離帯別の中央値。勝率／連対率%）：', '']
    for _top, lab in BANDS:
        m = kmed[lab]
        out.append(f"- {lab}：" + '・'.join(f"{x}{m[x][0]:g}/{m[x][1]:g}" for x in ('逃げ', '先行', '差し', '追込'))
                   + f"、前後比 {fb_med[lab]:.2f}（{len(groups[lab])}コース）")
    out += ['', f'逃げの勝率が+{bt.NIGE_WIN}以上で「逃げ切り」、先行の勝率が+{bt.SENKO_WIN}以上で「先行押し切り」、'
            f'差しと追込の連対率の和が+{bt.SASHI_REN}以上で「差し・追込」。前後比は中央値の{bt.FRONT}倍以上で「前寄り」、'
            f'{bt.BACK}倍以下で「差し寄り」。{bt.MIN_N}頭未満は【数】を付けない。芝（盛岡）は4コースしかないので基準を取らず、数字だけ載せる。', '',
            '| コース | 1角まで | 勝ちパターン（集計） | 前後比（集計） | 枠（集計・人気補正なし） | 重視する資質（根拠。④⑤は補助） | 注記 |',
            '|---|---|---|---|---|---|---|']
    for r in rows:
        k = key(r)
        wk = bt.waku(r)
        n = wk[3] if wk else 0
        shitsu = shitsu_for(r)
        fb = bt.front_back(r)
        if r['芝ダ'] == '芝':
            k2 = r.get('脚質') or {}
            pat_s = ('勝率 ' + '・'.join(f"{x[0]}{k2[x][0]:g}" for x in ('逃げ', '先行', '差し', '追込'))) if all(k2.get(x) for x in ('逃げ', '先行', '差し', '追込')) else '—'
            kinds = []
            fb_s = f'{fb:.2f}' if fb else '—'
        else:
            lab = band(r['距離'])
            pat_s, kinds = bt.pattern({**r, '芝ダ': lab}, kmed, n)
            if fb is None:
                fb_s = '—'
            else:
                rel = fb / fb_med[lab]
                tag = '前寄り' if rel >= bt.FRONT else '差し寄り' if rel <= bt.BACK else '標準'
                fb_s = f'{fb:.2f}（{tag}）'
                if tag != '標準' and n < bt.MIN_N:
                    fb_s = f'{fb:.2f}（{tag}・{n}頭で参考）'
                elif tag != '標準':
                    fb_s += '【数】'
                    label = f'{rel:.2f}倍（{n}頭）'
                    want = ('先行力',) if tag == '前寄り' else ('瞬発力', '持続力')
                    hit = [i for i, s in enumerate(shitsu) if s.startswith(want)]
                    if hit:
                        shitsu[hit[0]] = shitsu[hit[0]].replace('【', '【数・', 1) + f'／前後比 {label}'
                    elif tag == '前寄り':
                        shitsu.insert(0, f'先行力【数】前後比 {label}')
                    else:
                        shitsu.append(f'持続力（ロングスパート）【数】差し寄り・前後比 {label}')
        names = {x.split('【')[0].split('（')[0] for x in shitsu}
        hojo = shitsu[3:]
        if any(x in kinds for x in ('逃げ切り', '先行押し切り')) and '先行力' not in names:
            hojo.append(f"先行力【数】勝ちパターン {'／'.join(kinds)}")
        if '差し・追込' in kinds and not names & {'瞬発力', '持続力'}:
            hojo.append(f"瞬発力【数】勝ちパターン {'／'.join(kinds)}")
        shitsu = shitsu[:3] + [f'{"④⑤"[i]}補 {h}' for i, h in enumerate(hojo[:2])]
        if wk and abs(wk[2]) >= bt.WAKU_Z and n >= bt.MIN_N:
            wk_s = f"{'内' if wk[2] > 0 else '外'}（内 {wk[0]:.1%}・外 {wk[1]:.1%}、z{wk[2]:+.1f}、{n}頭）"
        else:
            wk_s = '目立つ差なし' if wk else '—'
        name = f"{r['場']}{'芝' if r['芝ダ'] == '芝' else 'ダ'}{r['距離']}"
        if r.get('内外') in ('内', '外'):
            name += f"（{r['内外']}）"
        first = (f"{r['1角まで_m']}m" if isinstance(r['1角まで_m'], (int, float)) else str(r['1角まで_m']).replace('以上', 'm以上')) if r.get('1角まで_m') else '—'
        out.append(f"| {name} | {first} | {pat_s} | {fb_s} | {wk_s} | {'<br>'.join(shitsu) or '—'} | {NOTES.get(k, '')} |")
    missing = sorted(set(SHITSU) - {key(r) for r in rows})
    if missing:
        raise SystemExit(f'SHITSU にあって raw に無いコース: {missing}')
    return '\n'.join(out)


def main():
    text = open(DOC, encoding='utf-8').read()
    new = re.sub(r'(<!-- table:start -->\n).*?(<!-- table:end -->)',
                 lambda m: m.group(1) + build() + '\n' + m.group(2), text, flags=re.S)
    open(DOC, 'w', encoding='utf-8').write(new)


if __name__ == '__main__':
    main()
