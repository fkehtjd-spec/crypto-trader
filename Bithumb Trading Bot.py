"""
Bithumb 자동매매 GUI (PyCharm용, 단일파일)
요구사항 반영:
1) 변동성 돌파 전략
2) 역(Inverse) 헤드앤숄더 전략
3) 화면: 가격, 거래량, 차트, 매매시작/중지 버튼
4) 모든 코인 심볼 지원 (사용자가 심볼 입력 가능)
5) 빗썸 API 사용 (ccxt의 bithumb 드라이버 사용). 실제 주문은 API 키 입력 시 활성화됨.
6) PyCharm에서 바로 실행 가능
7) 백테스트 기능 포함
8) 인터페이스 한글화(단, API Key/Secret 필드는 영어로 남김)
9) GUI 배치: 실제 주식차트와 유사하게 메인 차트(상단 가격), 볼륨(중간), 우측/상단에 제어패널 배치

주의: 교육용 샘플입니다. 실계좌 사용 전 충분한 백테스트와 페이퍼 트레이딩을 반드시 수행하세요.

필요 패키지:
 pip install pyqt5 matplotlib pandas numpy ccxt scipy

실행: PyCharm에서 파일을 열어 실행하세요.

"""

import sys
import time
import threading
import math
from datetime import datetime

import ccxt
import numpy as np
import pandas as pd
from scipy.signal import find_peaks

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QWidget, QMainWindow, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QComboBox, QGridLayout, QGroupBox, QSpinBox, QDoubleSpinBox,
    QFileDialog
)
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib.pyplot as plt
from matplotlib import rc
rc('font', family='Malgun Gothic')   # 윈도우 기본 한글 폰트
plt.rcParams['axes.unicode_minus'] = False  # 마이너스 기호 깨짐 방지


# ------------------ 유틸리티 ------------------
MIN_ORDER_QTY = 0.00001  # 최소 주문 단위 (BTC 등 소수점까지)


def fetch_ohlcv(exchange, symbol, timeframe='1h', limit=500):
    ohlcv = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    df = pd.DataFrame(ohlcv, columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    df['datetime'] = pd.to_datetime(df['ts'], unit='ms')
    df = df[['datetime', 'open', 'high', 'low', 'close', 'volume']]
    return df


# ------------------ 전략 ------------------
class VolatilityBreakout:
    def __init__(self, k=0.5):
        self.k = k

    def generate_signals(self, df):
        df = df.copy().reset_index(drop=True)
        df['prev_high'] = df['high'].shift(1)
        df['prev_low'] = df['low'].shift(1)
        df['prev_close'] = df['close'].shift(1)
        df['target'] = df['prev_close'] + self.k * (df['prev_high'] - df['prev_low'])
        df['signal'] = 0
        df.loc[df['close'] > df['target'], 'signal'] = 1
        df.loc[df['close'] < df['prev_close'], 'signal'] = -1
        return df


class InverseHeadAndShoulders:
    def __init__(self, window=60, prominence=0.01, shoulder_tol=0.2, shoulder_distance_min=3, shoulder_distance_max=30):
        self.window = window
        self.prominence = prominence
        self.shoulder_tol = shoulder_tol
        self.shoulder_distance_min = shoulder_distance_min
        self.shoulder_distance_max = shoulder_distance_max

    def detect(self, df):
        # 최근 window 구간에서 역 H&S 패턴 탐지
        if len(df) < self.window:
            return False, None
        seg = df[['low', 'high']].iloc[-self.window:].reset_index(drop=True)
        lows = seg['low'].values
        # troughs via find_peaks on inverted lows
        inv = -lows
        prom = self.prominence * (lows.max() - lows.min()) if (lows.max() - lows.min()) > 0 else self.prominence
        troughs, props = find_peaks(inv, prominence=prom)
        if len(troughs) < 3:
            return False, None
        # pick candidate head = deepest trough
        trough_vals = lows[troughs]
        head_idx_rel = np.argmin(trough_vals)
        head = troughs[head_idx_rel]
        lefts = [t for t in troughs if t < head]
        rights = [t for t in troughs if t > head]
        if not lefts or not rights:
            return False, None
        left = lefts[-1]
        right = rights[0]
        dl = head - left
        dr = right - head
        if not (self.shoulder_distance_min <= dl <= self.shoulder_distance_max and self.shoulder_distance_min <= dr <= self.shoulder_distance_max):
            return False, None
        left_val = lows[left]
        right_val = lows[right]
        head_val = lows[head]
        if not (head_val < left_val and head_val < right_val):
            return False, None
        if abs(left_val - right_val) / max(left_val, right_val) > self.shoulder_tol:
            return False, None
        # neckline: 지역의 high 최대값 평균
        abs_left = len(df) - self.window + left
        abs_right = len(df) - self.window + right
        left_high = df['high'].iloc[max(0, abs_left - 2):min(len(df), abs_left + 3)].max()
        right_high = df['high'].iloc[max(0, abs_right - 2):min(len(df), abs_right + 3)].max()
        neckline = (left_high + right_high) / 2
        return True, neckline

    def generate_signals(self, df):
        df = df.copy().reset_index(drop=True)
        df['signal'] = 0
        found, neckline = self.detect(df)
        if not found:
            return df
        # 넥라인 돌파 시점에 매수
        tail = df[df['close'] > neckline]
        if not tail.empty:
            idx = tail.index[0]
            df.at[idx, 'signal'] = 1
        return df


# ------------------ 백테스터 ------------------
class Backtester:
    def __init__(self, df, initial_balance=1000000, fee=0.0005, slippage=0.001):
        self.df = df.copy().reset_index(drop=True)
        self.initial_balance = initial_balance
        self.fee = fee
        self.slippage = slippage

    def run(self, signals_df, risk_per_trade=0.01, stop_loss_pct=0.03, take_profit_pct=0.06):
        balance = self.initial_balance
        position = 0.0
        entry_price = 0.0
        trades = []
        equity = []
        for i, row in signals_df.iterrows():
            price = row['close']
            sig = row.get('signal', 0)
            equity.append(balance + position * price)
            if sig == 1 and position == 0:
                # 포지션 사이징: risk-based
                stop_price = price * (1 - stop_loss_pct)
                risk_amount = balance * risk_per_trade
                qty = risk_amount / (price - stop_price) if price > stop_price else 0
                qty = max(qty, MIN_ORDER_QTY)
                cost = qty * price
                fee_cost = cost * self.fee
                balance -= cost + fee_cost
                position = qty
                entry_price = price
                trades.append({'type': 'buy', 'time': row['datetime'], 'price': price, 'qty': qty})
            elif position > 0:
                # 체크 SL/TP
                if price <= entry_price * (1 - stop_loss_pct):
                    proceeds = position * price
                    fee_cost = proceeds * self.fee
                    balance += proceeds - fee_cost
                    trades.append({'type': 'sell_sl', 'time': row['datetime'], 'price': price, 'qty': position})
                    position = 0.0
                elif price >= entry_price * (1 + take_profit_pct):
                    proceeds = position * price
                    fee_cost = proceeds * self.fee
                    balance += proceeds - fee_cost
                    trades.append({'type': 'sell_tp', 'time': row['datetime'], 'price': price, 'qty': position})
                    position = 0.0
                elif row.get('signal', 0) == -1:
                    proceeds = position * price
                    fee_cost = proceeds * self.fee
                    balance += proceeds - fee_cost
                    trades.append({'type': 'sell_signal', 'time': row['datetime'], 'price': price, 'qty': position})
                    position = 0.0
        final_equity = balance + position * self.df['close'].iloc[-1]
        equity_df = pd.DataFrame({'datetime': self.df['datetime'].iloc[:len(equity)], 'equity': equity})
        return {'final_equity': final_equity, 'trades': trades, 'equity_df': equity_df}


# ------------------ GUI ------------------
class TradingGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('자동매매 프로그램 - 빗썸 (샘플)')
        self.resize(1200, 800)

        # 상단: 제어 패널 (왼쪽), 실시간 정보 (오른쪽)
        control_box = QGroupBox('제어 패널')
        control_layout = QGridLayout()

        control_layout.addWidget(QLabel('거래소 (고정: bithumb)'), 0, 0)
        self.exchange_label = QLabel('bithumb')
        control_layout.addWidget(self.exchange_label, 0, 1)

        control_layout.addWidget(QLabel('API Key (English)'), 1, 0)
        self.api_key_input = QLineEdit()
        control_layout.addWidget(self.api_key_input, 1, 1)
        control_layout.addWidget(QLabel('API Secret (English)'), 2, 0)
        self.api_secret_input = QLineEdit()
        control_layout.addWidget(self.api_secret_input, 2, 1)

        control_layout.addWidget(QLabel('심볼 (예: BTC/KRW)'), 3, 0)
        self.symbol_input = QLineEdit('BTC/KRW')
        control_layout.addWidget(self.symbol_input, 3, 1)

        control_layout.addWidget(QLabel('타임프레임'), 4, 0)
        self.tf_combo = QComboBox()
        self.tf_combo.addItems(['1m', '5m', '15m', '30m', '1h', '4h', '1d'])
        control_layout.addWidget(self.tf_combo, 4, 1)

        control_layout.addWidget(QLabel('전략 선택'), 5, 0)
        self.strategy_combo = QComboBox()
        self.strategy_combo.addItems(['변동성 돌파', '역 헤드앤숄더'])
        control_layout.addWidget(self.strategy_combo, 5, 1)

        control_layout.addWidget(QLabel('변동성 k 값'), 6, 0)
        self.k_spin = QDoubleSpinBox(); self.k_spin.setRange(0.0, 2.0); self.k_spin.setSingleStep(0.01); self.k_spin.setValue(0.5)
        control_layout.addWidget(self.k_spin, 6, 1)

        control_layout.addWidget(QLabel('IHS 윈도우'), 7, 0)
        self.ihs_window_spin = QSpinBox(); self.ihs_window_spin.setRange(20, 300); self.ihs_window_spin.setValue(60)
        control_layout.addWidget(self.ihs_window_spin, 7, 1)

        control_layout.addWidget(QLabel('리스크 비율 (%)'), 8, 0)
        self.risk_spin = QDoubleSpinBox(); self.risk_spin.setRange(0.001, 0.5); self.risk_spin.setSingleStep(0.001); self.risk_spin.setValue(0.01)
        control_layout.addWidget(self.risk_spin, 8, 1)

        control_layout.addWidget(QLabel('스톱로스 (%)'), 9, 0)
        self.sl_spin = QDoubleSpinBox(); self.sl_spin.setRange(0.001, 0.5); self.sl_spin.setSingleStep(0.001); self.sl_spin.setValue(0.03)
        control_layout.addWidget(self.sl_spin, 9, 1)

        control_layout.addWidget(QLabel('테이크프로핏 (%)'), 10, 0)
        self.tp_spin = QDoubleSpinBox(); self.tp_spin.setRange(0.001, 1.0); self.tp_spin.setSingleStep(0.001); self.tp_spin.setValue(0.06)
        control_layout.addWidget(self.tp_spin, 10, 1)

        control_layout.addWidget(QLabel('초기 자본 (KRW)'), 11, 0)
        self.init_balance_spin = QSpinBox(); self.init_balance_spin.setRange(1000, 1000000000); self.init_balance_spin.setValue(1000000)
        control_layout.addWidget(self.init_balance_spin, 11, 1)

        self.fetch_btn = QPushButton('히스토리 불러오기')
        control_layout.addWidget(self.fetch_btn, 12, 0)
        self.backtest_btn = QPushButton('백테스트 실행')
        control_layout.addWidget(self.backtest_btn, 12, 1)
        self.start_btn = QPushButton('매매 시작')
        control_layout.addWidget(self.start_btn, 13, 0)
        self.stop_btn = QPushButton('매매 중지')
        control_layout.addWidget(self.stop_btn, 13, 1)

        control_box.setLayout(control_layout)

        # 실시간 정보
        info_box = QGroupBox('실시간 정보')
        info_layout = QVBoxLayout()
        self.price_label = QLabel('가격: -')
        self.volume_label = QLabel('거래량: -')
        self.status_label = QLabel('상태: 대기 중')
        info_layout.addWidget(self.price_label)
        info_layout.addWidget(self.volume_label)
        info_layout.addWidget(self.status_label)
        info_box.setLayout(info_layout)

        # 메인 차트(가격 위주)와 볼륨 차트
        self.fig = Figure(figsize=(8, 6))
        self.canvas = FigureCanvas(self.fig)
        # 메인 그리드: 2행(가격, 볼륨)
        self.ax_price = self.fig.add_subplot(2, 1, 1)
        self.ax_vol = self.fig.add_subplot(2, 1, 2, sharex=self.ax_price)
        # 레이아웃 간격 조정 (겹치지 않도록)
        self.fig.tight_layout()
        self.fig.subplots_adjust(hspace=0.15)

        # 레이아웃 배치
        left_layout = QVBoxLayout()
        left_layout.addWidget(control_box)
        left_layout.addWidget(info_box)

        main_layout = QHBoxLayout()
        main_layout.addLayout(left_layout, 2)
        main_layout.addWidget(self.canvas, 8)

        central_widget = QWidget()
        central_widget.setLayout(main_layout)
        self.setCentralWidget(central_widget)

        # 내부 변수
        self.exchange = None
        self.df = None
        self.worker_thread = None
        self.live_thread = None
        self.trading = False
        self.last_trades = []

        # 이벤트 연결
        self.fetch_btn.clicked.connect(self.on_fetch_history)
        self.backtest_btn.clicked.connect(self.on_backtest)
        self.start_btn.clicked.connect(self.on_start_trading)
        self.stop_btn.clicked.connect(self.on_stop_trading)

    # ------------------ 연결 및 데이터 ------------------
    def create_exchange(self):
        ex_id = 'bithumb'
        api_key = self.api_key_input.text().strip()
        api_secret = self.api_secret_input.text().strip()
        try:
            if api_key and api_secret:
                exchange = getattr(ccxt, ex_id)({'apiKey': api_key, 'secret': api_secret, 'enableRateLimit': True})
            else:
                exchange = getattr(ccxt, ex_id)({'enableRateLimit': True})
            exchange.load_markets()
            self.exchange = exchange
            self.status_label.setText('상태: 거래소 연결 완료')
        except Exception as e:
            self.status_label.setText('상태: 거래소 연결 실패: ' + str(e))
            raise

    def on_fetch_history(self):
        try:
            self.create_exchange()
            symbol = self.symbol_input.text().strip()
            tf = self.tf_combo.currentText()
            self.df = fetch_ohlcv(self.exchange, symbol, timeframe=tf, limit=1000)
            self.plot_chart(self.df)
            self.status_label.setText('상태: 히스토리 불러오기 완료')
        except Exception as e:
            self.status_label.setText('히스토리 불러오기 실패: ' + str(e))

    # ------------------ 차트 그리기 ------------------
    def plot_chart(self, df, equity_df=None):
        self.ax_price.clear()
        self.ax_vol.clear()
        self.ax_price.plot(df['datetime'], df['close'], linewidth=1)
        self.ax_price.set_title('가격 차트')
        self.ax_price.set_ylabel('가격 (KRW)')
        self.ax_vol.bar(df['datetime'], df['volume'], width=0.02)
        self.ax_vol.set_ylabel('거래량')
        # x축 라벨이 겹치지 않도록
        for label in self.ax_price.get_xticklabels():
            label.set_visible(False)
        self.fig.autofmt_xdate()
        if equity_df is not None:
            # 우측에 작은 에쿼티 플롯을 추가
            ax_eq = self.fig.add_axes([0.7, 0.55, 0.25, 0.25])
            ax_eq.plot(equity_df['datetime'], equity_df['equity'])
            ax_eq.set_title('에쿼티')
            ax_eq.tick_params(axis='x', rotation=30)
        self.canvas.draw()

    # ------------------ 백테스트 ------------------
    def on_backtest(self):
        if self.df is None:
            self.status_label.setText('먼저 히스토리를 불러오세요.')
            return
        strat_name = self.strategy_combo.currentText()
        if strat_name == '변동성 돌파':
            strat = VolatilityBreakout(k=float(self.k_spin.value()))
            signals = strat.generate_signals(self.df)
        else:
            ihs = InverseHeadAndShoulders(window=int(self.ihs_window_spin.value()))
            signals = ihs.generate_signals(self.df)
        bt = Backtester(self.df)
        res = bt.run(signals, risk_per_trade=float(self.risk_spin.value()), stop_loss_pct=float(self.sl_spin.value()), take_profit_pct=float(self.tp_spin.value()))
        metrics = {
            '최종 자산': res['final_equity'],
            '거래 수': len(res['trades'])
        }
        self.plot_chart(self.df, res['equity_df'])
        self.status_label.setText(f"백테스트 완료. 최종자산: {res['final_equity']:.0f}원, 거래수: {len(res['trades'])}")
        self.last_trades = res['trades']

    # ------------------ 라이브/페이퍼 매매 루프 ------------------
    def live_loop(self, paper=True):
        symbol = self.symbol_input.text().strip()
        tf = self.tf_combo.currentText()
        strat_name = self.strategy_combo.currentText()
        while self.trading:
            try:
                df = fetch_ohlcv(self.exchange, symbol, timeframe=tf, limit=200)
                # update UI price/volume
                last = df.iloc[-1]
                price = last['close']
                vol = last['volume']
                # UI 업데이트 (메인 스레드 호출)
                self.price_label.setText(f'가격: {price:.0f}원')
                self.volume_label.setText(f'거래량: {vol:.2f}')
                # 전략 신호
                if strat_name == '변동성 돌파':
                    strat = VolatilityBreakout(k=float(self.k_spin.value()))
                    signals = strat.generate_signals(df)
                else:
                    strat = InverseHeadAndShoulders(window=int(self.ihs_window_spin.value()))
                    signals = strat.generate_signals(df)
                sig = signals['signal'].iloc[-1]
                # 간단한 행동: 매수/매도 출력 혹은 실제 주문
                if sig == 1:
                    # 주문 수량 계산 (간단 예시: 초기 자본의 x%를 사용)
                    budget = float(self.init_balance_spin.value()) * float(self.risk_spin.value())
                    qty = budget / price
                    qty = max(qty, MIN_ORDER_QTY)
                    if paper:
                        print('[페이퍼] 매수 신호:', symbol, price, 'qty=', qty)
                        self.status_label.setText('[페이퍼] 매수 시뮬레이션')
                    else:
                        try:
                            # 실제 주문: 거래소 API 호출 (주의: 거래소별 파라미터 상이)
                            order = self.exchange.create_market_buy_order(symbol, qty)
                            print('주문 결과', order)
                            self.status_label.setText('상태: 실매수 주문 실행')
                        except Exception as e:
                            print('실매수 실패', e)
                            self.status_label.setText('상태: 실매수 실패')
                elif sig == -1:
                    if paper:
                        print('[페이퍼] 매도 신호:', symbol, price)
                        self.status_label.setText('[페이퍼] 매도 시뮬레이션')
                    else:
                        try:
                            base = symbol.split('/')[0]
                            bal = self.exchange.fetch_balance()
                            amt = bal.get(base, {}).get('free', 0)
                            if amt > 0:
                                order = self.exchange.create_market_sell_order(symbol, amt)
                                print('매도 주문 결과', order)
                                self.status_label.setText('상태: 실매도 주문 실행')
                        except Exception as e:
                            print('실매도 실패', e)
                            self.status_label.setText('상태: 실매도 실패')
                # 갱신된 차트 그리기
                self.plot_chart(df)
            except Exception as e:
                print('라이브 루프 오류', e)
                self.status_label.setText('라이브 오류: ' + str(e))
            time.sleep(5)

    def on_start_trading(self):
        try:
            self.create_exchange()
        except Exception:
            return
        # 페이퍼 모드 여부 판단
        api_key = self.api_key_input.text().strip()
        api_secret = self.api_secret_input.text().strip()
        paper = not (api_key and api_secret)
        self.trading = True
        self.live_thread = threading.Thread(target=self.live_loop, args=(paper,), daemon=True)
        self.live_thread.start()
        self.status_label.setText('상태: 매매 시작')

    def on_stop_trading(self):
        self.trading = False
        self.status_label.setText('상태: 매매 중지')


# ------------------ 실행 ------------------
if __name__ == '__main__':
    app = QApplication(sys.argv)
    win = TradingGUI()
    win.show()
    sys.exit(app.exec_())
