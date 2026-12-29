-- @key item_id
-- @not-null customer_version_id, product_id
-- @owner Finance
select
    i.item_id,
    i.order_id,
    o.ordered_on,
    c.version_id as customer_version_id,
    i.product_id,
    i.quantity,
    i.amount,
    o.status = 'returned' as returned
from silver.order_items as i
join silver.orders as o on o.order_id = i.order_id
left join gold.dim_customers as c
    on c.customer_id = o.customer_id
    and o.ordered_at >= c.valid_from
    and (o.ordered_at < c.valid_to or c.valid_to is null)
