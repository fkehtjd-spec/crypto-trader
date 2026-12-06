import sys
from PyQt5 import uic
from PyQt5.QtWidgets import QApplication, QMainWindow
from pybithumb import Bithumb
import pybithumb
import datetime
import time
from PyQt5.QtCore import QThread, pyqtSignal

from volatility import get_yesterday_ma5, buy_crypto_currency, get_target_price, sell_crypto_currency


class VolatilityWorker(QThread):
    tradingSent = pyqtSignal(str, str, str)

    def __init__(self, ticker, bithumb):
        super().__init__()
        self.ticker = ticker
        self.bithumb = bithumb
        self.alive = True

    def run(self):
        now = datetime.datetime.now()
        mid = datetime.datetime(now.year, now.month, now.day) + datetime.timedelta(1)
        ma5 = get_yesterday_ma5(self.ticker)
        target_price = get_target_price(self.ticker)
        wait_flag = False

        while self.alive:
            try:
                now = datetime.datetime.now()
                if mid < now < mid + datetime.timedelta(seconds=10):
                    target_price = get_target_price(self.ticker)
                    mid = datetime.datetime(now.year, now.month, now.day) + datetime.timedelta(1)
                    ma5 = get_yesterday_ma5(self.ticker)
                    desc = sell_crypto_currency(self.bithumb, self.ticker)

                    result = self.bithumb.get_order_completed(desc)
                    timestamp = result['data']['order_date']
                    dt = datetime.datetime.fromtimestamp( int(int(timestamp)/1000000) )
                    tstring = dt.strftime('%Y/%m/%d %H:%M:%S')
                    self.tradingSent.emit(tstring, "매도", result['data']['order_qty'])
                    wait_flag = False

                if wait_flag == False:
                    current_price = pybithumb.get_current_price(self.ticker)
                    if (current_price > target_price) and (current_price > ma5):
                        desc = buy_crypto_currency(self.bithumb, self.ticker)
                        result = self.bithumb.get_order_completed(desc)
                        timestamp = result['data']['order_date']
                        dt = datetime.datetime.fromtimestamp( int(int(timestamp)/1000000) )
                        tstring = dt.strftime('%Y/%m/%d %H:%M:%S')
                        self.tradingSent.emit(tstring, "매수", result['data']['order_qty'])
                        wait_flag = True
            except:
                pass
            time.sleep(1)

    def close(self):
        self.alive = False

form_class = uic.loadUiType("resource/main.ui")[0]

class MainWindow(QMainWindow, form_class):
    def __init__(self):
        super().__init__()
        self.setupUi(self)
        self.ticker = "BTC"
        self.balance = None
        self.b = None
        self.button.clicked.connect(self.clickBtn)

        with open("빗썸.txt") as f:
            lines = f.readlines()
            apikey = lines[0].strip()
            seckey = lines[1].strip()
            self.apiKey.setText(apikey)
            self.secKey.setText(seckey)

    def clickBtn(self):
        try:
            if self.button.text() == "매매시작":
                apiKey = self.apiKey.text()
                secKey = self.secKey.text()
                if len(apiKey) != 32 or len(secKey) != 32:
                    self.textEdit.append("KEY가 올바르지 않습니다.")
                    return
                else:
                    self.b = Bithumb(apiKey, secKey)
                    balance = self.b.get_balance(self.ticker)
                    if balance == None:
                        self.textEdit.append("KEY가 올바르지 않습니다")
                        return

                self.button.setText("매매중지")
                self.textEdit.append("----------START----------")
                self.textEdit.append(f"보유 현금 : {balance[2]} 원")
                self.vw = VolatilityWorker(self.ticker, self.b)
                self.vw.tradingSent.connect(self.receiveTradingSignal)
                self.vw.start()
            else:
                self.vw.close()
                self.textEdit.append("----------END----------")
                self.textEdit.append("매매시작")

        except Exception as e:
            # 예외 발생 시 강제 종료 방지
            self.textEdit.append(f"에러 발생: {e}")

    def receiveTradingSignal(self, time, type, amount):
        self.textEdit.append(f"[{time}] {type} : {amount}")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    mw = MainWindow()
    mw.show()
    exit(app.exec_())

