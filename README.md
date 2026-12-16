# Gold AI Trader

An alert-only market scanner for Forex, synthetic XAUEUR and BTC/USD.

## Supported instruments

- XAUEUR (synthetic XAU/USD divided by EUR/USD)
- EUR/USD
- GBP/USD
- USD/JPY
- USD/CHF
- USD/CAD
- AUD/USD
- NZD/USD
- BTC/USD

## Market scanning schedule

- BTC/USD: scanned 24 hours a day, 7 days a week, including weekends.
- Forex and synthetic XAUEUR: scanned Monday-Friday, 06:00-19:59 Ghana time (UTC).
- GitHub Actions starts an hourly scan. GitHub may delay scheduled runs, so exact execution times are not guaranteed.

## Daily alert allocation

- Maximum of two Telegram alerts per UTC/Ghana calendar day.
- On weekdays, one slot is reserved for a valid XAUEUR setup and one for the best valid non-XAUEUR setup.
- If XAUEUR has no valid setup, the best valid Forex or BTC/USD setup can still be sent; XAUEUR does not block it.
- At weekends and outside the Forex session, BTC/USD is the eligible market. The same symbol is not alerted twice in one day.

## Analysis

- 4H directional bias
- 1H trend confirmation; neutral 1H conditions are allowed, but an opposing 1H trend rejects the setup
- 15M context; neutral conditions are allowed, but an opposing 15M trend rejects the setup
- 5M entry confirmation
- EMA 20 and EMA 50
- Liquidity sweep and approximate BOS/CHOCH/FVG checks
- ATR-based stop distance

The strategy is more flexible than the previous version but still requires a directional 4H bias, structural evidence and a directional 5M candle. The structure checks are OHLC approximations, not verified institutional order-flow data.

## Risk and targets

- Stop loss based on recent candle structure
- TP1: 1R
- TP2: 2R
- TP3: 3R

Position size and account risk are not calculated. Always calculate lot size separately and verify broker contract specifications.

## News filter

The scanner blocks alerts around relevant high-impact economic events. If the calendar is unavailable or stale, alerts are blocked for safety. BTC/USD uses USD news events; XAUEUR uses USD and EUR events.

## Telegram alerts

Telegram messages are sent only when a complete setup passes the scanner's conditions. The scanner does not place trades automatically.

## Required GitHub Secrets

Configure these under Settings -> Secrets and variables -> Actions:

- TELEGRAM_TOKEN
- TELEGRAM_CHAT_ID
- TWELVE_DATA_API_KEY

Never publish these credentials.

## Important limitations

- This is a rule-based scanner, not a proven profitable AI trading system.
- Twelve Data BTC/USD prices may differ from the price on XM MT5 or another broker.
- XAUEUR is estimated using XAU/USD divided by EUR/USD. It is not a direct XM broker quote.
- Confirm that BTC/USD is available on your broker account and check its weekend spread and contract specifications.
- Economic calendar coverage is not guaranteed.
- GitHub Actions scheduled runs can be delayed.
- Alert limits depend on GitHub Actions state-file persistence and are not guaranteed.

Paper-test every setup before considering any live trades. Never risk money you cannot afford to lose.
