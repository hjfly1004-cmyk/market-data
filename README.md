# market-data

미국장 마감 후 매일 자동으로 시세를 받아 저장하고, 토니크로스 매매기준 지표를 계산합니다.

- 수집 종목: VIX, VIX3M, VXX, SPX(^GSPC), SPY, QQQ, SOXX, SOXL
- 실행: 매일 한국시간 06:30 (GitHub Actions `시세 수집`), Actions 탭에서 수동 실행도 가능
- 결과
  - `data/<종목>.csv`: 최근 5년 일봉
  - `data/summary.json`: 시장 국면(VIX 주봉 스토캐스틱, VXX DMI, VIX/VIX3M)과 종목별 MACD(19,39,9)·이평·주봉 MFI 등

주봉 값은 마감된 주봉 기준이며, 진행 중인 주의 값은 `_진행중` 항목으로 따로 기록합니다.

## 옵션 감마 (QQQ·SOXL)

`scripts/options_gex.py`가 시세 수집 직후 옵션체인(행사가별 미결제약정·내재변동성)을 받아 계산합니다.

- 결과: `data/summary.json`의 `options` 항목, `data/options/<종목>.json`
- 항목: 넷감마($/1%), 제로감마 플립, 콜월(현재가 위 넷감마 최대 행사가), 풋월(현재가 아래 넷감마 최소 행사가), 맥스페인, 감마·OI 상위 행사가, 풋콜 OI 비율
- 범위: 이번 주 금요일까지 모든 만기 각각(만기별 맥스페인 포함, 최소 3개), 9일 이내 만기 합산(`1주합산`), 90일 이내 전체 합산(`전체합산`)
- 가정: 딜러가 콜은 롱·풋은 숏(OptionCharts 등 무료 사이트와 같은 방식). firmtape 등과 플립이 1~2달러 다를 수 있음
- OI는 거래소가 장 시작 전에 갱신하므로 전 거래일 장 시작 시점 물량입니다

## 4시간봉 지표 (QQQ·SOXL·SPY·GLD·SLV·EWY)

`scripts/h4.py`가 정규장 1시간봉을 09:30~13:30, 13:30~16:00 두 봉으로 묶어 계산합니다. 결과는 `data/summary.json`의 `h4` 항목입니다.
6·18·120MA, 볼린저(20,2), 슬로우 스토캐스틱(5,3,3)(12,5,5), MACD(5,34,5)(19,39,9), RSI(14), MFI(14).
TradingView 화면이 프리·애프터·오버나잇을 포함하면 값이 조금 다를 수 있습니다.

옵션 항목에는 행사가별 거래량 상위(콜·풋)와 풋콜 거래량 비율도 들어 있습니다.

## DIX·GEX (SqueezeMetrics)

`scripts/dix.py`가 https://squeezemetrics.com/monitor/static/DIX.csv 를 받아 `data/DIX.csv`로 저장하고, `data/summary.json`의 `dix` 항목에 최신 DIX·GEX, 20일 최저 여부, 1년 백분위(하위 10% = 저점권), 최근 20일 저점 갱신일을 기록합니다.
- 토니 기준: DIX·GEX 동시 쌍바닥 = 찐타점, DIX 저점만이면 1~2일 변동 더.
- "20일 최저" 판정은 계산 편의상 정한 기준이며 토니가 숫자로 정한 것은 아닙니다.
