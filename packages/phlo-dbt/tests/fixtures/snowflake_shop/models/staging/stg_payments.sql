-- stg_payments: Snowflake SQL for the phlo dbt adopt tests.
select
    order_id,
    amount / 100.0 as amount
from {{ source('payments', 'payments') }}
