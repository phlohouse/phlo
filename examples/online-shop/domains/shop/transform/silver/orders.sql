-- @key order_id
-- @owner Sales
select
    order_id,
    customer_id,
    status,
    channel,
    cast(ordered_at as timestamp) as ordered_at,
    cast(ordered_at as date) as ordered_on
from raw.orders
