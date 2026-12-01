Gold AI Trader

An alert-only market scanner for forex and synthetic XAUEUR analysis.

Supported instruments

* EUR/USD
* GBP/USD
* USD/JPY
* USD/CHF
* USD/CAD
* AUD/USD
* NZD/USD
* XAUEUR (synthetic calculation)

Analysis

The scanner uses:

* 4H and 1H trend alignment
* 15M trend confirmation
* 5M entry confirmation
* EMA 20 and EMA 50
* Liquidity sweep and basic structure-break checks
* Simplified Fair Value Gap detection
* ATR stop-distance filters

Risk and targets

* Stop loss based on recent candle structure
* TP1: 1R
* TP2: 2R
* TP3: 3R

Position size and account risk are not calculated. Always calculate lot size separately and verify broker contract specifications.

News filter

The scanner blocks alerts around detected high-impact economic events. If calendar data is unavailable or stale, alerts are blocked.

Telegram alerts

Telegram messages are sent only when a complete setup passes the scanner’s conditions.

Maximum intended alert limit: 2 per UTC day.

Running the scanner

GitHub Actions runs the scanner hourly on weekdays (UTC).

You can also start a manual scan from the Actions tab using Run workflow.

Required GitHub Secrets

Configure these under Settings → Secrets and variables → Actions:

* TELEGRAM_TOKEN
* TELEGRAM_CHAT_ID
* TWELVE_DATA_API_KEY

Never publish these credentials.

Important limitations

* This is a rule-based scanner, not a proven profitable AI trading system.
* It does not place trades automatically.
* XAUEUR is estimated using XAU/USD divided by EUR/USD. It is not a direct XM broker quote.
* Twelve Data prices may differ from XM MT5 prices.
* Economic calendar coverage is not guaranteed.
* Alert limits depend on GitHub Actions cache persistence and are not guaranteed.

Safety

Confirm every alert against XM MT5, including price, spread, and stop distance.

Paper-test the scanner before considering any live trades. Never risk money you cannot afford to lose.