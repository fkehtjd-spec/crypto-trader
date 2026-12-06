import pybithumb
import datetime

orderbook = pybithumb.get_orderbook("BTC")
ms = int(orderbook["timestamp"])

dt = datetime.datetime.fromtimestamp(ms/1000)
print(dt)

orderbook = pybithumb.get_orderbook("BTC")
bids = orderbook["bids"]

for bid in bids:
    price = bid['price']
    quant = bid['quantity']
    print("매수호가: ", price, "매수잔량: ", quant)

asks = orderbook["asks"]

for ask in asks:
    price = ask['price']
    quant = ask['quantity']
    print("매도호가: ", price, "매도잔량: ", quant)

import pybithumb

btc = pybithumb.get_ohlcv("BTC")
close = btc['close']
print((close[0] + close[1] + close[2] + close[3] + close[4]) / 5)
print((close[1] + close[2] + close[3] + close[4] + close[5]) / 5)
print((close[2] + close[3] + close[4] + close[5] + close[6]) / 5)

import pybithumb

btc = pybithumb.get_ohlcv("BTC")
close = btc['close']

window = close.rolling(5)
ma5 = window.mean()
print(ma5)

import pybithumb

def bull_market(ticker):
    df = pybithumb.get_ohlcv(ticker)
    ma5 = df['close'].rolling(window=5).mean()
    price = pybithumb.get_current_price(ticker)
    last_ma5 = ma5.iloc[-2]

    if price > last_ma5:
        return True
    else:
        return False

tickers = pybithumb.get_tickers()
for ticker in tickers:
    is_bull = bull_market(ticker)
    if is_bull:
        print(ticker, " 상승장")
    else:
        print(ticker, " 하락장")

