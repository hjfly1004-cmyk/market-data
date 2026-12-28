"""
VIX(^VIX) 옵션체인의 행사가별 미결제약정(OI)·거래량을 모아 data/options/VIX.json 과
data/summary.json 의 "vix_options" 항목에 기록한다. scripts/options_gex.py 다음에 실행된다.

- VIX 옵션은 현물 VIX 가 아니라 VIX 선물 가격으로 정산되므로, 현물 기준 감마(플립·넷감마)는
  계산하지 않고 물량(OI)·거래량만 본다. (토니 기준: "월물 풋 청산 후 남는 콜", "VIX 풋이 늘어나는지",
  "15~13 풋 쌓임 = 리스크온 판별, 17~18 에만 있으면 아직 아님")
- OI 는 거래소가 장 시작 전에 갱신하므로 "전 거래일 장 시작 시점" 물량이다.
- 직전 파일과 비교해 행사가별 풋·콜 OI 증감을 남긴다(같은 날 두 번 돌면 증감이 0 일 수 있다).
"""
import json
import math
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

SYMBOL = "^VIX"
MAX_DAYS = 60          # 합산에 넣을 최대 만기(일)
EACH_COUNT = 6         # 따로 보여줄 가까운 만기 개수
KEY_PUTS = [12, 13, 13.5, 14, 15, 16, 17, 18, 19, 20]
KEY_CALLS = [20, 22, 25, 30, 35, 40]
ET = ZoneInfo("America/New_York")
OUT = "data/options/VIX.json"


def r(x, nd=2):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), nd)


def third_friday(y, m):
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def is_monthly(d: date) -> bool:
    """VIX 월물 만기 = 다음 달 SPX 셋째 금요일 30일 전 수요일(휴일이면 하루 앞당겨짐)."""
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    std = third_friday(y, m) - timedelta(days=30)
    return d in (std, std - timedelta(days=1))


def load(tk, exp):
    ch = tk.option_chain(exp)
    rows = []
    for side, df in (("C", ch.calls), ("P", ch.puts)):
        if df is None or df.empty:
            continue
        rows.append(pd.DataFrame({
            "strike": df["strike"].astype(float),
            "oi": df["openInterest"].fillna(0).astype(float),
            "vol": df["volume"].fillna(0).astype(float),
            "side": side,
        }))
    c = pd.concat(rows, ignore_index=True)
    c["exp"] = exp
    return c


def top(s, n=5):
    s = s[s > 0].sort_values(ascending=False).head(n)
    return [[r(k), r(v, 0)] for k, v in s.items()]


def stats(c: pd.DataFrame, label: str) -> dict:
    oi = c.groupby(["strike", "side"])["oi"].sum().unstack(fill_value=0.0)
    vol = c.groupby(["strike", "side"])["vol"].sum().unstack(fill_value=0.0)
    for t in (oi, vol):
        for col in ("C", "P"):
            if col not in t:
                t[col] = 0.0
    mx = lambda s: [r(s.idxmax()), r(s.max(), 0)] if (s > 0).any() else None
    return {
        "구분": label,
        "콜OI최대(행사가,OI)": mx(oi["C"]),
        "풋OI최대(행사가,OI)": mx(oi["P"]),
        "콜OI_상위(행사가,OI)": top(oi["C"]),
        "풋OI_상위(행사가,OI)": top(oi["P"]),
        "콜OI합": r(oi["C"].sum(), 0),
        "풋OI합": r(oi["P"].sum(), 0),
        "풋콜OI비율": r(oi["P"].sum() / max(oi["C"].sum(), 1), 2),
        "콜거래량_상위(행사가,거래량)": top(vol["C"], 6),
        "풋거래량_상위(행사가,거래량)": top(vol["P"], 6),
        "풋콜거래량비율": r(vol["P"].sum() / max(vol["C"].sum(), 1), 2),
    }


def by_strike(c: pd.DataFrame) -> dict:
    oi = c.groupby(["strike", "side"])["oi"].sum().unstack(fill_value=0.0)
    for col in ("C", "P"):
        if col not in oi:
            oi[col] = 0.0
    return {f"{k:g}": [r(oi.at[k, "C"], 0), r(oi.at[k, "P"], 0)] for k in oi.index if oi.at[k, "C"] + oi.at[k, "P"] > 0}


def changes(now_map: dict, prev_map: dict) -> dict:
    ks = set(now_map) | set(prev_map)
    d = {k: [(now_map.get(k, [0, 0])[i] or 0) - (prev_map.get(k, [0, 0])[i] or 0) for i in (0, 1)] for k in ks}
    def rank(i, up):
        items = sorted(((float(k), v[i]) for k, v in d.items() if (v[i] > 0 if up else v[i] < 0)),
                       key=lambda x: -abs(x[1]))[:5]
        return [[r(k), r(v, 0)] for k, v in items]
    key = lambda lst, i: {f"{k:g}": [(now_map.get(f"{k:g}", [0, 0])[i]), d.get(f"{k:g}", [0, 0])[i]] for k in lst}
    return {
        "풋OI_증가상위(행사가,증감)": rank(1, True),
        "풋OI_감소상위(행사가,증감)": rank(1, False),
        "콜OI_증가상위(행사가,증감)": rank(0, True),
        "콜OI_감소상위(행사가,증감)": rank(0, False),
        "주요_풋(행사가:[OI,증감])": key(KEY_PUTS, 1),
        "주요_콜(행사가:[OI,증감])": key(KEY_CALLS, 0),
    }


def main():
    now = datetime.now(timezone.utc)
    prev = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    tk = yf.Ticker(SYMBOL)
    hist = tk.history(period="5d").dropna(subset=["Close"])
    spot, spot_date = float(hist["Close"].iloc[-1]), hist.index[-1].strftime("%Y-%m-%d")
    today = now.astimezone(ET).date()
    exps = [e for e in tk.options
            if 0 <= (datetime.strptime(e, "%Y-%m-%d").date() - today).days <= MAX_DAYS
            and not (datetime.strptime(e, "%Y-%m-%d").date() == today and now.astimezone(ET).hour >= 16)]
    chains = []
    for e in exps:
        try:
            chains.append(load(tk, e))
        except Exception as ex:
            print(f"VIX {e} 실패: {ex}")
    if not chains:
        raise SystemExit("VIX 옵션체인을 받지 못함")
    allc = pd.concat(chains, ignore_index=True)
    res = {
        "generated_at_utc": now.strftime("%Y-%m-%d %H:%M"),
        "기준가(VIX현물)": r(spot),
        "기준가_날짜": spot_date,
        "OI_기준": "전 거래일 장 시작 시점 미결제약정",
        "주의": "VIX 옵션은 VIX 선물로 정산 → 감마·플립 없이 물량만 봄",
        "만기별": [],
    }
    for e in exps[:EACH_COUNT]:
        d = datetime.strptime(e, "%Y-%m-%d").date()
        res["만기별"].append({"만기": e, "DTE": (d - today).days, "월물": is_monthly(d),
                            **stats(allc[allc["exp"] == e], f"{e} 단독")})
    monthly = [e for e in exps if is_monthly(datetime.strptime(e, "%Y-%m-%d").date())]
    if monthly:
        res["가까운_월물"] = {"만기": monthly[0], **stats(allc[allc["exp"] == monthly[0]], "가까운 월물")}
    res["전체합산"] = {"만기수": len(exps), **stats(allc, f"{MAX_DAYS}일 이내 전체 만기 합산")}
    res["행사가별_OI(콜,풋)"] = by_strike(allc)
    pm = prev.get("행사가별_OI(콜,풋)")
    if pm and prev.get("기준가_날짜") != spot_date:
        res["전일대비"] = {"비교기준": prev.get("generated_at_utc"), **changes(res["행사가별_OI(콜,풋)"], pm)}
    elif prev.get("전일대비"):
        res["전일대비"] = prev["전일대비"]  # 같은 날 재실행: 직전 증감 유지
    os.makedirs("data/options", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    path = "data/summary.json"
    summary = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    summary["vix_options"] = {k: res[k] for k in ("generated_at_utc", "기준가(VIX현물)", "기준가_날짜", "주의") }
    summary["vix_options"]["가까운_월물"] = res.get("가까운_월물")
    summary["vix_options"]["전체합산"] = {k: v for k, v in res["전체합산"].items() if "거래량" not in k}
    summary["vix_options"]["전일대비"] = res.get("전일대비")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: res.get(k) for k in ("기준가(VIX현물)", "가까운_월물", "전일대비")}, ensure_ascii=False, indent=1)[:4000])


if __name__ == "__main__":
    main()
