#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""買い目JSONを手で作るためのツール（Claudeが動かないときの代替）。

朝タスクが JSON を出せなかった日でも、これを実行すれば
data/bets/YYYY-MM-DD.json を作れる。あとは git push すれば
土日14:30の直前検算はいつもどおり動く。

買い目確認.bat と同じ発想の保険である。アプリが固まっても、
手元で買い目を確定させる経路を1本残しておく。

  python make_bets.py --paste          まとめて貼り付ける（おすすめ・手数が最少）
  python make_bets.py --file 買い目.txt  テキストファイルから読む
  python make_bets.py                  1問ずつ対話で入力する
  python make_bets.py --show           いまある買い目を表示する

■ 貼り付け・ファイルの書き方
  1レースにつき、レースとレースの間は空行で区切る。

    202601020811 クイーンステークス 15:25 B
    ◎7 ○11 ▲2 △3 △14
    勝率 7:0.28 11:0.15
    馬連 7-11 100
    ワイド 7-14 100

    202604020207 アイビスサマーダッシュ 15:45 A
    ◎16 ○6
    勝率 16:0.35
    単勝 16 200

  1行目は race_id・レース名・発走時刻・勝負度。レース名以外は書き方で
  見分けるので**並び順は自由**。金額を省くと100円。

  「勝率」の行は馬番ごとの主観勝率（`win_probabilities`）。直前検算が
  実オッズと合わせて Harville モデルに通し、券種ごとの的中率を算出して
  買い目を組み直す（この行の「馬連」「ワイド」は書かなくても直前検算が
  勝手に組んでくれるので、参考値・手元の仮置きとして残しておいてよい）。
  **書かないとそのレースは実質的にすべて見送りになる**
  （docs/朝タスク手順.md「主観勝率の書き方」）。書かなかった馬は市場勝率
  から自動で按分されるので、印を打った上位数頭だけ書けばよい。

外部ライブラリは使わない（Python 3.x だけで動く）。
入力の形式間違いは bets.py が全部はじくので、通れば検算にかけられる。
"""

import argparse
import re
import subprocess
import sys
from datetime import date

import bets
import blind_marks
import nar
import reason_check
import facts_check
import mark_order
import skip_check
import pace_check
import unmarked_check
from bets import Bet, BetSheet, BetsError, RaceBets

VENUES = {
    '01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京',
    '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉',
}


def ask(prompt, default=None, required=True):
    """1行入力。空Enterなら default を使う。"""
    label = f'{prompt}'
    if default is not None:
        label += f'（空Enterで {default}）'
    while True:
        value = input(f'  {label}: ').strip()
        if value:
            return value
        if default is not None:
            return default
        if not required:
            return ''
        print('  !! 入力してください')


def ask_marks():
    """印を1行で受け取る。例: ◎7 ○11 ▲2 △3 △14"""
    print('  印を1行で入力（例: ◎7 ○11 ▲2 △3 △14）')
    while True:
        line = input('  印: ').strip()
        marks = []
        for token in re.findall(r'([◎○▲△])\s*(\d+)', line):
            marks.append({'mark': token[0], 'umaban': int(token[1])})
        if marks:
            return marks
        print('  !! 読み取れません。◎○▲△ と馬番の組で入力してください')


def ask_bets():
    """買い目を1行ずつ受け取る。例: 馬連 7-11 100"""
    print('  買い目を1行ずつ入力（例: 馬連 7-11 100 ／ 空Enterで確定）')
    print('  券種: ' + ' '.join(bets.BET_TYPES))
    entries = []
    while True:
        line = input('  買い目: ').strip()
        if not line:
            return entries
        match = re.match(r'^(\S+)\s+([\d\s\-,]+?)(?:\s+(\d+))?$', line)
        if not match:
            print('  !! 読み取れません。「馬連 7-11 100」のように入力してください')
            continue
        bet_type = match.group(1).replace('３', '3')
        numbers = re.findall(r'\d+', match.group(2))
        stake = int(match.group(3)) if match.group(3) else 100
        try:
            entries.append(Bet(bet_type, numbers, stake))
        except BetsError as exc:
            print(f'  !! {exc}')
            continue
        print(f'    -> {entries[-1]} {stake}円')


def ask_rate():
    """主観的中率。2026-08-26に廃止（非推奨）。旧ファイルの読み込みのためだけに残す。"""
    print('  （非推奨）主観的中率。win_probabilities に置き換わった。読みたくなければ空Enter')
    while True:
        raw = input('  主観的中率: ').strip().rstrip('%％')
        if not raw:
            return None
        try:
            value = float(raw)
        except ValueError:
            print('  !! 数字で入力してください（空Enterでスキップ）')
            continue
        if value > 1:
            value /= 100
        if 0 < value <= 1:
            return round(value, 4)
        print('  !! 0より大きく1以下（または100%以下）で入力してください')


def ask_win_probabilities():
    """馬番ごとの主観勝率を1頭ずつ受け取る。

    直前検算（bet_builder.py）はこれを Harville モデルに通し、券種ごとに
    的中率を算出して買い目を組む。書かなければ市場勝率だけで評価され、
    期待値が控除率を超えないため実質的にすべて見送りになる
    （2026-08-26、make_bets.py がこの項目を集めていなかったため、手入力
    経路だけ「保険にならない」状態になっていた不具合の修正）。
    """
    print('  主観勝率を1頭ずつ入力（例: 8 0.30 ／ 空Enterで終了）')
    print('  市場と同じでよい馬・分からない馬は書かなくてよい（残りは市場比で按分される）')
    print('  書き方の目安: docs/朝タスク手順.md「主観勝率の書き方」')
    out = {}
    while True:
        line = input('  勝率: ').strip()
        if not line:
            return out
        match = re.match(r'^(\d+)\s+(0?\.\d+|1(?:\.0+)?|\d{1,3})\s*[%％]?$', line)
        if not match:
            print('  !! 読み取れません。「馬番 0.30」のように入力してください')
            continue
        umaban = int(match.group(1))
        value = float(match.group(2))
        if value > 1:
            value /= 100
        if not 0.0 < value < 1.0:
            print('  !! 0より大きく1未満で入力してください')
            continue
        out[umaban] = value
        print(f'    -> {umaban}番: {value:.1%}')


def ask_race():
    """1レース分を対話で組み立てる。空Enterで終了を表す None を返す。"""
    race_id = input('\n  race_id を12桁で入力（空Enterで入力終了）: ').strip()
    if not race_id:
        return None
    if not re.fullmatch(r'\d{12}', race_id):
        print('  !! 12桁の数字で入力してください（例 202601020811）')
        return ask_race()

    venue = VENUES.get(race_id[4:6])
    race_no = int(race_id[-2:])
    print(f'  -> {venue or "?"}{race_no}R として扱います')

    name = ask('レース名')
    start_time = ask('発走時刻 HH:MM')
    if not re.fullmatch(r'\d{1,2}:\d{2}', start_time):
        print('  !! HH:MM で入力してください')
        return ask_race()

    confidence = ask('勝負度 A/B/C', default='B').upper()
    marks = ask_marks()

    if confidence == 'C':
        # 第13章：勝負度Cは印を記録するのみで購入しない
        print('  勝負度Cのため買い目は記録しません（第13章）')
        entries, rate, win_probabilities = [], None, {}
    else:
        entries = ask_bets()
        rate = ask_rate() if entries else None
        # win_probabilities は bets の有無に関わらず集める。直前検算が
        # 実オッズで買い目を組み直す際（2026-08-14ユーザー承認）に使うのは
        # これで、ここで手入力した bets 自体は毎回上書きされる。
        win_probabilities = ask_win_probabilities()

    try:
        return RaceBets(
            race_id=race_id, name=name, start_time=start_time,
            marks=marks, bets=entries, confidence=confidence,
            subjective_hit_rate=rate, win_probabilities=win_probabilities,
            venue=venue, race_no=race_no,
        )
    except BetsError as exc:
        print(f'  !! {exc}')
        return ask_race()


# ----------------------------------------------------------------------
# まとめて貼り付ける経路
# ----------------------------------------------------------------------

def parse_bet_line(line):
    """「馬連 7-11 100」を Bet にする。読めなければ None。"""
    match = re.match(r'^(\S+)\s+([\d\s\-,]+?)(?:\s+(\d+)\s*円?)?$', line)
    if not match:
        return None
    bet_type = match.group(1).replace('３', '3')
    if bet_type not in bets.BET_TYPES:
        return None
    numbers = re.findall(r'\d+', match.group(2))
    stake = int(match.group(3)) if match.group(3) else 100
    return Bet(bet_type, numbers, stake)


def parse_win_prob_line(line):
    """「勝率 8:0.30 7:0.12」を {馬番: 確率} にする。勝率の行でなければ None。

    直前検算（bet_builder.py）がこれを Harville モデルに通して券種ごとの
    的中率を出す。書かなければ市場勝率だけで評価され実質的に見送りになる
    （docs/朝タスク手順.md「主観勝率の書き方」）。
    """
    if not re.match(r'^(主観)?勝率\b', line):
        return None
    pairs = re.findall(r'(\d+)\s*[:：]\s*(\d+(?:\.\d+)?)\s*[%％]?', line)
    if not pairs:
        raise BetsError(f'勝率の行が読み取れません（「勝率 8:0.30 7:0.12」の形式）: {line}')
    out = {}
    for umaban, raw in pairs:
        value = float(raw)
        if value > 1:
            value /= 100
        out[int(umaban)] = value
    return out


def parse_header(line):
    """レースの1行目を読む。

    race_id・発走時刻・勝負度・主観的中率は書き方で見分けるので、
    並び順は自由。残った文字列をレース名とする。
    """
    rest = line

    # 主催者は書いてあればそれに従う。書いていなければ後で推測するが、
    # 推測は保険であって根拠ではない（地方を混ぜるなら書いたほうが確実）。
    org = None
    found_org = re.search(r'\borg\s*[:：]\s*(jra|nar)\b', rest, re.I)
    if found_org:
        org = found_org.group(1).lower()
        rest = rest.replace(found_org.group(0), ' ', 1)

    race_id = re.search(r'\b(\d{12})\b', rest)
    if not race_id:
        raise BetsError(f'12桁の race_id が見つかりません: {line}')
    rest = rest.replace(race_id.group(1), ' ', 1)

    start = re.search(r'\b(\d{1,2}:\d{2})\b', rest)
    if not start:
        raise BetsError(f'発走時刻（HH:MM）が見つかりません: {line}')
    rest = rest.replace(start.group(1), ' ', 1)

    rate = re.search(r'(\d+(?:\.\d+)?)\s*[%％]|\b(0\.\d+)\b', rest)
    hit_rate = None
    if rate:
        hit_rate = float(rate.group(1)) / 100 if rate.group(1) else float(rate.group(2))
        rest = rest.replace(rate.group(0), ' ', 1)

    confidence = 'B'
    grade = re.search(r'(?:^|\s)([ABC])(?:\s|$)', rest)
    if grade:
        confidence = grade.group(1)
        rest = rest[:grade.start(1)] + ' ' + rest[grade.end(1):]

    name = re.sub(r'\s+', ' ', rest).strip()
    hour, minute = (int(x) for x in start.group(1).split(':'))
    return {
        'race_id': race_id.group(1),
        'org': org,
        'name': name or '（レース名なし）',
        'start_time': f'{hour:02d}:{minute:02d}',
        'confidence': confidence,
        'subjective_hit_rate': round(hit_rate, 4) if hit_rate else None,
    }


def parse_block(block):
    """空行で区切られた1レース分のかたまりを RaceBets にする。"""
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    header = parse_header(lines[0])

    marks, entries, win_probabilities = [], [], {}
    for line in lines[1:]:
        found = re.findall(r'([◎○▲△])\s*(\d+)', line)
        if found:
            marks.extend({'mark': m, 'umaban': int(n)} for m, n in found)
            continue
        wp = parse_win_prob_line(line)
        if wp is not None:
            win_probabilities.update(wp)
            continue
        bet = parse_bet_line(line)
        if bet is None:
            raise BetsError(f'読み取れない行があります: {line}')
        entries.append(bet)

    # **場は org を決めてから引く。** 中央も地方も race_id は12桁の数字で、
    # 桁を見ても区別が付かない。地方の 202608124711（笠松11R）を中央として
    # 読むと [4:6] が '08' なので**京都と表示される**。黙って別の場になる。
    rid = header['race_id']
    org = header.pop('org', None) or _guess_org(rid)
    if org == 'nar':
        _, venue, race_no = nar.split_race_id(rid)
    else:
        venue, race_no = VENUES.get(rid[4:6]), int(rid[-2:])

    return RaceBets(
        marks=marks, bets=entries, venue=venue, race_no=race_no,
        org=org, win_probabilities=win_probabilities, **header,
    )


def _guess_org(race_id):
    """race_id から主催者を判定する。貼り付け経路の保険。

    9〜10桁目を見れば足りる。中央はそこが**開催何日目**で 01〜12 にしかならず、
    地方はそこが**場コード**で 30 以上しかない（`nar.VENUE_CODES`）。
    範囲が重ならないので取り違えようがない。

    - 中央 `202601020811` → 9〜10桁目 '08'（8日目）→ jra
    - 地方 `202608124711` → 9〜10桁目 '47'（笠松）  → nar

    それでも1行目に `org:nar` と書けるようにしてあるのは、
    **将来どちらかの採番が変わったときに、推測より書いたものを優先させるため**。
    """
    if len(race_id) == 12 and race_id[8:10] in nar.CODE_VENUES:
        return 'nar'
    return 'jra'


def parse_text(text):
    """全体を読む。空行区切りで1レース。"""
    races = []
    for index, block in enumerate(re.split(r'\n\s*\n', text.strip()), 1):
        if not block.strip():
            continue
        try:
            races.append(parse_block(block))
        except BetsError as exc:
            raise BetsError(f'{index}件目のレース: {exc}')
    if not races:
        raise BetsError('レースが1件も読み取れませんでした')
    return races


def read_pasted():
    """貼り付けを受け取る。ピリオドだけの行、または Ctrl+Z / Ctrl+D で終了。"""
    print('  買い目をまとめて貼り付けてください。')
    print('  貼り終わったら、ピリオド1文字だけの行を入れて Enter（または Ctrl+Z → Enter）')
    print('  ------------------------------------------------------------')
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == '.':
            break
        lines.append(line)
    return '\n'.join(lines)


def show(day):
    """買い目を表示し、契約を満たしていなければ問題の件数を返す。

    **戻り値は「問題のあるレース数」。** 朝タスクはこのコマンドを自己検証に
    使うので、黙って 0 を返すと欠落が素通りする。2026-08-26 に地方の朝タスクが
    win_probabilities を書かずに push し、直前検算で全レース見送りになったが、
    このコマンドは何も言わなかった。表示するだけの関数を検証に使っていたのが
    原因なので、ここで落とす。
    """
    sheet = bets.load_sheet(day)
    if sheet is None:
        print(f'{day} の買い目はまだありません（{bets.sheet_path(day)}）')
        return 0
    print(f'\n{day} / 作成元 {sheet.source} / 作成 {sheet.generated_at or "不明"}')
    problems = 0
    pace_problems = 0
    order_problems = 0
    fact_problems = 0
    skip_problems = 0
    trait_problems = 0
    try:
        import bet_rebuild
        reference = bet_rebuild.load_reference_odds(day)
    except Exception:   # 市場が読めなくても点検は書いた勝率どうしで続ける
        reference = {}
    for race in sheet.races:
        marks = ' '.join(f"{m['mark']}{m['umaban']}" for m in race.marks)
        print(f'\n  【{race.name}】{race.venue or ""}{race.race_no or ""}R '
              f'{race.start_time}発走 勝負度{race.confidence}')
        print(f'    印: {marks}')
        for bet in race.bets:
            print(f'    {bet.type} {bet.combination}  {bet.stake}円')

        if race.win_probabilities:
            shown = ' '.join(f'{n}:{p:.3f}'
                             for n, p in sorted(race.win_probabilities.items()))
            total = sum(race.win_probabilities.values())
            print(f'    主観勝率 {shown}（記入分の合計 {total:.3f}）')
        elif race.marks:
            problems += 1
            print('    ⚠ win_probabilities がありません。')
            print('      **このレースは直前検算で必ず見送り（勝負度C）になります。**')
            print('      市場勝率だけでは期待値が控除率を超えないためです。')
            print('      書き方: docs/朝タスク手順.md「主観勝率の書き方」')

        # 無印にした理由とカードの近走の突き合わせ（2026-11-11）。知らせるだけで
        # problems には数えない（push は止めない）。直すべきものだけ ⚠、
        # 負け以外の理由を書いた馬は ✓、基準どおりの負けは記号なし（2026-11-21）。
        for num, text, level in unmarked_check.check_race_levels(
                race, unmarked_check.load_card_race(day, race.race_id, race.org)):
            sign = {unmarked_check.WARN: '⚠', unmarked_check.OK: '✓'}.get(level, '・')
            print(f'    {sign} 無印{num}: {text}' if num else f'    {sign} {text}')

        # 好転材料（2026-12-08）。無印・partners の馬にカードから拾える好転材料を並べ、
        # reason が「好転材料：」で触れていなければ ⚠。知らせるだけで problems には数えない。
        card_race = unmarked_check.load_card_race(day, race.race_id, race.org)
        for num, text, level in unmarked_check.check_upturn_levels(race, card_race):
            sign = '⚠' if level == unmarked_check.WARN else '✓'
            print(f'    {sign} 好転材料{num}: {text}')
        # note の追い切りの段階がカードと違う（2026-12-08、飛騨S の写し間違い）。
        for num, text in unmarked_check.check_oikiri_note(race, card_race):
            print(f'    ⚠ 追い切り{num}: {text}')

        # 展開の分岐（2026-12-01）。こちらは problems に数える（push の前に直す）。
        pace = pace_check.check_race(race, day)
        for level, text in pace:
            print(f"    {'✓' if level == pace_check.OK else '⚠'} 展開の分岐: {text}")
        if pace_check.has_problem(pace):
            problems += 1
            pace_problems += 1

        # 印の順と勝率の順（2026-12-15 ユーザー決定）。problems に数える（push の前に直す）。
        ref = reference.get(str(race.race_id)) if (race.org or 'jra') == 'jra' else None
        order = mark_order.check_race(race, day, mark_order.market_from_odds(
            ref['win_odds']) if ref else None)
        for level, text in order:
            print(f"    {'✓' if level == mark_order.OK else '⚠'} 印と勝率: {text}")
        if mark_order.has_problem(order):
            problems += 1
            order_problems += 1

        # 中央の主観の見送り（2026-12-29 ユーザー決定でやめた）。problems に数える（push の前に直す）。
        skip = skip_check.check_race(race, day)
        if skip:
            print(f'    ⚠ 見送り: {skip}')
            problems += 1
            skip_problems += 1

        # 事実の表の大事な行を◎の理由で扱ったか（2026-12-22）。problems に数える（push の前に直す）。
        facts = facts_check.check_race(race, card_race, day)
        for num, kind, text, level in facts:
            print(f"    {'✓' if level == facts_check.OK else '⚠'} ◎の事実{num}（{kind}）: {text}")
        if facts_check.has_problem(facts):
            problems += 1
            fact_problems += 1

        # 勝率を動かした理由の区分の欠け（2026-11-11）。同じく知らせるだけ。
        for num, text in reason_check.check_race(race):
            print(f'    ⚠ 勝率理由{num}: {text}' if num else f'    ⚠ 勝率理由: {text}')

        # コース適性の reason の先頭の資質名（2026-12-16）。資質別の内訳を後から出すため、problems に数える。
        bad_traits = reason_check.bad_course_traits(race)
        for num in bad_traits:
            print(f'    ⚠ 勝率理由{num}: コース適性の reason は「資質名：証拠」で、資質名は '
                  f'{"／".join(reason_check.COURSE_TRAITS)} のどれかにしてください')
        if bad_traits:
            problems += 1
            trait_problems += 1

        if race.subjective_hit_rate:
            print(f'    （非推奨）subjective_hit_rate {race.subjective_hit_rate:.0%}'
                  ' … 2026-08-26に廃止。直前検算は読みません')

    # オッズを伏せた印の影の記録（2026-12-28）。知らせるだけで problems には数えない（本番を止めない）。
    central = [r.race_id for r in sheet.races if (r.org or 'jra') == 'jra']
    if central:
        for text in blind_marks.status_lines(day, central):
            print(f'  {text}')

    missing_wp = problems - pace_problems - order_problems - fact_problems - trait_problems - skip_problems
    if missing_wp > 0:
        print(f'\n  ⚠ win_probabilities の無いレースがあります（上の ⚠）。')
        print('  このまま push すると、その分の買い目は出ません。')
    if pace_problems:
        print(f'\n  ⚠ {pace_problems}件のレースで展開の分岐（pace_scenarios）が足りません。')
        print('  本線・速い・遅いの3つと、それぞれで浮く馬を印か partners に入れてから push してください。')
    if order_problems:
        print(f'\n  ⚠ {order_problems}件のレースで印の順と勝率の順が逆です。')
        print('  ◎は勝率がいちばん高い馬、印は◎≥○≥▲≥△の順にしてから push してください（docs/決定ログ.md 2026-12-15）。')
    if skip_problems:
        print(f'\n  ⚠ {skip_problems}件の中央のレースに主観の見送りがあります。')
        print('  消してから push してください。◎を決められない事情だけ「客観：」で書けます（docs/朝タスク手順.md）。')
    if fact_problems:
        print(f'\n  ⚠ {fact_problems}件のレースで、◎の乗り替わり・馬場の経験なし・斤量・ブリンカーに触れていません。')
        print('  win_reasons か fact_checks に書いてから push してください（docs/朝タスク手順.md「◎の事実を確かめる」）。')
    if trait_problems:
        print(f'\n  ⚠ {trait_problems}件のレースでコース適性の資質名がありません。')
        print('  reason を「持続力（粘り）：…」のように資質名から書いてから push してください（docs/コース特性.md）。')
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description='買い目JSONを手で作る')
    parser.add_argument('--date', help='対象日 (YYYY-MM-DD)。既定は今日。')
    parser.add_argument('--paste', action='store_true', help='まとめて貼り付ける')
    parser.add_argument('--file', help='テキストファイルから読む')
    parser.add_argument('--show', action='store_true', help='いまある買い目を表示する')
    args = parser.parse_args(argv)

    day = date.fromisoformat(args.date) if args.date else bets.now_jst().date()

    if args.show:
        # 問題があれば非ゼロで終わる。朝タスクの自己検証がここで止まる。
        return 1 if show(day) else 0

    print()
    print('  ============================================')
    print('  買い目JSONの作成')
    print('  ============================================')
    print(f'  対象日: {day}')

    if args.file or args.paste:
        if args.file:
            with open(args.file, encoding='utf-8') as f:
                text = f.read()
        else:
            text = read_pasted()
        try:
            races = parse_text(text)
        except BetsError as exc:
            print(f'\n  !! {exc}')
            print('  書き方は make_bets.py の冒頭を見てください。')
            return 1
        print(f'\n  {len(races)}レースを読み取りました。')
    else:
        print('  発走時刻の早い順に、レースごとに入力してください。')
        print('  （--paste を使うとまとめて貼り付けられます）')
        races = []
        while True:
            race = ask_race()
            if race is None:
                break
            races.append(race)
            print(f'  -> {race.name} を追加しました（計{len(races)}レース）')

    if not races:
        print('\n  1レースも入力されませんでした。終了します。')
        return 1

    sheet = BetSheet(
        date=day, races=races,
        generated_at=bets.now_jst().isoformat(),
        source='manual',      # 朝タスクが作った分と区別できるようにする
    )
    path = bets.save_sheet(sheet)

    print()
    print('  ============================================')
    print(f'  保存しました: {path}')
    print('  ============================================')
    show(day)

    print('\n  この内容でよければ、続けて次を実行してください:')
    print(f'    git add {path}')
    print(f'    git commit -m "買い目を追加: {day}"')
    print('    git push')
    print('    git log --oneline -1 origin/main    ← 反映の確認')

    if input('\n  いまコミットして push しますか？ (y/N): ').strip().lower() == 'y':
        return commit_and_push(path, day)
    return 0


def commit_and_push(path, day):
    """git を順に実行する。失敗したらそこで止めて理由を出す。"""
    steps = [
        ['git', 'add', path],
        ['git', 'commit', '-m', f'買い目を追加: {day}'],
        ['git', 'push'],
    ]
    for command in steps:
        print(f'  $ {" ".join(command)}')
        result = subprocess.run(command, capture_output=True, text=True)
        if result.stdout.strip():
            print('   ', result.stdout.strip().replace('\n', '\n    '))
        if result.returncode != 0:
            print('   ', (result.stderr or '').strip().replace('\n', '\n    '))
            print('  !! 失敗しました。上の内容を確認してください。')
            return 1

    check = subprocess.run(['git', 'log', '--oneline', '-1', 'origin/main'],
                           capture_output=True, text=True)
    print(f'  反映を確認: {check.stdout.strip()}')
    print('  完了しました。14:30の直前検算がこの買い目を読みます。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
