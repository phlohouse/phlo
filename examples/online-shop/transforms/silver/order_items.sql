-- @key item_id
-- @owner Sales
select
    item_id,
    order_id,
    product_id,
    quantity,
    cast(quantity * unit_price as decimal(12, 2)) as amount
from raw.order_items
