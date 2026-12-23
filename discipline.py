#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""予想メソッド 第13章「買い目の規律」の機械適用。

検証ノートによれば、運用4週間で ◎の複勝率は62.5%（直近2週は7鞍中4鞍が1着）に
達している一方、全体の回収率は48.4%にとどまり、「◎が3着以内なのに買い目が
全不的中」が5件発生している。検証ノート自身の結論は

    外れの原因は馬選びではなく買い目設計に偏在している

であり、その買い目設計は算術と規則で書ける。本モジュールがその部分を担う。
印を打つ判断には一切関与しない。

各チェックが対応する実際の損失:
  matched_marks   … 2026-08-02 クイーンS（○を外し▲を残して回収0円。馬連7-11=1,120円）
  win_odds_range  … 2026-08-02 アイビスSD（確定3.8倍でレンジ外・期待値1.10）
  marked_only     … 2026-07-25 関ケ原S、2026-07-26 関屋記念、2026-07-19 函館2歳S
  lone_partner    … 2026-07-26 東海S（相手を○1頭に固定し2着抜けで全滅）
  already_started … 2026-08-01（◎2鞍とも1着だが配信が発走後で購入不可）
  axis_dependency … 2026-08-31 検証ノート「◎一極集中で全滅」6件（大府特別・朱鷺S・
                    名古屋城S・古町S・キーンランドカップ・白川郷S）。◎○▲△△に
                    印を打ちながら買い目が全て◎絡みで、◎が着外だと○▲△が
                    3着以内でも何も拾えなかった。可視化のみ（2026-09-02 ユーザー
                    承認）。基準値・買い目選定ロジックは変えない。
  note_going_tag  … 2026-09-22〜28週 勝浦特別・中山12R ほか6鞍。印・減点の根拠が
  note_front_list   良／重の一方の馬場に依存していたのに明記が無く、馬場が変わって
                    崩れた。逃げ候補の数え違い・展開図からの脱落も5鞍。予想メソッド
                    第1章ステップ1・4（2026-09-30 追加）の書き忘れを知らせる。
                    WARNのみで買い目は止めない（2026-09-30 ユーザー承認）。
"""

import re

from bets import JUNIOR_MARKS, SENIOR_MARKS

# 第13章の基準値。ここは検証で緩和が承認されるまで変更しない。
MIN_COMPOSITE_ODDS = 3.0
MIN_EXPECTED_VALUE = 1.2

# 第8章の単勝推奨レンジ（中心ゾーン）
WIN_ODDS_MIN = 4.0
WIN_ODDS_MAX = 9.9

# 馬体重の大幅増減（第1章 -2点「馬体重が±15kg以上変動」、2026-10-08 ユーザー依頼で買い目に反映）。
WEIGHT_SWING_KG = 15
# 成長期（2〜3歳）のプラス体重はポジティブに捉える（第2章 馬体重の増減）。
WEIGHT_GROWTH_MAX_AGE = 3

# 重大度
BLOCK = 'BLOCK'   # 発注しない（メソッドが「発注しない」「組み直す」と定めるもの）
WARN = 'WARN'     # 要検討（メソッドが「原則避ける」「検討する」と定めるもの）
INFO = 'INFO'


class Finding:
    def __init__(self, severity, code, message, remedy=''):
        self.severity = severity
        self.code = code
        self.message = message
        self.remedy = remedy

    def __repr__(self):
        return f'[{self.severity}] {self.message}'

    def to_dict(self):
        return {
            'severity': self.severity,
            'code': self.code,
            'message': self.message,
            'remedy': self.remedy,
        }


def composite_odds(odds_list):
    """合成オッズ = 1 ÷ Σ(1/各買い目のオッズ)。

    第13章の定義どおり。各点が同額であることを前提にした概算である。
    オッズが取れなかった点（None）は計算から除く。
    """
    usable = [o for o in odds_list if o and o > 0]
    if not usable:
        return None
    return 1.0 / sum(1.0 / o for o in usable)


# ----------------------------------------------------------------------
# 個別のチェック
# ----------------------------------------------------------------------

def check_already_started(race, now, day):
    """発走時刻を過ぎたレースの買い目は出さない（CLAUDE.md ステップ0）。

    2026-08-14〜、発走済みのときは race.confidence の有無で2通りに分ける。
    **None（直前検算が一度も評価していない）なら真の見逃し**（2026-08-01の
    事故と同じ形）としてBLOCKする。**A/B/C（評価済み。Cで見送った場合を
    含む）なら、直近の検算結果がそのまま最終形**であり、この実行が単に
    間に合わなかっただけの無害な再確認なので、BLOCKにしない。
    「発注を止めました」という言い回しは、本当に何も届かなかった前者にだけ使う。
    """
    start = race.start_datetime(day)
    if start is None:
        return Finding(
            WARN, 'no_start_time',
            f'{race.name}: 発走時刻が買い目ファイルに入っていません',
            '発走済みかどうか判定できません。start_time を入れてください。',
        )
    if now >= start:
        if race.confidence is None:
            return Finding(
                BLOCK, 'already_started_unevaluated',
                f'{race.name}: 発走までに一度も評価できませんでした'
                f'（発走 {race.start_time} / 現在 {now:%H:%M}）',
                '買い目が一度も確定しないまま発走しました。'
                '直前検算の実行間隔・遅延を確認してください。',
            )
        return Finding(
            INFO, 'already_started',
            f'{race.name}: 既に発走しています（発走 {race.start_time} / 現在 {now:%H:%M}）。'
            f'買い目は直近の検算結果のとおりです（勝負度{race.confidence}）。',
        )
    return None


def check_composite_odds(race, value):
    """合成オッズ3.0倍未満なら買い目を削る（第13章）。"""
    if value is None:
        return Finding(
            WARN, 'no_odds',
            f'{race.name}: 実オッズが取得できず合成オッズを計算できません',
            '「暫定」として扱い、点数を1段階絞ってください（第13章 実オッズ優先の原則）。',
        )
    if value < MIN_COMPOSITE_ODDS:
        return Finding(
            BLOCK, 'composite_below_minimum',
            f'{race.name}: 合成オッズ {value:.2f}倍 < {MIN_COMPOSITE_ODDS}倍',
            '点数を減らす・券種を絞る・重複した保険を外す。当たっても負ける構造です。',
        )
    return Finding(
        INFO, 'composite_ok',
        f'{race.name}: 合成オッズ {value:.2f}倍（基準 {MIN_COMPOSITE_ODDS}倍をクリア）',
    )


def check_partial_odds(race, bet_odds):
    """一部の点だけ実オッズが取れなかったら、全く取れない場合と分けて警告する。

    composite_odds は取れなかった点を除いて計算するので、Σ(1/o) が小さくなり、
    合成オッズと期待値は実際より良く出る（2026-11-08 の添削 H1）。全く取れない
    場合（no_odds）と同じ文面だと、メールで「計算できた＝問題なし」と読めてしまう。
    判定の重さは no_odds と同じ WARN のまま（第13章 実オッズ優先の原則。
    BLOCK に上げるのはメソッドの改訂になるので、2026-11-09 ユーザー判断で見送り）。
    """
    missing = [i for i, o in enumerate(bet_odds) if not (o and o > 0)]
    if not missing or len(missing) == len(bet_odds):
        return None
    labels = '、'.join(
        f'{race.bets[i].type} {"-".join(str(h) for h in race.bets[i].horses)}'
        for i in missing if i < len(race.bets))
    return Finding(
        WARN, 'partial_odds',
        f'{race.name}: {len(bet_odds)}点中{len(missing)}点の実オッズが取れていません'
        f'（{labels}）。合成オッズ・期待値は取れた点だけの概算で、実際より良く出ます',
        '取れなかった点のオッズを確かめるまで「暫定」として扱い、'
        '点数を1段階絞ってください（第13章 実オッズ優先の原則）。',
    )


def check_expected_value(race, value):
    """合成オッズ × 主観的中率 > 1.2 を満たさなければ組み直す（第13章）。"""
    rate = race.subjective_hit_rate
    if value is None or rate is None:
        return Finding(
            WARN, 'no_expected_value',
            f'{race.name}: 期待値を計算できません'
            f'（合成オッズ{"あり" if value else "なし"} / 主観的中率{"あり" if rate else "なし"}）',
            '主観的中率を買い目ファイルに入れてください。',
        )
    expected = value * rate
    if expected < MIN_EXPECTED_VALUE:
        return Finding(
            BLOCK, 'expected_value_below_minimum',
            f'{race.name}: 期待値 {expected:.2f} < {MIN_EXPECTED_VALUE}'
            f'（合成 {value:.2f}倍 × 主観的中率 {rate:.0%}）',
            '買い目セットを組み直してください。'
            'なお期待値が印と食い違うときは、まず主観的中率の見積りを疑うこと（第13章）。',
        )
    return Finding(
        INFO, 'expected_value_ok',
        f'{race.name}: 期待値 {expected:.2f}（合成 {value:.2f}倍 × 主観的中率 {rate:.0%}）',
    )


def check_matched_marks(race):
    """第13章F案：上位印（◎○）が相手から外れ、下位印（▲△）が残る買い目は発注しない。

    2026-08-02 クイーンSの再発防止。印3頭が1〜3着を独占しながら、
    ○11を「期待値1.01で基準未達」として棄却し▲2（8着）を残したため回収0円になった。
    """
    in_bets = race.horses_in_bets

    missing_senior = [
        (mark, umaban)
        for mark in SENIOR_MARKS
        for umaban in race.horses_for(mark)
        if umaban not in in_bets
    ]
    present_junior = [
        (mark, umaban)
        for mark in JUNIOR_MARKS
        for umaban in race.horses_for(mark)
        if umaban in in_bets
    ]

    if missing_senior and present_junior:
        missing = '・'.join(f'{m}{n}番' for m, n in missing_senior)
        present = '・'.join(f'{m}{n}番' for m, n in present_junior)
        return Finding(
            BLOCK, 'mark_contradiction',
            f'{race.name}: 上位印 {missing} が買い目に無いのに、下位印 {present} が入っています',
            '数値基準は買い目を削る道具であって、印の序列を上書きする根拠ではありません。'
            '(1)相手を◎○に絞り点数を減らす (2)◎が堅く2着が絞れないならワイドにする '
            '(3)どれも無理なら見送る（勝負度Cへ降格）。',
        )
    return None


def check_marked_only_trifecta(race):
    """印馬だけで組む3連複は無印馬1頭で全滅する（第13章 相手の広げ方）。"""
    findings = []
    for bet in race.bets:
        if bet.type != '3連複':
            continue
        if all(h in race.marked_horses for h in bet.horses):
            findings.append(Finding(
                WARN, 'marked_only_trifecta',
                f'{race.name}: 3連複 {bet.combination} が印馬だけで組まれています',
                '印馬が3着以内を独占する前提に依存します。'
                '◎（＋1頭）を軸に、相手へ印を打たなかった中穴を最低1頭含めてください。',
            ))
    return findings


def check_lone_partner(race):
    """相手1頭固定の馬連・馬単は2着抜けで全滅する（第13章）。

    2026-07-26 東海Sの再発防止。
    """
    honmei = set(race.horses_for('◎'))
    partners = set()
    has_pair_bet = False
    has_hedge = False

    for bet in race.bets:
        if bet.type in ('ワイド', '複勝') and (honmei & set(bet.horses)):
            # 第13章が指示する保険（◎絡みのワイド・複勝）が既にある
            has_hedge = True
            continue
        if bet.type not in ('馬連', '馬単'):
            continue
        has_pair_bet = True
        partners.update(h for h in bet.horses if h not in honmei)

    if has_pair_bet and not has_hedge and len(partners) == 1:
        only = partners.pop()
        return Finding(
            WARN, 'lone_partner',
            f'{race.name}: 馬連・馬単の相手が {only}番の1頭だけです',
            '2着抜けで全滅する構造です。◎絡みのワイドまたは複勝を保険に置けないか検討してください。',
        )
    return None


def check_axis_dependency(race):
    """買い目が全て◎絡みだと、◎が着外の回は○▲△が3着以内に来ても何も
    拾えない（検証ノート2026-08-31、◎一極集中で全滅6件の可視化）。

    採否・買い目の組み方は変えない。◎以外の印馬同士で買い目を作る余地が
    あるのに使っていない、と気づかせるだけの警告（2026-09-02 ユーザー承認）。

    **2026-09-08〜、bet_builder.pyが◎以外を軸にした保険（ワイド1点）を
    条件付きで自動追加するようになったため、このWARNは以前ほど毎回は
    立たない。** 保険を試みたが実オッズが無い・規律を満たせない等で
    見送った回は、これまでどおり立つ（buy_note にその理由が残る）。
    """
    if not race.bets:
        return None
    axis = set(race.horses_for('◎'))
    if not axis:
        return None
    if any(not (axis & set(bet.horses)) for bet in race.bets):
        return None  # 既に◎抜きの買い目がある

    others = race.marked_horses - axis
    if len(others) < 2:
        return None  # ◎抜きの組み合わせを作れるだけの印馬がいない

    return Finding(
        WARN, 'axis_dependency',
        f'{race.name}: 買い目が全て◎絡みで、◎が着外だと全滅する構成です',
        '◎以外の印馬同士（○▲△）の組み合わせを保険に1点残せないか検討してください。',
    )


# 特定の馬場での成績・適性を根拠にした記述。「良馬場は1-0-1-10」「重0-0-0-2」
# 「重馬場向き」「道悪向き」「良馬場成績2-2-2-1」など。「重賞」は拾わない。
GOING_BASED_PATTERN = re.compile(
    r'(良馬場|稍重|重馬場|不良|道悪|重)(は|で|の)?(成績|実績|向き|巧者|得意|苦手|\d+-\d+-\d+-\d+)')
GOING_TAG = '【馬場依存'
FRONT_LIST = '逃げ候補'


def check_note_going_tag(race):
    """馬場に依存した根拠があるのに【馬場依存：良／重】が無ければ知らせる。

    予想メソッド第1章ステップ1（2026-09-30 追加）。発表馬場が想定と違ったとき
    見直す印を拾えるようにするためのタグで、書き忘れの検出だけを行う。
    """
    note = race.note or ''
    if not note or not race.marks or GOING_TAG in note:
        return None
    hit = GOING_BASED_PATTERN.search(note)
    if not hit:
        return None
    return Finding(
        WARN, 'note_going_tag',
        f'{race.name}: 馬場に依存した根拠（「{hit.group(0)}」など）があるのに【馬場依存】の明記がありません',
        '該当する印・減点に【馬場依存：良】【馬場依存：重】を付け、'
        '発表馬場が想定と違う場合に上げる馬・下げる馬を確認してください（第1章ステップ1）。',
    )


def check_note_front_list(race):
    """noteに全頭の逃げ候補一覧が無ければ知らせる（第1章ステップ4、2026-09-30 追加）。"""
    note = race.note or ''
    if not note or not race.marks or FRONT_LIST in note:
        return None
    return Finding(
        WARN, 'note_front_list',
        f'{race.name}: noteに「逃げ候補一覧」がありません',
        '無印馬を含む全頭から「毎回ハナを主張する馬」「行ければ行く馬」を分けて書き、'
        '展開の前提にしてください（第1章ステップ4）。',
    )


# 朝のnoteが「このレースは見送り」と読める書き方。馬を印から外す意味の「見送り」
# （「減点方式で見送り」「見送り候補: 1,2,3」）は含めない。買い目の有無と食い違うのは
# レース単位の見送りだけ。2026-10-10〜20 の地方のnote 6件で「見送り寄り」が出て、
# うち2件（鎌倉記念・ミズナラ盃）は勝負度Bで買い目が出ていた。
NOTE_SKIP_RE = re.compile(r'見送り寄り|見送りが妥当|見送り推奨|レースは見送り|購入は見送り')


def check_note_says_skip(race):
    """noteが「見送り」と書いているのに買い目が出ていれば知らせる（2026-10-20 追加）。

    2026-10-27 からは bet_builder.skip_reason が同じ書き方を見て買い目を出さないので、
    検算経由の買い目でこれが出ることは無い。bet_builder を通らずに書かれた買い目
    （手入力など）の食い違いを知らせるために残している（買い目は止めない）。
    """
    note = race.note or ''
    match = NOTE_SKIP_RE.search(note)
    if not match or not race.bets:
        return None
    return Finding(
        WARN, 'note_says_skip',
        f'{race.name}: noteに「{match.group(0)}」とあるのに買い目が出ています'
        f'（勝負度{race.confidence or "未評価"}）',
        '買い目と勝負度は規律（合成オッズ・期待値）だけで決まり、noteの見送り判断は読まれません。'
        '買うなら見送り寄りとした理由が解消したかを確かめ、買わないなら見送りにしてください。',
    )


def check_win_odds_range(race, win_table):
    """単勝は4.0〜9.9倍を中心ゾーンとする（第8章）。

    2026-08-02 アイビスSDの再発防止。朝4.3倍だった◎が確定3.8倍まで売れ、
    レンジ下限を割って期待値1.10になっていた。
    """
    findings = []
    for bet in race.bets:
        if bet.type != '単勝':
            continue
        number = bet.horses[0]
        entry = win_table.get(number)
        if not entry:
            continue
        odds, _ = entry
        if odds < WIN_ODDS_MIN:
            findings.append(Finding(
                WARN, 'win_odds_below_range',
                f'{race.name}: 単勝{number}番が {odds:.1f}倍で推奨レンジ'
                f'（{WIN_ODDS_MIN}〜{WIN_ODDS_MAX}倍）の下限割れ',
                '売れてレンジ外に出た馬は単勝対象から外すのが原則です。'
                '条件好転の根拠が強い場合のみ3倍台も許容されます（第8章）。',
            ))
        elif odds > WIN_ODDS_MAX:
            findings.append(Finding(
                WARN, 'win_odds_above_range',
                f'{race.name}: 単勝{number}番が {odds:.1f}倍で推奨レンジ'
                f'（{WIN_ODDS_MIN}〜{WIN_ODDS_MAX}倍）の上限超え',
                '勝ち切る確率が一段落ちる帯です。10倍台前半までは許容範囲（第8章）。',
            ))
    return findings


def check_going(race, conditions):
    """馬場が渋っていたら知らせる。**どの馬を上げ下げするかは判断しない。**

    朝の予想は馬場状態が未発表のまま組まれることが多い。渋っていれば
    脚質と血統の前提が変わるが、その評価はメソッド第5章・第10章に沿って
    人が行う。ここは「前提が変わった」ことを見落とさせないための通知に留める。
    """
    import conditions as conditions_module

    if not conditions or not conditions.get('going'):
        return Finding(
            INFO, 'going_unknown',
            f'{race.name}: 馬場状態がまだ発表されていません',
        )
    if conditions_module.is_heavy(conditions):
        surface = conditions.get('surface') or ''
        return Finding(
            WARN, 'heavy_going',
            f"{race.name}: 馬場が「{conditions['going']}」です（{conditions_module.label(conditions)}）",
            'ダートは道悪で高速化し前有利が強まり、芝は時計がかかりパワー型が浮きます（第5章）。'
            '◎と相手の脚質・血統がこの馬場に合っているか確認してください（第10章）。',
        )
    return Finding(
        INFO, 'going_ok',
        f"{race.name}: {conditions_module.label(conditions)}",
    )


def check_going_experience(race, conditions, forms):
    """馬場が渋ったとき、印を打った馬にその馬場の実績があるかを照会する。

    第12章の分析シートは「馬場適性（良・稍重・重・不良）」を必須項目に挙げており、
    第6章も「適性不明な馬は軸にしない」としている。実績の有無は事実の照会なので
    機械が引く。**上げ下げの判断はしない。**
    """
    import form as form_module

    going, surface = (conditions or {}).get('going'), (conditions or {}).get('surface') or ''
    key = '芝' if '芝' in surface else 'ダート' if 'ダ' in surface else None
    if not going or going not in form_module.GOING_LEVELS[1:] or not forms:
        return []

    findings = []
    for mark in SENIOR_MARKS:
        for umaban in race.horses_for(mark):
            entry = forms.get(umaban) or {}
            record = entry.get('record') or {}
            if not record:
                continue
            if key and entry.get('by_surface'):
                record = entry['by_surface'].get(key) or {}   # 芝の重とダートの重は混ぜない
            if not form_module.has_experience(record, going):
                findings.append(Finding(
                    WARN, 'no_going_experience',
                    f'{race.name}: {mark}{umaban}番 {entry.get("name", "")} は'
                    f'「{going}」での出走がありません'
                    f'（{form_module.summarise(record, going) if record else key + "の出走なし"}）',
                    '当該馬場の適性が未知数です。'
                    '軸に据えてよいかを第6章・第12章に照らして確認してください。',
                ))
    return findings


def weight_swings(race, entries):
    """印馬・中穴候補のうち、馬体重が前走比±15kg以上動いた馬を返す。

    戻り値は {馬番: {name, weight, weight_diff, age, growth}}。growth は
    2〜3歳のプラス体重（第2章でポジティブ扱い）で、警告は出すが勝率は戻さない。
    体重が未発表（発走約1時間前まで）・前走比が無い馬は対象にしない（推測で埋めない）。
    """
    out = {}
    targets = set(race.marked_horses) | {p['umaban'] for p in race.partners}
    for umaban in sorted(targets):
        entry = (entries or {}).get(umaban) or {}
        diff = entry.get('weight_diff')
        if diff is None or abs(diff) < WEIGHT_SWING_KG:
            continue
        age = entry.get('age')
        out[umaban] = {
            'name': entry.get('name', ''),
            'weight': entry.get('weight'),
            'weight_diff': diff,
            'age': age,
            'growth': diff > 0 and age is not None and age <= WEIGHT_GROWTH_MAX_AGE,
        }
    return out


def weight_withdrawals(race, entries):
    """主観勝率の上乗せを取り消す馬番の集合（成長期のプラス体重を除く）。"""
    return {u for u, s in weight_swings(race, entries).items() if not s['growth']}


def check_weight_swing(race, entries):
    """馬体重の大幅増減を知らせる。勝率の扱いは bet_builder が行う。"""
    findings = []
    for umaban, swing in weight_swings(race, entries).items():
        marks = [m['mark'] for m in race.marks if m['umaban'] == umaban]
        label = (marks[0] if marks else '候補') + f'{umaban}番'
        text = (f'{race.name}: {label} {swing["name"]} の馬体重が'
                f'{swing["weight"]}kg（{swing["weight_diff"]:+d}）です')
        if swing['growth']:
            findings.append(Finding(
                INFO, 'weight_growth', text,
                f'{swing["age"]}歳のプラス体重は成長分とみて勝率は据え置きます（第2章）。'))
        else:
            findings.append(Finding(
                WARN, 'weight_swing', text,
                f'±{WEIGHT_SWING_KG}kg以上の変動（第1章 -2点）。朝の主観勝率の上乗せを'
                '取り消し、市場勝率で買い目を組み直しました。'))
    return findings


def check_confidence(race):
    """勝負度Cは印だけ記録して購入しない（第13章）。"""
    if race.confidence == 'C' and race.bets:
        return Finding(
            BLOCK, 'confidence_c_has_bets',
            f'{race.name}: 勝負度Cなのに買い目が {len(race.bets)}点あります',
            '勝負度Cは印を記録するのみで購入は非推奨です。買い目は記録しません。',
        )
    return None


# ----------------------------------------------------------------------
# まとめて適用
# ----------------------------------------------------------------------

class RaceVerdict:
    def __init__(self, race, findings, composite, bet_odds, win_table, meta,
                 conditions=None, forms=None, entries=None):
        self.race = race
        self.findings = findings
        self.composite = composite
        self.bet_odds = bet_odds
        self.win_table = win_table
        self.meta = meta
        self.conditions = conditions or {}
        self.forms = forms or {}
        # 出馬表（馬体重。中央のみ・発表前は weight が None）。
        self.entries = entries or {}
        # bet_builder の説明文（その回だけの一時的な情報）。discipline.py は
        # bet_builder を知らないので、呼び出し側（check.py）がここに直接
        # 代入する。race.note には書かない（2026-08-15、note が無限に
        # 積み重なる不具合の修正）。既定 None は「bet_builder を経由して
        # いない」（発走済み・データ欠損など）ことを表す。
        self.bet_note = None
        # bet_builder が候補として値付けした（Noneでないオッズが取れた）
        # 全券種のオッズ。{券種: {"馬番-馬番": オッズ}}。買われなかった
        # 候補も含む（2026-09-15、バックテストが「期待値側で落ちたか」を
        # 再現できるようにするため）。bet_note と同じ理由で check.py が
        # 代入する。既定は「bet_builder を経由していない」ことを表す空dict。
        self.priced_odds = {}

    @property
    def blocked(self):
        return any(f.severity == BLOCK for f in self.findings)

    @property
    def blocks(self):
        return [f for f in self.findings if f.severity == BLOCK]

    @property
    def warnings(self):
        return [f for f in self.findings if f.severity == WARN]

    @property
    def expected_value(self):
        if self.composite is None or self.race.subjective_hit_rate is None:
            return None
        return self.composite * self.race.subjective_hit_rate

    def to_dict(self):
        return {
            'race_id': self.race.race_id,
            'name': self.race.name,
            'blocked': self.blocked,
            'composite_odds': round(self.composite, 2) if self.composite else None,
            'expected_value': round(self.expected_value, 2) if self.expected_value else None,
            'bet_odds': [
                {'bet': str(bet), 'odds': odds}
                for bet, odds in zip(self.race.bets, self.bet_odds)
            ],
            # Harvilleモデルに通した市場勝率の元データ（出走全頭の単勝）。
            # 2026-09-15、後日「あの時なぜ別の候補が落ちたか」を再現するために追加。
            'win_odds': {str(n): v[0] for n, v in self.win_table.items() if v and v[0]},
            'win_ninki': {str(n): v[1] for n, v in self.win_table.items() if v and v[1] is not None},
            # bet_builder が評価した（Noneでないオッズが取れた）全候補のオッズ。
            # 採用されたか否かに関わらず残す（同上）。
            'priced_odds': self.priced_odds,
            # bet_builder の説明文（なぜこの買い目か／なぜ見送りか）。2026-10-20 追加。
            # それまでは保存しておらず、鎌倉記念が日中にCへ落ちた理由などを後から再現するしかなかった。
            # 検算のたびに1行ずつ残る（race.note には書かない。理由は bet_note の注記のとおり）。
            'bet_note': self.bet_note,
            'findings': [f.to_dict() for f in self.findings],
            'conditions': self.conditions,
            # 印馬・中穴候補の馬体重（2026-10-08〜）。±15kgルールの効き目を後で検証するため。
            'weights': {
                str(u): {'weight': e.get('weight'), 'diff': e.get('weight_diff'),
                         'age': e.get('age')}
                for u, e in self.entries.items()
                if u in set(self.race.marked_horses) | {p['umaban'] for p in self.race.partners}
            },
            'odds_meta': self.meta,
        }


def is_fixed_form(race):
    """中央の固定形（◎の単勝＋◎の複勝の2点）か。買い目の中身だけで判定する。"""
    honmei = race.horses_for('◎')
    if (race.org or 'jra') != 'jra' or not honmei or len(race.bets) != 2:
        return False
    return (sorted(b.type for b in race.bets) == sorted(['単勝', '複勝'])
            and all(b.horses == [honmei[0]] for b in race.bets))


def review_race(race, bet_odds, win_table, meta, now, day, conditions=None,
                forms=None, entries=None):
    """1レースに第13章の規律を全部あてる。

    entries は出馬表（form.fetch_entries）。馬体重の照会に使う（中央のみ）。
    """
    findings = []

    started = check_already_started(race, now, day)
    if started:
        findings.append(started)
        if started.code != 'no_start_time':
            # 発走済みなら以降の検算に意味がない（BLOCK＝未評価のまま発走／
            # INFO＝評価済みで直近の検算結果が最終形、のどちらでも同じ）。
            # bet_odds・win_table はここでは取得していない（check.py が
            # 発走済みレースはオッズを取りに行かない）ので、ここから先の
            # 合成オッズ・期待値チェックにかけると「オッズが取れない」という
            # 別の（誤った）警告になってしまう。
            return RaceVerdict(race, findings, None, bet_odds, win_table, meta,
                               conditions, forms)

    # 馬場は買い目の有無に関わらず知らせる（朝は未発表のことが多いため）
    findings.append(check_going(race, conditions))
    findings.extend(check_going_experience(race, conditions, forms))
    findings.extend(check_weight_swing(race, entries))

    confidence = check_confidence(race)
    if confidence:
        findings.append(confidence)

    if not race.bets:
        findings.append(Finding(
            INFO, 'no_bets', f'{race.name}: 買い目なし（勝負度{race.confidence or "未評価"}）'))
        return RaceVerdict(race, findings, None, bet_odds, win_table, meta,
                           conditions, forms, entries)

    # **中央の固定形（◎単勝＋◎複勝、2026-11-03 ユーザー承認）には、合成オッズ・期待値・
    # 相手の規律を掛けない。** 単勝と複勝の合成オッズは必ず3.0倍を割るので、掛けると
    # 毎回BLOCKになる。固定形は「主観勝率で期待値を出すと見立てが外れやすい組を選ぶ」
    # ことへの対策で、期待値の判定そのものを使わない（予想メソッド第13章冒頭の節）。
    if is_fixed_form(race):
        findings.append(Finding(
            INFO, 'fixed_form',
            f'{race.name}: 中央の固定形（◎{race.bets[0].horses[0]}の単勝＋複勝）。'
            '合成オッズ・期待値の基準は掛けません（第13章 2026-11-03）'))
        return RaceVerdict(race, findings, None, bet_odds, win_table, meta,
                           conditions, forms, entries)

    # noteの書き方（第1章ステップ1・4）。買うレースだけを見る。見送りのレースまで
    # 「要検討」にすると、見送りの表示と本物の警告が埋もれるため。
    for note_check in (check_note_going_tag, check_note_front_list, check_note_says_skip):
        finding = note_check(race)
        if finding:
            findings.append(finding)

    composite = composite_odds(bet_odds)
    partial = check_partial_odds(race, bet_odds)
    if partial:
        findings.append(partial)
    findings.append(check_composite_odds(race, composite))
    findings.append(check_expected_value(race, composite))

    contradiction = check_matched_marks(race)
    if contradiction:
        findings.append(contradiction)

    findings.extend(check_marked_only_trifecta(race))

    lone = check_lone_partner(race)
    if lone:
        findings.append(lone)

    axis_dep = check_axis_dependency(race)
    if axis_dep:
        findings.append(axis_dep)

    findings.extend(check_win_odds_range(race, win_table))

    return RaceVerdict(race, findings, composite, bet_odds, win_table, meta,
                       conditions, forms, entries)
