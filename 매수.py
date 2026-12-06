import pybithumb
import time

con_key = "5962824064f12b8242275567eec99cdb"
sec_key = "fccc354688a19204bda117ab8ad141f7"

bithumb = pybithumb.Bithumb(con_key, sec_key)
krw = bithumb.get_balance("BTC")[2]
orderbook = pybithumb.get_orderbook("BTC")

asks = orderbook['asks']
sell_price = asks[0]['price']
unit = krw/float(sell_price)

order = bithumb.buy_market_order("BTC", unit)
print(order)


bithumb = pybithumb.Bithumb(con_key, sec_key)
unit = bithumb.get_balance("BTC")[0]
order = bithumb.sell_market_order("BTC", unit)
print(order)