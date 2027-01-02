"""
매일 장 마감 후 시세를 받아 data/*.csv 로 저장하고,
토니크로스 기준 지표를 계산해 data/summary.json 에 기록한다.
GitHub Actions 에서 실행된다.
"""
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf

TICKERS = {
    "VIX": "^VIX",
    "VIX3M": "^VIX3M",
    "VXX": "VXX",
    "SPX": "^GSPC",
    "SPY": "SPY",
    "QQQ": "QQQ",
    "SOXX": "SOXX",
    "SOXL": "SOXL",
    "SOXS": "SOXS",
    "GLD": "GLD",
    "SLV": "SLV",
    "EWY": "EWY",
    "IBIT": "IBIT",
    "BITX": "BITX",
    "TLT": "TLT",
    "BTCUSD": "BTC-USD",  # 비트코인 현물(24시간). 일봉 = UTC 00:00 마감, 주봉 = 일요일 마감(TradingView와 같음)
}
WATCH = ["SPX", "QQQ", "SOXX", "SOXL", "SOXS", "SPY", "GLD", "SLV", "EWY", "IBIT", "BITX", "TLT", "BTCUSD"]
CRYPTO = {"BTCUSD"}  # 진입 신호를 계산할 종목


# ───────────── 공통 지표 ─────────────
def to_weekly(df: pd.DataFrame, rule: str = "W-FRI") -> pd.DataFrame:
    w = df.resample(rule).agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    )
    return w.dropna(subset=["Close"])


def completed_weeks(w: pd.DataFrame, last_date: pd.Timestamp, end_day: int = 4) -> pd.DataFrame:
    # 마지막 주봉의 마감 요일(주식 금요일, 코인 일요일)이 아직 안 지났으면(진행 중) 제외
    if len(w) and w.index[-1] > last_date and last_date.weekday() != end_day:
        return w.iloc[:-1]
    return w


def stoch(df, n=5, sk=3, sd=3):
    ll = df["Low"].rolling(n).min()
    hh = df["High"].rolling(n).max()
    raw = (df["Close"] - ll) / (hh - ll) * 100
    k = raw.rolling(sk).mean()
    d = k.rolling(sd).mean()
    return k, d


def macd(close, f=19, s=39, sig=9):
    m = close.ewm(span=f, adjust=False).mean() - close.ewm(span=s, adjust=False).mean()
    sg = m.ewm(span=sig, adjust=False).mean()
    return m, sg, m - sg


def rma(x, n):
    return x.ewm(alpha=1 / n, adjust=False).mean()


def dmi(df, n=14):
    up = df["High"].diff()
    dn = -df["Low"].diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat(
        [df["High"] - df["Low"], (df["High"] - df["Close"].shift()).abs(), (df["Low"] - df["Close"].shift()).abs()],
        axis=1,
    ).max(axis=1)
    atr = rma(tr, n)
    pdi = 100 * rma(pd.Series(plus_dm, index=df.index), n) / atr
    mdi = 100 * rma(pd.Series(minus_dm, index=df.index), n) / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
    return pdi, mdi, rma(dx, n)


def mfi(df, n=14):
    tp = (df["High"] + df["Low"] + df["Close"]) / 3
    mf = tp * df["Volume"]
    pos = mf.where(tp > tp.shift(), 0.0).rolling(n).sum()
    neg = mf.where(tp < tp.shift(), 0.0).rolling(n).sum()
    return 100 - 100 / (1 + pos / neg)


def last_cross(a, b):
    """a 가 b 를 마지막으로 교차한 날짜와 방향"""
    above = a > b
    flips = above.ne(above.shift()) & above.shift().notna()
    if not flips.any():
        return None
    dt = flips[flips].index[-1]
    return {"date": dt.strftime("%Y-%m-%d"), "type": "골든크로스" if above.loc[dt] else "데드크로스"}


def r(x, nd=2):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)


# ───────────── 데이터 받기 ─────────────
def fill_latest(df: pd.DataFrame, tk: str) -> pd.DataFrame:
    """야후 일봉에 최신 거래일이 빠지거나 빈 값일 때, 정규장 1시간봉으로 그날 일봉을 만들어 붙인다."""
    try:
        h1 = yf.Ticker(tk).history(period="5d", interval="1h", auto_adjust=False, prepost=False)
    except Exception as ex:
        print(f"{tk} 1시간봉 실패: {ex}")
        return df
    h1 = h1.dropna(subset=["Close"])
    if h1.empty:
        return df
    h1.index = h1.index.tz_convert("America/New_York")
    days = {pd.Timestamp(d): g for d, g in h1.groupby(h1.index.date)}
    # 1시간봉 거래량은 일봉과 단위가 달라, 둘 다 있는 직전 날로 비율을 맞춘다
    ratio = None
    for ts in sorted(days, reverse=True):
        if ts in df.index and days[ts]["Volume"].sum() > 0 and df.loc[ts, "Volume"] > 0:
            ratio = df.loc[ts, "Volume"] / days[ts]["Volume"].sum()
            break
    for ts, g in sorted(days.items()):
        if len(df) == 0 or ts > df.index[-1]:
            vol = g["Volume"].sum() * ratio if ratio else np.nan
            med = df["Volume"].tail(20).median() if len(df) else np.nan
            # 1시간봉 거래량이 비정상적으로 크면(야후 오류) 20일 중앙값으로 둔다 — 바닥 거래량 오신호 방지
            if not (vol == vol) or (med == med and med > 0 and vol > 3 * med):
                vol = med
            df.loc[ts] = [g["Open"].iloc[0], g["High"].max(), g["Low"].min(), g["Close"].iloc[-1], vol]
            print(f"{tk} {ts.date()} 일봉을 1시간봉으로 보충")
    return df.sort_index()


data = {}
live_close = {}
for name, tk in TICKERS.items():
    df = yf.download(tk, period="5y", interval="1d", auto_adjust=False, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    df.index = pd.to_datetime(df.index).tz_localize(None)
    if name in CRYPTO:
        # 야후 코인 일봉은 하루씩 빠질 때가 있어, 빠진 UTC 일봉을 1시간봉으로 채운다
        today = pd.Timestamp(datetime.now(timezone.utc).date())
        try:
            h1 = yf.Ticker(tk).history(period="7d", interval="1h").dropna(subset=["Close"])
            h1.index = h1.index.tz_convert("UTC").tz_localize(None)
            for day, g in h1.groupby(h1.index.normalize()):
                if day < today and day not in df.index and len(g) >= 20:
                    df.loc[day] = [g["Open"].iloc[0], g["High"].max(), g["Low"].min(), g["Close"].iloc[-1],
                                  g["Volume"].sum() if g["Volume"].sum() > 0 else np.nan]
                    print(f"{tk} {day.date()} 일봉을 1시간봉으로 보충")
            df = df.sort_index()
        except Exception as ex:
            print(f"{tk} 1시간봉 보충 실패: {ex}")
        # 오늘(UTC) 일봉은 아직 진행 중이라 빼고, 마감된 일봉만 쓴다
        live = df[df.index >= today]
        df = df[df.index < today]
        live_close[name] = float(live["Close"].iloc[-1]) if len(live) else None
    else:
        df = fill_latest(df, tk)
    df.to_csv(f"data/{name}.csv", float_format="%.4f")
    data[name] = df

summary = {"generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")}

# ───────────── ① 시장 국면 (VIX) ─────────────
vix = data["VIX"]
last = vix.index[-1]
vw_all = to_weekly(vix)
vw = completed_weeks(vw_all, last)
k, d = stoch(vw)
k_all, d_all = stoch(vw_all)
dead = (k < d) & (k.shift() >= d.shift()) & (k.rolling(4).max() >= 80)
dead_dates = [i.strftime("%Y-%m-%d") for i in dead[dead].index[-5:]]
last_dead = dead[dead].index[-1] if dead.any() else None
weeks_since_dead = None if last_dead is None else int(round((last - last_dead).days / 7))
riskon_window = weeks_since_dead is not None and weeks_since_dead <= 4

vxx_w = completed_weeks(to_weekly(data["VXX"]), data["VXX"].index[-1])
pdi, mdi, adx = dmi(vxx_w)

vix_close = float(vix["Close"].iloc[-1])
vix3m_close = float(data["VIX3M"]["Close"].iloc[-1])
term = vix_close / vix3m_close
backward = term > 1.0
vix_rising = bool(k.iloc[-1] > d.iloc[-1])
vxx_riskoff = bool(pdi.iloc[-1] > mdi.iloc[-1])
off_count = int(vix_rising) + int(vxx_riskoff) + int(backward) + int(vix_close >= 25)

if riskon_window and not backward:
    regime = "리스크온"
elif off_count >= 2:
    regime = "리스크오프"
elif vix_close < 20 and not vix_rising and not vxx_riskoff and not backward:
    regime = "우호"
else:
    regime = "중립"

summary["regime"] = {
    "국면": regime,
    "리스크오프_조건_충족수": off_count,
    "VIX_종가": r(vix_close),
    "VIX_날짜": last.strftime("%Y-%m-%d"),
    "VIX_구간": "지하2층(≥30)" if vix_close >= 30 else "지하1층(≥25)" if vix_close >= 25 else "경계(20~25)" if vix_close >= 20 else "20 아래" if vix_close >= 17 else "안정(<17)",
    "VIX_주봉_K_마감": r(k.iloc[-1]),
    "VIX_주봉_D_마감": r(d.iloc[-1]),
    "VIX_주봉_K_진행중": r(k_all.iloc[-1]),
    "VIX_주봉_D_진행중": r(d_all.iloc[-1]),
    "VIX_주봉_정방향(K>D)": vix_rising,
    "VIX_주봉_과열(K>=80)": bool(k.iloc[-1] >= 80),
    "최근_과열후데드_주": dead_dates,
    "데드후_경과주": weeks_since_dead,
    "리스크온_창(데드후4주)": riskon_window,
    "VXX_주봉_PDI": r(pdi.iloc[-1]),
    "VXX_주봉_MDI": r(mdi.iloc[-1]),
    "VXX_주봉_ADX": r(adx.iloc[-1]),
    "VIX/VIX3M": r(term, 3),
    "백워데이션": bool(backward),
    "VIX_최근5일": [r(x) for x in vix["Close"].iloc[-5:]],
}

# ───────────── ② 종목별 차트·추세 ─────────────
summary["symbols"] = {}
for name in WATCH:
    df = data[name]
    c = df["Close"]
    m, s, h = macd(c)
    rule, end_day = ("W-SUN", 6) if name in CRYPTO else ("W-FRI", 4)
    wk = completed_weeks(to_weekly(df, rule), df.index[-1], end_day)
    wm, ws, wh = macd(wk["Close"])
    wmfi = mfi(wk)
    wsk, wsd = stoch(wk)
    ma = {n: c.rolling(n).mean().iloc[-1] for n in (20, 50, 200, 300)}
    body = df["Open"] - df["Close"]
    atr = (df["High"] - df["Low"]).rolling(14).mean()
    big_bear = (df["Close"] < df["Open"]) & (body >= atr)
    recov = big_bear.shift() & (c >= df["Close"].shift() + 0.7 * body.shift())
    bull3 = (c > df["Open"]) & (c.shift() > df["Open"].shift()) & (c.shift(2) > df["Open"].shift(2))
    vol_spike = (df["Volume"] > df["Volume"].rolling(20).mean() * 2) & (df["Low"] <= df["Low"].rolling(20).min())
    bb_mid_w = wk["Close"].rolling(20).mean().iloc[-1]
    recent = lambda ser: [i.strftime("%Y-%m-%d") for i in ser[ser].index[-3:]]
    summary["symbols"][name] = {
        "날짜": df.index[-1].strftime("%Y-%m-%d"),
        "종가": r(c.iloc[-1]),
        "전일대비%": r((c.iloc[-1] / c.iloc[-2] - 1) * 100),
        "일봉_MACD": r(m.iloc[-1]),
        "일봉_시그널": r(s.iloc[-1]),
        "일봉_히스토그램": r(h.iloc[-1]),
        "일봉_MACD>시그널": bool(m.iloc[-1] > s.iloc[-1]),
        "일봉_마지막교차": last_cross(m, s),
        "주봉_MACD>시그널(마감)": bool(wm.iloc[-1] > ws.iloc[-1]),
        "주봉_MACD_마지막교차": last_cross(wm, ws),
        "주봉_MFI14": r(wmfi.iloc[-1]),
        "주봉_MFI_최근4주최저": r(wmfi.iloc[-4:].min()),
        "주봉_스토캐스틱_K/D": [r(wsk.iloc[-1]), r(wsd.iloc[-1])],
        "MA20": r(ma[20]), "MA50": r(ma[50]), "MA200": r(ma[200]), "MA300": r(ma[300]),
        "200MA_위": bool(c.iloc[-1] > ma[200]),
        "300MA_위": bool(c.iloc[-1] > ma[300]),
        "주봉_볼린저_중앙(반등목표)": r(bb_mid_w),
        "최근_3연속양봉": recent(bull3),
        "최근_큰음봉70%회복": recent(recov.fillna(False)),
        "최근_바닥거래량": recent(vol_spike),
        "최근5일_종가": [r(x) for x in c.iloc[-5:]],
    }
    if name in CRYPTO:
        summary["symbols"][name]["진행중_일봉_현재가"] = r(live_close.get(name))

# 비트코인 ↔ IBIT 환산 비율: IBIT 마지막 정규장 종가 시각(16:00 ET)의 비트코인 가격 / IBIT 종가
try:
    ib = data["IBIT"]
    h1 = yf.Ticker("BTC-USD").history(period="7d", interval="1h").dropna(subset=["Close"])
    h1.index = h1.index.tz_convert("America/New_York")
    d0 = ib.index[-1].date()
    at = h1[(h1.index.date == d0) & (h1.index.hour == 15)]  # 15:00~16:00 봉의 종가 = 16:00 가격
    if len(at):
        btc16 = float(at["Close"].iloc[-1])
        summary["symbols"]["BTCUSD"]["IBIT_환산"] = {
            "기준일": str(d0),
            "BTC_16시ET": r(btc16),
            "IBIT_종가": r(ib["Close"].iloc[-1]),
            "BTC/IBIT": r(btc16 / float(ib["Close"].iloc[-1]), 1),
            "설명": "IBIT 옵션 레벨 × BTC/IBIT = 비트코인 가격",
        }
except Exception as ex:
    print(f"BTC/IBIT 비율 실패: {ex}")

with open("data/summary.json", "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print(json.dumps(summary["regime"], ensure_ascii=False, indent=2))
