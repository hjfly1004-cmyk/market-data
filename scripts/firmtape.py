"""firmtape.com/gex 표를 읽어 data/firmtape.json 으로 저장.
플립 가격 = spot × (1 + to flip%). 페이지 구조가 바뀌면 조용히 실패(기존 파일 유지)."""
import json, re, sys, html, datetime, urllib.request
from pathlib import Path

URL = "https://firmtape.com/gex"
WANT = ["QQQ", "SOXX", "SOXL", "SOXS", "GLD", "SLV", "EWY", "TLT", "IBIT", "SPY", "SPX"]

def num(s):
    s = s.replace(",", "").replace("$", "").replace("x", "").strip()
    mult = 1
    if s and s[-1] in "KMB":
        mult = {"K": 1e3, "M": 1e6, "B": 1e9}[s[-1]]; s = s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return None

def main(path=None):
    if path:
        h = Path(path).read_text()
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        h = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    rows = {}
    for tr in re.findall(r"<tr>(.*?)</tr>", h, re.S):
        m = re.search(r'href="/gex/[^"]+"><b>([^<]+)</b>', tr)
        if not m:
            continue
        sym = html.unescape(m.group(1)).strip()
        if sym not in WANT or sym in rows:
            continue
        tds = [html.unescape(re.sub(r"<[^>]+>", "", t)).strip() for t in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        # 0 sym, 1 type, 2 spot, 3 bar, 4 net/vol, 5 net per 1%, 6 to flip, 7 call wall, 8 put wall, 9 regime, 10 grade, 11 refresh
        if len(tds) < 10:
            continue
        spot = num(tds[2]); tf = tds[6]
        tfv = num(tf.replace("%", "")) if tf not in ("n/a", "") else None
        rows[sym] = {
            "spot": spot,
            "net_gamma_own_volume": tds[4],
            "net_per_1pct": tds[5],
            "net_per_1pct_usd": num(tds[5]),
            "to_flip_pct": tfv,
            "flip": round(spot * (1 + tfv / 100), 2) if (spot and tfv is not None) else None,
            "call_wall": num(tds[7]),
            "put_wall": num(tds[8]),
            "regime": tds[9],
            "grade": tds[10] if len(tds) > 10 else None,
        }
    if len(rows) < 3:
        print("firmtape: 표를 못 읽음", len(rows)); sys.exit(1)
    fut = {}
    for m in re.finditer(r"<tr>(.*?)</tr>", h, re.S):
        tds = [html.unescape(re.sub(r"<[^>]+>", " ", t)).split() for t in re.findall(r"<td[^>]*>(.*?)</td>", m.group(1), re.S)]
        if tds and tds[0] and tds[0][0] in ("ES", "NQ", "RTY") and len(tds) >= 6:
            fut[tds[0][0]] = {"price": " ".join(tds[1]), "flip": " ".join(tds[2]), "call_wall": " ".join(tds[3]), "put_wall": " ".join(tds[4]), "as_of": " ".join(tds[5])}
    out = {
        "fetched_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "source": URL,
        "note": "spot 이 저장소 종가와 1% 넘게 다르면 firmtape 미갱신으로 보고 계산값 사용",
        "futures": fut,
        "symbols": rows,
    }
    Path("data").mkdir(exist_ok=True)
    Path("data/firmtape.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
