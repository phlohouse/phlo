-- Securities, with their market, currency and time zone.
select
    symbol,
    name,
    market,
    trading_ccy,
    market_tz
from {{ source('markets_raw', 'security_master') }}
