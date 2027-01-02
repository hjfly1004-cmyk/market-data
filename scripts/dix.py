"""
SqueezeMetrics DIX·GEX를 받아 data/DIX.csv 로 저장하고
data/summary.json 의 "dix" 항목에 최신값과 저점 여부를 기록한다.

출처: https://squeezemetrics.com/monitor/static/DIX.csv (무료 공개, 매일 장 마감 후 갱신)
- DIX: S&P500 종목 다크풀 공매도 비율(대용 매수 흐름). 보통 0.35~0.50 사이.
- GEX: S&P500 옵션 딜러 감마 노출(달러). 음수면 변동성 증폭 구간.
토니 기준: "DIX·GEX 동시 쌍바닥 = 찐타점, DIX 저점만이면 1~2일 변동 더",
"VIX 고점일 때마다 DIX 바닥이 나왔다"(2026-12-03).
"""
import gzip
import io
import json
import os
import urllib.request

import numpy as np
import pandas as pd

URL = "https://squeezemetrics.com/monitor/static/DIX.csv"
OUT_CSV = "data/DIX.csv"
SUMMARY = "data/summary.json"


def download() -> pd.DataFrame:
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (market-data bot)"})
    raw = urllib.request.urlopen(req, timeout=60).read()
    if raw[:2] == b"\x1f\x8b":  # gzip
        raw = gzip.decompress(raw)
    text = raw.decode("utf-8-sig", errors="replace")
    df = pd.read_csv(io.StringIO(text))
    df.columns = [c.strip().lower() for c in df.columns]
    date_col = next((c for c in df.columns if "date" in c), df.columns[0])
    df[date_col] = pd.to_datetime(df[date_col])
    df = df.rename(columns={date_col: "date"}).set_index("date").sort_index()
    for c in df.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    if "dix" not in df.columns or "gex" not in df.columns:
        raise ValueError(f"예상한 열(dix, gex)이 없음: {list(df.columns)}")
    return df


def r(x, nd=4):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)


def lows(s: pd.Series, nd: int, window: int = 20, lookback: int = 120):
    """최근 lookback일 안에서 '직전 window일 최저'를 새로 찍은 날짜들(가장 최근 3개)."""
    roll_min = s.rolling(window, min_periods=window).min()
    hit = s[(s == roll_min)].loc[s.index[-lookback]:] if len(s) > lookback else s[(s == roll_min)]
    return [(str(d.date()), r(v, nd)) for d, v in hit.iloc[-3:].items()]


def describe(s: pd.Series, name: str) -> dict:
    s = s.dropna()
    last, prev = s.iloc[-1], s.iloc[-2]
    one_year = s.loc[s.index[-1] - pd.Timedelta(days=365):]
    pct = float((one_year < last).mean() * 100)
    return {
        "최신": r(last, 4 if name == "dix" else 0),
        "전일": r(prev, 4 if name == "dix" else 0),
        "20일최저": r(s.iloc[-20:].min(), 4 if name == "dix" else 0),
        "20일최저_여부": bool(last <= s.iloc[-20:].min()),
        "1년_백분위": round(pct, 1),
        "저점권_1년하위10%": bool(pct <= 10),
        "최근_20일저점_갱신일": lows(s, 4 if name == "dix" else 0),
    }


def main():
    df = download()
    os.makedirs("data", exist_ok=True)
    df.to_csv(OUT_CSV)

    dix = describe(df["dix"], "dix")
    gex = describe(df["gex"], "gex")
    both_low = dix["20일최저_여부"] and gex["20일최저_여부"]
    out = {
        "출처": URL,
        "기준일": str(df.index[-1].date()),
        "DIX": dix,
        "GEX": gex,
        "동시_20일저점": both_low,
        "동시_저점권_1년하위10%": dix["저점권_1년하위10%"] and gex["저점권_1년하위10%"],
        "GEX_음수": bool(df["gex"].iloc[-1] < 0),
        "설명": "토니 기준: DIX·GEX 동시 쌍바닥 = 찐타점, DIX 저점만이면 1~2일 변동 더. "
                "20일최저·1년 하위 10% 판정은 계산 편의상 정한 기준(토니가 숫자로 정한 것 아님).",
    }

    summary = json.load(open(SUMMARY, encoding="utf-8")) if os.path.exists(SUMMARY) else {}
    summary["dix"] = out
    with open(SUMMARY, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
