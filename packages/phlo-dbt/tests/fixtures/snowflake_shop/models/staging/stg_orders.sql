-- stg_orders: Snowflake SQL for the phlo dbt adopt tests.
{{ config(materialized='view') }}

select
    id as order_id,
    customer_id::int as customer_id,
    ordered_at::date as order_date,
    iff(status = 'returned', true, false) as is_returned,
    status
from {{ source('shop', 'orders') }}
