import requests
import datetime

r = requests.get("https://api.korbit.co.kr/v1/ticker/detailed?currency_pair=btc_krw")
bitcoin = r.json()

timestamp = bitcoin['timestamp']
date = datetime.datetime.fromtimestamp(timestamp/1000)
print(date)

from pandas import Series

data = ['2018-08-01', '2018-08-02', '2018-08-03', '2018-08-04', '2018-08-05']
xrp_close = [512, 508, 512, 507, 500]
s = Series(xrp_close, index=data)

print(s['2018-08-02': '2018-08-04'])
print(s[0:2])

from pandas import DataFrame

data = {"open" : [730, 350], "high": [110, 210], "low": [700, 710], "close": [750, 770]}
df = DataFrame(data, index=["2018-08-01", "2018-08-02"])
print(df)

import pandas as pd
df = pd.read_excel("C:/Users/nadoy/PythonProject/ohlc.xlsx")
print(df)

df = df.set_index('date')
print(df)

df. to_excel("C:/Users/nadoy/PythonProject/ohlc-2.xlsx")


data = {"open": [737, 750, 770], "high": [755, 780, 770], "low": [700, 710, 750], "close": [750, 770, 730]}
df = DataFrame(data, index=["2018-08-01", "2018-08-02", "2018-08-03"])
volume = df["high"] - df["low"]
df["volme"] = volume
print(df)