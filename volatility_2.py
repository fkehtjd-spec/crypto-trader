# volatility.py
from decimal import Decimal, ROUND_DOWN, getcontext
import math
import datetime
import pandas as pd
import pybithumb

# 소수 오차 줄이기
getcontext().prec = 28

# 코인별 최소 주문 단위(예시). 필요하면 실제 거래소 공지 기준으로 보정하세요.
LOT_STEP = {
    "BTC": Decimal("0.00001"),
    "ETH": Decimal("0.001"),
    "XRP": Decimal("1"),      # 정수 단위
    # 필요한 티커 추가...
}

# 최소 주문 금액(여유는 buy에서 추가). 필요시 조정
MIN_KRW = Decimal("5000")
FEE_RATE = Decimal("0.0015")          # 0.15% (필요시 실제 수수료로 조정)
SAFETY_BUFFER_KRW = Decimal("1000")

def _floor_to_step(qty: Decimal, step: Decimal) -> Decimal:
    """ step 배수로 내림 """
    return (qty // step) * step


def get_yesterday_ma5(ticker: str) -> float:
    """
    어제까지의 5일 이동평균(종가 기준)을 반환.
    """
    df = pybithumb.get_ohlcv(ticker, interval="day")
    if df is None or len(df) < 6:
        raise RuntimeError("OHLCV 데이터 부족")
    # 종가 5일 이동평균을 1일 시프트(어제 기준)
    ma5_series = df['close'].rolling(window=5).mean().shift(1)
    ma5_yesterday = ma5_series.iloc[-1]
    return float(ma5_yesterday)


def get_target_price(ticker: str, k: float = 0.5) -> float:
    """
    변동성 돌파식: 오늘 시가 + (어제 고가 - 어제 저가) * k
    """
    df = pybithumb.get_ohlcv(ticker, interval="day")
    if df is None or len(df) < 2:
        raise RuntimeError("OHLCV 데이터 부족")
    today_open = df.iloc[-1]['open']
    yesterday_high = df.iloc[-2]['high']
    yesterday_low = df.iloc[-2]['low']
    target = float(today_open + (yesterday_high - yesterday_low) * k)
    return target


def buy_crypto_currency(bithumb, ticker: str):
    try:
        bal = bithumb.get_balance(ticker)
        print("[BUY] balance:", bal)

        krw_avail = Decimal(str(bal[2])) if bal and len(bal) > 2 and bal[2] is not None else Decimal("0")
        if krw_avail < MIN_KRW:
            print("[BUY] KRW too low:", krw_avail)
            return None

        # 1) 최우선 매도호가 기준가
        ob = pybithumb.get_orderbook(ticker)
        best_ask = None
        try:
            best_ask = Decimal(str(ob["asks"][0]["price"])) if ob and ob.get("asks") else None
        except Exception:
            best_ask = None

        # orderbook 실패 시 최근가로 fallback
        price = best_ask or Decimal(str(pybithumb.get_current_price(ticker) or "0"))
        if price <= 0:
            print("[BUY] invalid price:", price)
            return None

        step = LOT_STEP.get(ticker, Decimal("0.00001"))

        # 2) 수수료 + 안전버퍼 반영한 최대 지출 가능 KRW
        #    (보유 KRW - 안전버퍼) 내에서만 주문
        max_spend_krw = krw_avail - SAFETY_BUFFER_KRW
        if max_spend_krw <= 0:
            print("[BUY] not enough after safety buffer:", krw_avail)
            return None

        # 수수료까지 포함한 실지불 단가
        eff_price = price * (Decimal("1") + FEE_RATE)

        # 3) 최대 수량(연속값) → step으로 내림
        raw_unit = max_spend_krw / eff_price
        unit = (raw_unit // step) * step if step >= 1 else raw_unit.quantize(step, rounding=ROUND_DOWN)

        print(f"[BUY] best_ask={price}, eff_price={eff_price}, krw={krw_avail}, "
              f"raw_unit={raw_unit}, step={step}, unit(init)={unit}")

        if unit <= 0:
            print("[BUY] unit <= 0 after step")
            return None

        # 4) 최종 검증: (수량 * eff_price) 가 보유 KRW를 넘지 않도록 step씩 줄임
        #    (호가 변동/체결가 차이로 인한 초과 방지)
        while unit > 0 and (unit * eff_price) > max_spend_krw:
            unit -= step
        # 소수 음수 방지
        if unit <= 0:
            print("[BUY] unit reduced to 0 by safety loop")
            return None

        print(f"[BUY] unit(final)={unit}, cost_est={unit * eff_price} <= {max_spend_krw} (krw_avail - buffer)")

        resp = bithumb.buy_market_order(ticker, float(unit))
        print("[BUY] exchange resp:", resp)

        if not resp:
            return None
        if isinstance(resp, dict):
            status = resp.get("status")
            if status not in (None, "0000"):
                print("[BUY] exchange error status:", status, resp.get("message"))
                return None
            return resp.get("order_id", resp)
        return resp

    except Exception as e:
        print("[BUY][EXC]", e)
        return None


def sell_crypto_currency(bithumb, ticker: str):
    """
    - 보유 코인 수량 확인 → 코인별 단위로 내림 → 시장가 매도
    - 성공 시 order_id 또는 resp 반환, 실패 시 None
    """
    try:
        bal = bithumb.get_balance(ticker)
        print("[SELL] balance:", bal)

        # 통상 0번 인덱스가 코인 가용수량(버전에 따라 다를 수 있으므로 로그로 확인)
        coin_avail = Decimal(str(bal[0])) if bal and len(bal) > 0 and bal[0] is not None else Decimal("0")
        if coin_avail <= 0:
            print("[SELL] no coin to sell")
            return None

        step = LOT_STEP.get(ticker, Decimal("0.0001"))
        unit = (coin_avail // step) * step if step >= 1 else coin_avail.quantize(step, rounding=ROUND_DOWN)
        print(f"[SELL] coin_avail={coin_avail}, step={step}, unit(after floor)={unit}")

        if unit <= 0:
            print("[SELL] unit <= 0 after step")
            return None

        resp = bithumb.sell_market_order(ticker, float(unit))
        print("[SELL] exchange resp:", resp)

        if not resp:
            return None
        if isinstance(resp, dict):
            status = resp.get("status")
            if status not in (None, "0000"):
                print("[SELL] exchange error status:", status)
                return None
            return resp.get("order_id", resp)
        return resp

    except Exception as e:
        print("[SELL][EXC]", e)
        return None
