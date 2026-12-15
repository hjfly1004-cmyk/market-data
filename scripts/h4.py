"""
QQQ·SOXL·SPY·GLD·SLV 4시간봉 지표를 계산해 data/summary.json 의 "h4" 항목에 기록한다.
1시간봉(정규장)을 받아 하루를 09:30~13:30, 13:30~16:00 두 봉으로 묶는다(TradingView 4시간봉 정규장과 같은 구간).
TradingView 화면이 프리·애프터·오버나잇을 포함하면 값이 조금 다를 수 있다.
지표: 6·18·120MA, 볼린저(20,2), 슬로우 스토캐스틱(5,3,3)(12,5,5), MACD(5,34,5)(19,39,9), RSI(14), MFI(14)
"""
import json
import os

import numpy as np
import pandas as pd
import yfinance as yf

SYMBOLS = ["QQQ", "SOXX", "SOXL", "SOXS", "SPY", "GLD", "SLV", "EWY", "IBIT", "BITX", "TLT"]


def r(x, nd=2):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)


def to_h4(h1: pd.DataFrame) -> pd.DataFrame:
    idx = h1.index.tz_convert("America/New_York")
    h1 = h1.copy()
    h1.index = idx
    h1 = h1[(idx.time >= pd.Timestamp("09:30").time()) & (idx.time < pd.Timestamp("16:00").time())]
    half = np.where((h1.index.hour * 60 + h1.index.minute) < 13 * 60 + 30, "09:30", "13:30")
    grp = [f"{d.date()} {h}" for d, h in zip(h1.index, half)]
    out = h1.groupby(grp).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
    out.index = pd.to_datetime(out.index)
    return out.sort_index()


def slow_stoch(df, n, k, d):
    ll = df["Low"].rolling(n).min()
    hh = df["High"].rolling(n).max()
    fast = (df["Close"] - ll) / (hh - ll) * 100
    kk = fast.rolling(k).mean()
    return kk, kk.rolling(d).mean()


def macd(c, f, s, sig):
    m = c.ewm(span=f, adjust=False).mean() - c.ewm(span=s, adjust=False).mean()
    return m, m.ewm(span=sig, adjust=False).mean()


def rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def mfi(df, n=14):
    tp = (df["High"] + df["Low"] + df["Close"]) / 3
    mf = tp * df["Volume"]
    pos = mf.where(tp > tp.shift(), 0.0).rolling(n).sum()
    neg = mf.where(tp < tp.shift(), 0.0).rolling(n).sum()
    return 100 - 100 / (1 + pos / neg)


def last_cross(a, b):
    above = a > b
    flips = above.ne(above.shift()) & above.shift().notna()
    if not flips.any():
        return None
    dt = flips[flips].index[-1]
    return {"봉": dt.strftime("%Y-%m-%d %H:%M"), "type": "골든크로스" if above.loc[dt] else "데드크로스"}


def run(sym):
    h1 = yf.Ticker(sym).history(period="180d", interval="1h", auto_adjust=False, prepost=False)
    df = to_h4(h1)
    c = df["Close"]
    bb_mid = c.rolling(20).mean()
    bb_sd = c.rolling(20).std(ddof=0)
    k5, d5 = slow_stoch(df, 5, 3, 3)
    k12, d12 = slow_stoch(df, 12, 5, 5)
    m5, s5 = macd(c, 5, 34, 5)
    m19, s19 = macd(c, 19, 39, 9)
    last = -1
    return {
        "마지막봉": df.index[last].strftime("%Y-%m-%d %H:%M") + " ET",
        "시가": r(df["Open"].iloc[last]), "고가": r(df["High"].iloc[last]), "저가": r(df["Low"].iloc[last]), "종가": r(c.iloc[last]),
        "MA6": r(c.rolling(6).mean().iloc[last]), "MA18": r(c.rolling(18).mean().iloc[last]), "MA120": r(c.rolling(120).mean().iloc[last]),
        "볼린저_중앙": r(bb_mid.iloc[last]), "볼린저_상단": r((bb_mid + 2 * bb_sd).iloc[last]), "볼린저_하단": r((bb_mid - 2 * bb_sd).iloc[last]),
        "스토캐스틱533_K/D": [r(k5.iloc[last]), r(d5.iloc[last])],
        "스토캐스틱1255_K/D": [r(k12.iloc[last]), r(d12.iloc[last])],
        "MACD5345/시그널": [r(m5.iloc[last]), r(s5.iloc[last])],
        "MACD19399/시그널": [r(m19.iloc[last]), r(s19.iloc[last])],
        "MACD19399_마지막교차": last_cross(m19, s19),
        "MACD19399_0선위": bool(m19.iloc[last] > 0),
        "RSI14": r(rsi(c).iloc[last]), "MFI14": r(mfi(df).iloc[last]),
        "최근6봉_종가": [r(x) for x in c.iloc[-6:]],
    }


def main():
    out = {}
    for s in SYMBOLS:
        try:
            out[s] = run(s)
        except Exception as ex:
            out[s] = {"오류": str(ex)}
    path = "data/summary.json"
    summary = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    summary["h4"] = {"설명": "정규장 1시간봉을 09:30·13:30 두 구간으로 묶은 4시간봉", **out}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
