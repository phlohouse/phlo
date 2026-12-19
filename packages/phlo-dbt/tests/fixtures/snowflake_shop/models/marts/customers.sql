-- customers: Snowflake SQL for the phlo dbt adopt tests.
with orders as (
    select * from {{ ref('stg_orders') }}
)

select
    customer_id,
    min(order_date) as first_order,
    count(*) as order_count,
    datediff('day', min(order_date), max(order_date)) as active_days,
    nvl(sum(case when is_returned then 1 end), 0) as returns
from orders
group by all
