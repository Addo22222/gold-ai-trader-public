def ema(values, period):
    if len(values) < period:
        return None

    multiplier = 2 / (period + 1)
    result = sum(values[:period]) / period

    for value in values[period:]:
        result = value * multiplier + result * (1 - multiplier)

    return result


def analyze_timeframe(candles):
    if len(candles) < 55:
        return {"ready": False}

    closes = [float(c["close"]) for c in candles]

    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)

    last = candles[-1]
    previous = candles[-2]
    history = candles[-11:-1]

    prior_high = max(float(c["high"]) for c in history)
    prior_low = min(float(c["low"]) for c in history)

    close = float(last["close"])
    high = float(last["high"])
    low = float(last["low"])

    if ema20 > ema50 and close > ema20:
        trend = "BULLISH"
    elif ema20 < ema50 and close < ema20:
        trend = "BEARISH"
    else:
        trend = "NEUTRAL"

    return {
        "ready": True,
        "trend": trend,
        "bullish_bos": close > prior_high,
        "bearish_bos": close < prior_low,
        "bullish_sweep": low < prior_low and close > prior_low,
        "bearish_sweep": high > prior_high and close < prior_high
    }