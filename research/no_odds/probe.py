"""公開データの形を見る。出すのは列名・件数・値の種類・分布だけ（馬やレースの行は出さない）。"""
import glob
import sys

import pandas as pd

pd.set_option('display.width', 200, 'display.max_columns', 60, 'display.max_rows', 200)
for path in sorted(glob.glob(sys.argv[1] + '/**/*.csv', recursive=True)):
    df = pd.read_csv(path, low_memory=False, dtype=str)
    print('\n#####', path.rsplit('/', 1)[-1], df.shape)
    print(list(df.columns))
    if 'race_result' not in path:
        print(df.notna().mean().round(3).to_dict())
        continue
    year = df['レース日付'].str[:4]
    print('日付の形', df['レース日付'].str.replace(r'\d', '9', regex=True).value_counts().head(5).to_dict())
    for c in df.columns:
        s = df[c].dropna()
        shape = s.str.replace(r'\d', '9', regex=True)
        if s.nunique() <= 40:
            print(c, '値', s.value_counts().to_dict())
        elif shape.nunique() <= 40:
            print(c, '形', shape.value_counts().head(12).to_dict())
        else:
            print(c, '種類', s.nunique(), '埋まり', round(len(s) / len(df), 4))
    cols = ['着順', 'タイム', '1コーナー', '4コーナー', '上り', '単勝', '人気', '馬体重', '賞金(万円)', '調教師', '騎手']
    t = df[cols].notna().groupby(year).mean().round(3)
    t.insert(0, 'レース', df.groupby(year)['レースID'].nunique())
    t.insert(1, '頭', df.groupby(year).size())
    print(t.to_string())
    print('馬齢の分布', df.groupby(year.str[:3] + '0年代')['馬齢'].value_counts(normalize=True).round(3).unstack().to_string())
    print('重複した行', int(df.duplicated(['レースID', '馬番']).sum()))
    ok = df[df['着順'] == '1']
    print('1着の頭数が1でないレース', int((ok.groupby('レースID').size() != 1).sum()))
    print('競争条件の種類', df['競争条件'].value_counts().head(60).to_dict() if '競争条件' in df else '')
