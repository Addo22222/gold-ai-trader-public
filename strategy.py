"""Rule-based multi-timeframe market analysis.

BOS, CHOCH, liquidity, FVG and order-block checks are OHLC approximations,
not a guarantee of institutional order-flow data or future price direction.
"""


def candle_values(candles, key):
    return [float(c[key]) for c in candles]


def ema(values, period):
    if len(values) < period:
        return None
    multiplier = 2 / (period + 1)
    result = sum(values[:period]) / period
    for value in values[period:]:
        result = value * multiplier + result * (1 - multiplier)
    return result


def calculate_atr(candles, period=14):
    if len(candles) < period + 1:
        return None
    ranges = []
    for i in range(1, len(candles)):
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        previous_close = float(candles[i - 1]["close"])
        ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
    return sum(ranges[-period:]) / period


def trend_analysis(candles):
    closes = candle_values(candles, "close")
    e20, e50 = ema(closes, 20), ema(closes, 50)
    if e20 is None or e50 is None:
        return {"trend": "NEUTRAL", "score": 0}
    if e20 > e50 and closes[-1] > e20:
        return {"trend": "BULLISH", "score": 2}
    if e20 < e50 and closes[-1] < e20:
        return {"trend": "BEARISH", "score": 2}
    return {"trend": "NEUTRAL", "score": 0}


def _ohlc(candle):
    return tuple(float(candle[k]) for k in ("open", "high", "low", "close"))


def _market_structure(candles, direction):
    """Approximate recent sweep, BOS/CHOCH and FVG from completed candles."""
    if len(candles) < 20:
        return {}
    last = candles[-1]
    prior = candles[-11:-1]
    recent_high = max(float(c["high"]) for c in prior)
    recent_low = min(float(c["low"]) for c in prior)
    op, high, low, close = _ohlc(last)

    bullish_sweep = low < recent_low and close > recent_low
    bearish_sweep = high > recent_high and close < recent_high
    bullish_bos = close > recent_high
    bearish_bos = close < recent_low

    prev_close = float(candles[-2]["close"])
    short_high = max(float(c["high"]) for c in candles[-6:-1])
    short_low = min(float(c["low"]) for c in candles[-6:-1])
    bullish_choch = close > short_high and prev_close <= short_high
    bearish_choch = close < short_low and prev_close >= short_low

    c1, c3 = candles[-3], candles[-1]
    bullish_fvg = float(c1["high"]) < float(c3["low"])
    bearish_fvg = float(c1["low"]) > float(c3["high"])

    bullish_ob = False
    bearish_ob = False
    for index in range(len(candles) - 2, max(-1, len(candles) - 7), -1):
        candidate = candles[index]
        cop, ch, cl, cc = _ohlc(candidate)
        if direction == "BULLISH" and cc < cop and close > ch:
            bullish_ob = True
            break
        if direction == "BEARISH" and cc > cop and close < cl:
            bearish_ob = True
            break

    if direction == "BULLISH":
        return {
            "sweep": bullish_sweep, "bos": bullish_bos,
            "choch": bullish_choch, "fvg": bullish_fvg, "ob": bullish_ob,
        }
    return {
        "sweep": bearish_sweep, "bos": bearish_bos,
        "choch": bearish_choch, "fvg": bearish_fvg, "ob": bearish_ob,
    }


def build_signal(symbol, higher_direction, m15, m5, trend4=None, trend1=None):
    if len(m15) < 60 or len(m5) < 60:
        return None

    # The 4H must provide a clear direction. 1H and 15M may be neutral
    # during a pullback, but they must not actively oppose the 4H direction.
    if higher_direction not in ("BULLISH", "BEARISH"):
        return None
    if trend4 and trend4 != higher_direction:
        return None
    if trend1 and trend1 not in (higher_direction, "NEUTRAL"):
        return None

    m15_trend = trend_analysis(m15)["trend"]
    if m15_trend not in (higher_direction, "NEUTRAL"):
        return None

    # The GitHub scanner runs hourly to stay within the data provider's
    # request allowance. Check the most recent 12 closed 5M candles so a
    # valid trigger earlier in that hour is not automatically missed.
    first_index = max(59, len(m5) - 12)
    for end_index in range(len(m5) - 1, first_index - 1, -1):
        recent_m5 = m5[:end_index + 1]
        atr = calculate_atr(recent_m5)
        if atr is None or atr <= 0:
            continue

        op, high, low, entry = _ohlc(recent_m5[-1])
        candle_range = high - low
        if candle_range <= 0 or candle_range > 2.0 * atr:
            continue

        body = abs(entry - op)
        close_position = (entry - low) / candle_range
        bullish_candle = entry > op and close_position >= 0.70 and body >= 0.25 * atr
        bearish_candle = entry < op and close_position <= 0.30 and body >= 0.25 * atr

        structure = _market_structure(recent_m5, higher_direction)
        if not structure:
            continue

        structural = (
            structure["sweep"] or structure["bos"]
            or structure["choch"] or structure["fvg"]
        )

        if higher_direction == "BULLISH":
            candle_ok = bullish_candle
            if not candle_ok or not structural:
                continue
            stop = min(float(c["low"]) for c in recent_m5[-6:-1])
            risk = entry - stop
            direction = "BUY"
        else:
            candle_ok = bearish_candle
            if not candle_ok or not structural:
                continue
            stop = max(float(c["high"]) for c in recent_m5[-6:-1])
            risk = stop - entry
            direction = "SELL"

        if risk <= 0 or risk < 0.5 * atr or risk > 2.5 * atr:
            continue

        score = 2
        reasons = ["4H directional trend bias"]
        if trend1 == higher_direction:
            score += 1
            reasons.append("1H trend confirms 4H direction")
        elif trend1 == "NEUTRAL":
            reasons.append("1H is neutral; no opposing trend")
        if m15_trend == higher_direction:
            score += 1
            reasons.append("15M trend confirms direction")
        else:
            reasons.append("15M is neutral; pullback allowed")

        if structure["sweep"]:
            score += 2
            reasons.append("5M liquidity sweep and reclaim")
        if structure["bos"]:
            score += 2
            reasons.append("5M break of structure (BOS)")
        if structure["choch"]:
            score += 1
            reasons.append("5M change of character (CHOCH) approximation")
        if structure["fvg"]:
            score += 1
            reasons.append("5M fair value gap (FVG) approximation")
        if structure["ob"]:
            score += 1
            reasons.append("Recent order-block proxy")
        if candle_ok:
            score += 1
            reasons.append("5M directional candle confirmation")
        score += 1
        reasons.append("ATR-based stop distance passed")

        score = min(score, 10)
        if score < 5:
            continue

        if direction == "BUY":
            tp1, tp2, tp3 = entry + risk, entry + 2 * risk, entry + 3 * risk
        else:
            tp1, tp2, tp3 = entry - risk, entry - 2 * risk, entry - 3 * risk

        return {
            "symbol": symbol, "direction": direction,
            "entry": entry, "stop": stop,
            "tp1": tp1, "tp2": tp2, "tp3": tp3,
            "rr_tp2": 2.0, "score": score,
            "structure_strength": sum(bool(v) for v in structure.values()),
            "reasons": reasons,
        }

    return None
