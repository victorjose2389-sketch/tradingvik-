"""
Estrategias optimizadas para Binarias Forex en PocketOption.
Operan en M5 con expiracion de 5 minutos.
Cada estrategia genera una senal CALL/PUT con score de confianza (0-100).
"""

from typing import Optional
import math
import time as _time


def _rsi(closes: list[float], period: int = 14) -> list[float]:
    rsi = [50.0] * len(closes)
    if len(closes) <= period:
        return rsi
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    avg_g = gains / period
    avg_l = losses / period
    rsi[period] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0)) / period
        rsi[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return rsi


def _ema(closes: list[float], period: int) -> list[float]:
    if len(closes) < period:
        return closes[:]
    ema = [0.0] * len(closes)
    k = 2.0 / (period + 1)
    v = sum(closes[:period]) / period
    for i in range(period - 1):
        ema[i] = 0.0
    ema[period - 1] = v
    for i in range(period, len(closes)):
        v = (closes[i] - v) * k + v
        ema[i] = v
    return ema


def _sma(closes: list[float], period: int) -> list[float]:
    s = []
    for i in range(len(closes)):
        if i < period - 1:
            s.append(0.0)
        else:
            s.append(sum(closes[i - period + 1: i + 1]) / period)
    return s


def _std(closes: list[float], period: int) -> float:
    if len(closes) < period:
        return 0.0
    s = closes[-period:]
    m = sum(s) / period
    return math.sqrt(sum((x - m) ** 2 for x in s) / period)


def _atr(klines: list[dict], period: int = 14) -> float:
    if len(klines) < period + 1:
        return 0.0
    trs = []
    for i in range(1, len(klines)):
        h = klines[i]["high"]
        l = klines[i]["low"]
        pc = klines[i - 1]["close"]
        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(tr)
    return sum(trs[-period:]) / period


def _adx(klines: list[dict], period: int = 14) -> float:
    if len(klines) < period * 2:
        return 0.0
    plus_dm = []
    minus_dm = []
    trs = []
    for i in range(1, len(klines)):
        h, l = klines[i]["high"], klines[i]["low"]
        ph, pl = klines[i-1]["high"], klines[i-1]["low"]
        pc = klines[i-1]["close"]
        up = h - ph
        down = pl - l
        plus_dm.append(up if up > down and up > 0 else 0)
        minus_dm.append(down if down > up and down > 0 else 0)
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if len(trs) < period:
        return 0.0
    atr = sum(trs[:period]) / period
    plus_di = sum(plus_dm[:period]) / period
    minus_di = sum(minus_dm[:period]) / period
    for i in range(period, len(trs)):
        atr = (atr * (period - 1) + trs[i]) / period
        plus_di = (plus_di * (period - 1) + plus_dm[i]) / period
        minus_di = (minus_di * (period - 1) + minus_dm[i]) / period
    if atr == 0:
        return 0.0
    plus_di_pct = (plus_di / atr) * 100
    minus_di_pct = (minus_di / atr) * 100
    di_sum = plus_di_pct + minus_di_pct
    if di_sum == 0:
        return 0.0
    dx = abs(plus_di_pct - minus_di_pct) / di_sum * 100
    return dx


def _bollinger(closes: list[float], period: int = 20, std_mult: float = 2.0):
    if len(closes) < period:
        return None, None, None
    s = closes[-period:]
    mid = sum(s) / period
    std = math.sqrt(sum((x - mid) ** 2 for x in s) / period)
    return mid - std_mult * std, mid, mid + std_mult * std


def _pinbar(k: dict) -> int:
    body = abs(k["close"] - k["open"])
    low_w = min(k["close"], k["open"]) - k["low"]
    high_w = k["high"] - max(k["close"], k["open"])
    rng = k["high"] - k["low"]
    if rng == 0:
        return 0
    if low_w >= rng * 0.60 and body < rng * 0.30:
        return 1
    if high_w >= rng * 0.60 and body < rng * 0.30:
        return -1
    return 0


def _engulf(c: dict, p: dict) -> int:
    if p["close"] < p["open"] and c["close"] > c["open"] and c["close"] >= p["open"] and c["open"] <= p["close"]:
        return 1
    if p["close"] > p["open"] and c["close"] < c["open"] and c["close"] <= p["open"] and c["open"] >= p["close"]:
        return -1
    return 0


def _trend_strength(closes: list[float], period: int = 20) -> float:
    if len(closes) < period:
        return 0.0
    recent = closes[-period:]
    up = sum(1 for i in range(1, len(recent)) if recent[i] > recent[i-1])
    return (up / (period - 1)) * 2 - 1


def _support_resistance(klines: list[dict], lookback: int = 50):
    if len(klines) < lookback:
        return [], []
    highs = [k["high"] for k in klines[-lookback:]]
    lows = [k["low"] for k in klines[-lookback:]]
    supports = sorted(set([round(l, 5) for l in lows if lows.count(l) >= 2]))[:5]
    resistances = sorted(set([round(h, 5) for h in highs if highs.count(h) >= 2]))[-5:]
    return supports, resistances


def _session_info():
    """Retorna la sesion actual y si es horario pico."""
    import datetime
    now = datetime.datetime.utcnow()
    hour = now.hour
    if 13 <= hour <= 17:
        return "London-NY Overlap", True
    elif 8 <= hour < 17:
        return "London", True
    elif 13 <= hour <= 22:
        return "New York", True
    elif 0 <= hour < 9:
        return "Asian", False
    else:
        return "Off-hours", False


STRATEGIES = {}


def _reg(nombre: str, desc: str, min_klines: int = 30):
    def dec(fn):
        STRATEGIES[fn.__name__] = {"name": nombre, "desc": desc, "calc": fn, "min_klines": min_klines}
        return fn
    return dec


def _score_signal(confirms: list[bool], weights: list[int]) -> int:
    """Calcula score de confianza sumando pesos de confirmaciones verdaderas."""
    return sum(w for c, w in zip(confirms, weights) if c)


@_reg("RSI Reversal", "RSI toca zona extrema + reversal + tendencia", 30)
def rsi_reversal(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 30:
        return None
    closes = [k["close"] for k in klines]
    c, p = klines[-1], klines[-2]
    rsi = _rsi(closes, 14)
    rsi_now = rsi[-1]
    rsi_prev = rsi[-2]
    trend = _trend_strength(closes, 20)
    e21 = _ema(closes, 21)
    atr = _atr(klines, 14)
    avg_vol = sum(k["volume"] for k in klines[-20:]) / 20

    body = abs(c["close"] - c["open"])
    strong_body = body > atr * 0.3 if atr > 0 else False
    vol_ok = c["volume"] > avg_vol * 0.8

    score = 0
    direction = None

    # CALL: RSI salta de <=30 hacia arriba + precio arriba de EMA21
    if rsi_prev <= 32 and rsi_now > 32 and c["close"] > c["open"]:
        direction = "buy"
        score = _score_signal(
            [rsi_prev <= 30, rsi_now > 35, c["close"] > e21[-1], trend > 0, strong_body, vol_ok,
             c["close"] > c["open"], _engulf(c, p) == 1 or _pinbar(c) == 1],
            [20, 15, 15, 10, 10, 10, 5, 15]
        )

    # PUT: RSI salta de >=70 hacia abajo + precio abajo de EMA21
    elif rsi_prev >= 68 and rsi_now < 68 and c["close"] < c["open"]:
        direction = "sell"
        score = _score_signal(
            [rsi_prev >= 70, rsi_now < 65, c["close"] < e21[-1], trend < 0, strong_body, vol_ok,
             c["close"] < c["open"], _engulf(c, p) == -1 or _pinbar(c) == -1],
            [20, 15, 15, 10, 10, 10, 5, 15]
        )

    if direction and score >= 55:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("EMA Ribbon", "Triple EMA 8/21/55 alineada + RSI confirmacion", 60)
def ema_ribbon(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 60:
        return None
    closes = [k["close"] for k in klines]
    c, p = klines[-1], klines[-2]
    e8 = _ema(closes, 8)
    e21 = _ema(closes, 21)
    e55 = _ema(closes, 55)
    rsi = _rsi(closes, 14)[-1]
    atr = _atr(klines, 14)
    avg_vol = sum(k["volume"] for k in klines[-20:]) / 20

    if e8[-1] == 0 or e21[-1] == 0 or e55[-1] == 0:
        return None

    bull_aligned = e8[-1] > e21[-1] > e55[-1]
    bear_aligned = e8[-1] < e21[-1] < e55[-1]
    vol_ok = c["volume"] > avg_vol * 1.0
    body = abs(c["close"] - c["open"])
    strong_body = body > atr * 0.3 if atr > 0 else False

    direction = None
    score = 0

    if bull_aligned and c["close"] > e21[-1] and p["close"] <= e21[-2] and rsi > 45 and rsi < 72:
        direction = "buy"
        score = _score_signal(
            [bull_aligned, c["close"] > e8[-1], rsi > 50, rsi < 70, strong_body, vol_ok,
             _pinbar(c) == 1, c["close"] > c["open"]],
            [20, 10, 10, 5, 15, 10, 15, 15]
        )

    elif bear_aligned and c["close"] < e21[-1] and p["close"] >= e21[-2] and rsi < 55 and rsi > 28:
        direction = "sell"
        score = _score_signal(
            [bear_aligned, c["close"] < e8[-1], rsi < 50, rsi > 30, strong_body, vol_ok,
             _pinbar(c) == -1, c["close"] < c["open"]],
            [20, 10, 10, 5, 15, 10, 15, 15]
        )

    if direction and score >= 55:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("Volume Spike BB", "Volumen 1.5x + Bollinger Band touch + reversal", 35)
def volume_spike_bb(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 35:
        return None
    closes = [k["close"] for k in klines]
    c = klines[-1]
    rsi = _rsi(closes, 14)[-1]
    avg_vol = sum(k["volume"] for k in klines[-20:]) / 20
    vol_ratio = c["volume"] / avg_vol if avg_vol > 0 else 0
    lower, mid, upper = _bollinger(closes, 20, 2.0)

    if lower is None:
        return None

    direction = None
    score = 0

    # CALL: price toca lower BB + volumen spike + RSI < 40
    if c["low"] <= lower and c["close"] > lower and c["close"] > c["open"] and rsi < 40:
        direction = "buy"
        score = _score_signal(
            [c["low"] <= lower, vol_ratio > 1.5, rsi < 35, c["close"] > c["open"],
             abs(c["close"] - c["open"]) > (upper - lower) * 0.1, _pinbar(c) == 1],
            [20, 15, 15, 10, 10, 20]
        )

    # PUT: price toca upper BB + volumen spike + RSI > 60
    elif c["high"] >= upper and c["close"] < upper and c["close"] < c["open"] and rsi > 60:
        direction = "sell"
        score = _score_signal(
            [c["high"] >= upper, vol_ratio > 1.5, rsi > 65, c["close"] < c["open"],
             abs(c["close"] - c["open"]) > (upper - lower) * 0.1, _pinbar(c) == -1],
            [20, 15, 15, 10, 10, 20]
        )

    if direction and score >= 50:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("Engulfing S/R", "Patron engulfing en soporte/resistencia + volumen", 50)
def engulfing_sr(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 50:
        return None
    closes = [k["close"] for k in klines]
    c, p = klines[-1], klines[-2]
    rsi = _rsi(closes, 14)[-1]
    atr = _atr(klines, 14)
    avg_vol = sum(k["volume"] for k in klines[-20:]) / 20
    supports, resistances = _support_resistance(klines, 50)

    eng = _engulf(c, p)
    direction = None
    score = 0

    near_support = any(abs(c["close"] - s) < atr * 0.5 for s in supports) if supports and atr > 0 else False
    near_resistance = any(abs(c["close"] - r) < atr * 0.5 for r in resistances) if resistances and atr > 0 else False
    vol_ok = c["volume"] > avg_vol * 1.0

    if eng == 1 and near_support and rsi < 50:
        direction = "buy"
        score = _score_signal(
            [eng == 1, near_support, rsi < 45, vol_ok, c["close"] > c["open"],
             abs(c["close"] - c["open"]) > atr * 0.3 if atr > 0 else False],
            [20, 20, 10, 15, 10, 15]
        )

    elif eng == -1 and near_resistance and rsi > 50:
        direction = "sell"
        score = _score_signal(
            [eng == -1, near_resistance, rsi > 55, vol_ok, c["close"] < c["open"],
             abs(c["close"] - c["open"]) > atr * 0.3 if atr > 0 else False],
            [20, 20, 10, 15, 10, 15]
        )

    if direction and score >= 55:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("MACD Divergence", "Divergencia MACD + OBV + volumen confirmacion", 40)
def macd_divergence(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 40:
        return None
    closes = [k["close"] for k in klines]
    c = klines[-1]
    e12 = _ema(closes, 12)
    e26 = _ema(closes, 26)
    macd_line = [e12[i] - e26[i] for i in range(len(closes))]
    sig_line = _ema(macd_line, 9)
    rsi = _rsi(closes, 14)[-1]
    atr = _atr(klines, 14)
    avg_vol = sum(k["volume"] for k in klines[-20:]) / 20

    if len(sig_line) < 5:
        return None

    cross_up = macd_line[-2] <= sig_line[-2] and macd_line[-1] > sig_line[-1]
    cross_down = macd_line[-2] >= sig_line[-2] and macd_line[-1] < sig_line[-1]
    hist = macd_line[-1] - sig_line[-1]
    hist_prev = macd_line[-2] - sig_line[-2]

    direction = None
    score = 0

    if cross_up and hist > 0 and hist_prev <= 0 and rsi < 65:
        direction = "buy"
        score = _score_signal(
            [cross_up, rsi > 35, rsi < 60, c["close"] > c["open"],
             c["volume"] > avg_vol * 1.0, abs(c["close"] - c["open"]) > atr * 0.2 if atr > 0 else False],
            [20, 10, 10, 10, 15, 10]
        )

    elif cross_down and hist < 0 and hist_prev >= 0 and rsi > 35:
        direction = "sell"
        score = _score_signal(
            [cross_down, rsi < 65, rsi > 40, c["close"] < c["open"],
             c["volume"] > avg_vol * 1.0, abs(c["close"] - c["open"]) > atr * 0.2 if atr > 0 else False],
            [20, 10, 10, 10, 15, 10]
        )

    if direction and score >= 50:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("Momentum Scalp", "EMA bounce + RSI + volumen fuerte + body ratio", 35)
def momentum_scalp(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 35:
        return None
    closes = [k["close"] for k in klines]
    c, p = klines[-1], klines[-2]
    e9 = _ema(closes, 9)
    e21 = _ema(closes, 21)
    rsi = _rsi(closes, 14)[-1]
    avg_v = sum(k["volume"] for k in klines[-20:]) / 20
    atr = _atr(klines, 14)

    if atr == 0 or avg_v == 0 or e9[-1] == 0 or e21[-1] == 0:
        return None

    body = abs(c["close"] - c["open"])
    body_ratio = body / atr if atr > 0 else 0
    strong_volume = c["volume"] > avg_v * 1.5

    direction = None
    score = 0

    if (e9[-1] > e21[-1] and p["close"] <= e9[-2] and c["close"] > e9[-1]
            and rsi > 40 and rsi < 70 and strong_volume and body_ratio > 0.3):
        direction = "buy"
        score = _score_signal(
            [e9[-1] > e21[-1], c["close"] > e9[-1], rsi > 45, rsi < 65,
             strong_volume, body_ratio > 0.4, c["close"] > c["open"], _pinbar(c) == 1],
            [15, 10, 10, 5, 15, 15, 10, 10]
        )

    elif (e9[-1] < e21[-1] and p["close"] >= e9[-2] and c["close"] < e9[-1]
          and rsi < 60 and rsi > 30 and strong_volume and body_ratio > 0.3):
        direction = "sell"
        score = _score_signal(
            [e9[-1] < e21[-1], c["close"] < e9[-1], rsi < 55, rsi > 35,
             strong_volume, body_ratio > 0.4, c["close"] < c["open"], _pinbar(c) == -1],
            [15, 10, 10, 5, 15, 15, 10, 10]
        )

    if direction and score >= 55:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("Breakout Volume", "Ruptura de rango con volumen extremo", 35)
def breakout_volume(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 35:
        return None
    closes = [k["close"] for k in klines]
    c = klines[-1]
    rsi = _rsi(closes, 14)[-1]
    atr = _atr(klines, 14)

    lookback = min(20, len(klines) - 1)
    range_high = max(k["high"] for k in klines[-lookback - 1:-1])
    range_low = min(k["low"] for k in klines[-lookback - 1:-1])

    avg_vol = sum(k["volume"] for k in klines[-20:]) / 20
    vol_ratio = c["volume"] / avg_vol if avg_vol > 0 else 0

    breakout_up = c["close"] > range_high and c["close"] > c["open"]
    breakout_down = c["close"] < range_low and c["close"] < c["open"]

    body = abs(c["close"] - c["open"])
    body_strong = body > atr * 0.5 if atr > 0 else False

    direction = None
    score = 0

    if breakout_up and vol_ratio > 2.0 and rsi > 45 and rsi < 75 and body_strong:
        direction = "buy"
        score = _score_signal(
            [breakout_up, vol_ratio > 2.0, vol_ratio > 3.0, rsi > 50, rsi < 70,
             body_strong, c["close"] > c["open"]],
            [20, 15, 10, 10, 5, 15, 10]
        )

    elif breakout_down and vol_ratio > 2.0 and rsi < 55 and rsi > 25 and body_strong:
        direction = "sell"
        score = _score_signal(
            [breakout_down, vol_ratio > 2.0, vol_ratio > 3.0, rsi < 50, rsi > 30,
             body_strong, c["close"] < c["open"]],
            [20, 15, 10, 10, 5, 15, 10]
        )

    if direction and score >= 55:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("Liquidity Sweep", "Barrido de liquidez + wick rejection", 30)
def liquidity_sweep(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 30:
        return None
    closes = [k["close"] for k in klines]
    c = klines[-1]
    rsi = _rsi(closes, 14)[-1]
    atr = _atr(klines, 14)

    lookback = min(15, len(klines) - 1)
    h15 = max(k["high"] for k in klines[-lookback - 1:-1])
    l15 = min(k["low"] for k in klines[-lookback - 1:-1])

    avg_vol = sum(k["volume"] for k in klines[-20:]) / 20

    if atr == 0:
        return None

    sweep_high = c["high"] > h15 and c["close"] < c["open"] and (c["high"] - c["close"]) > atr * 0.5
    sweep_low = c["low"] < l15 and c["close"] > c["open"] and (c["close"] - c["low"]) > atr * 0.5

    confirmation = abs(c["close"] - c["open"]) > atr * 0.3

    direction = None
    score = 0

    if sweep_low and rsi < 45 and confirmation and c["volume"] > avg_vol * 1.2:
        direction = "buy"
        score = _score_signal(
            [sweep_low, rsi < 40, confirmation, c["volume"] > avg_vol * 1.5,
             c["close"] > c["open"], _pinbar(c) == 1],
            [25, 15, 15, 15, 10, 10]
        )

    elif sweep_high and rsi > 55 and confirmation and c["volume"] > avg_vol * 1.2:
        direction = "sell"
        score = _score_signal(
            [sweep_high, rsi > 60, confirmation, c["volume"] > avg_vol * 1.5,
             c["close"] < c["open"], _pinbar(c) == -1],
            [25, 15, 15, 15, 10, 10]
        )

    if direction and score >= 55:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("Trend Rider", "Tendencia fuerte + pullback EMA + volumen surge", 60)
def trend_rider(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 60:
        return None
    closes = [k["close"] for k in klines]
    c, p = klines[-1], klines[-2]
    e8 = _ema(closes, 8)
    e21 = _ema(closes, 21)
    e50 = _ema(closes, 50)
    rsi = _rsi(closes, 14)[-1]
    atr = _atr(klines, 14)
    avg_vol = sum(k["volume"] for k in klines[-30:]) / 30
    adx = _adx(klines, 14)

    if e8[-1] == 0 or e21[-1] == 0 or e50[-1] == 0 or atr == 0:
        return None

    strong_bull = e8[-1] > e21[-1] > e50[-1] and (e8[-1] - e50[-1]) / e50[-1] > 0.008
    strong_bear = e8[-1] < e21[-1] < e50[-1] and (e50[-1] - e8[-1]) / e50[-1] > 0.008

    pullback_buy = (c["close"] > e21[-1] and p["close"] <= e21[-2] and
                    c["close"] > c["open"])
    pullback_sell = (c["close"] < e21[-1] and p["close"] >= e21[-2] and
                     c["close"] < c["open"])

    vol_surge = c["volume"] > avg_vol * 1.8
    big_body = abs(c["close"] - c["open"]) > atr * 0.5

    direction = None
    score = 0

    if strong_bull and pullback_buy and rsi > 40 and rsi < 70 and vol_surge and big_body:
        direction = "buy"
        score = _score_signal(
            [strong_bull, pullback_buy, rsi > 45, rsi < 65, vol_surge, big_body,
             adx > 20, c["close"] > c["open"]],
            [20, 15, 10, 5, 15, 15, 10, 10]
        )

    elif strong_bear and pullback_sell and rsi < 60 and rsi > 30 and vol_surge and big_body:
        direction = "sell"
        score = _score_signal(
            [strong_bear, pullback_sell, rsi < 55, rsi > 35, vol_surge, big_body,
             adx > 20, c["close"] < c["open"]],
            [20, 15, 10, 5, 15, 15, 10, 10]
        )

    if direction and score >= 60:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None


@_reg("Volatility Squeeze", "Compresion ATR + explosion de volumen", 45)
def volatility_squeeze(klines: list[dict]) -> Optional[dict]:
    if len(klines) < 45:
        return None
    closes = [k["close"] for k in klines]
    c = klines[-1]
    rsi = _rsi(closes, 14)[-1]

    atr_now = _atr(klines, 7)
    atr_long = _atr(klines, 20)
    if atr_now == 0 or atr_long == 0:
        return None

    compression = atr_now < atr_long * 0.65

    avg_vol = sum(k["volume"] for k in klines[-20:]) / 20
    vol_explosion = c["volume"] > avg_vol * 2.5

    body = abs(c["close"] - c["open"])
    range_val = c["high"] - c["low"]
    if range_val == 0:
        return None
    body_ratio = body / range_val

    bullish_break = c["close"] > c["open"] and body_ratio > 0.65
    bearish_break = c["close"] < c["open"] and body_ratio > 0.65

    direction = None
    score = 0

    if compression and vol_explosion and bullish_break and rsi > 50 and rsi < 75:
        direction = "buy"
        score = _score_signal(
            [compression, vol_explosion, bullish_break, rsi > 55, rsi < 70,
             body_ratio > 0.7, c["close"] > c["open"]],
            [20, 20, 15, 10, 5, 10, 10]
        )

    elif compression and vol_explosion and bearish_break and rsi < 50 and rsi > 25:
        direction = "sell"
        score = _score_signal(
            [compression, vol_explosion, bearish_break, rsi < 45, rsi > 30,
             body_ratio > 0.7, c["close"] < c["open"]],
            [20, 20, 15, 10, 5, 10, 10]
        )

    if direction and score >= 55:
        return {"direction": direction, "score": min(score, 100), "expiry": 5}
    return None
