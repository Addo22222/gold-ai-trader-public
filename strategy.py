
def ema(values, period):
    if len(values) < period:
        return None

    multiplier = 2 / (period + 1)
    result = sum(values[:period]) / period

    for value in values[period:]:
        result = value * multiplier + result * (1 - multiplier)

    return result


def candle_values(candles, key):
    return [float(c[key]) for c in candles]


def calculate_atr(candles, period=14):
    if len(candles) < period + 1:
        return None

    true_ranges = []

    for i in range(1, len(candles)):
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        previous_close = float(candles[i - 1]["close"])

        true_range = max(
            high - low,
            abs(high - previous_close),
            abs(low - previous_close)
        )

        true_ranges.append(true_range)

    return sum(true_ranges[-period:]) / period


def trend_analysis(candles):
    closes = candle_values(candles, "close")

    e20 = ema(closes, 20)
    e50 = ema(closes, 50)
    close = closes[-1]

    if e20 is None or e50 is None:
        return {"trend": "NEUTRAL", "score": 0}

    if e20 > e50 and close > e20:
        return {"trend": "BULLISH", "score": 2}

    if e20 < e50 and close < e20:
        return {"trend": "BEARISH", "score": 2}

    return {"trend": "NEUTRAL", "score": 0}


def build_signal(symbol, higher_direction, m15, m5):
    if len(m15) < 60 or len(m5) < 60:
        return None

    # 15-minute trend must agree with higher timeframes.
    m15_trend = trend_analysis(m15)["trend"]

    if m15_trend != higher_direction:
        return None

    atr = calculate_atr(m5)

    if atr is None or atr <= 0:
        return None

    recent = m5[-1]
    prior = m5[-11:-1]

    highs = [float(c["high"]) for c in prior]
    lows = [float(c["low"]) for c in prior]

    prior_high = max(highs)
    prior_low = min(lows)

    entry = float(recent["close"])
    high = float(recent["high"])
    low = float(recent["low"])
    open_price = float(recent["open"])

    # Reject unusually large 5-minute candles.
    candle_range = high - low

    if candle_range > 2.0 * atr:
        return None

    bullish_sweep = low < prior_low and entry > prior_low
    bearish_sweep = high > prior_high and entry < prior_high

    bullish_break = entry > prior_high
    bearish_break = entry < prior_low

    # Basic three-candle fair-value-gap approximation.
    c1 = m5[-3]
    c3 = m5[-1]

    bullish_fvg = float(c1["high"]) < float(c3["low"])
    bearish_fvg = float(c1["low"]) > float(c3["high"])

    if higher_direction == "BULLISH":

        if not (
            bullish_sweep
            or bullish_break
            or bullish_fvg
        ):
            return None

        if entry <= open_price:
            return None

        stop = min(
            float(c["low"])
            for c in m5[-6:-1]
        )

        risk = entry - stop

        # Reject stops that are too tight or too wide.
        if risk < 0.5 * atr:
            return None

        if risk > 2.5 * atr:
            return None

        return {
            "symbol": symbol,
            "direction": "BUY",
            "entry": entry,
            "stop": stop,
            "tp1": entry + risk,
            "tp2": entry + 2 * risk,
            "tp3": entry + 3 * risk,
            "reasons": [
                "4H/1H bullish EMA alignment",
                "15M trend agreement",
                "5M bullish reaction",
                "ATR stop-distance check passed",
                "liquidity sweep" if bullish_sweep else (
                    "structure break" if bullish_break else "bullish FVG"
                )
            ],
        }

    if higher_direction == "BEARISH":

        if not (
            bearish_sweep
            or bearish_break
            or bearish_fvg
        ):
            return None

        if entry >= open_price:
            return None

        stop = max(
            float(c["high"])
            for c in m5[-6:-1]
        )

        risk = stop - entry

        if risk < 0.5 * atr:
            return None

        if risk > 2.5 * atr:
            return None

        return {
            "symbol": symbol,
            "direction": "SELL",
            "entry": entry,
            "stop": stop,
            "tp1": entry - risk,
            "tp2": entry - 2 * risk,
            "tp3": entry - 3 * risk,
            "reasons": [
                "4H/1H bearish EMA alignment",
                "15M trend agreement",
                "5M bearish reaction",
                "ATR stop-distance check passed",
                "liquidity sweep" if bearish_sweep else (
                    "structure break" if bearish_break else "bearish FVG"
                )
            ],
        }

    return None
