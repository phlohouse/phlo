-- order_statuses: Snowflake SQL for the phlo dbt adopt tests.
select * exclude (is_returned)
from {{ ref('stg_orders') }}
