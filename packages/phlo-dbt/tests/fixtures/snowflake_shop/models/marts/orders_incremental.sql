-- orders_incremental: Snowflake SQL for the phlo dbt adopt tests.
{{ config(materialized='incremental', unique_key='order_id') }}

select order_id, customer_id, order_date, status
from {{ ref('stg_orders') }}
{% if is_incremental() %}
where order_date > (select max(order_date) from {{ this }})
{% endif %}
