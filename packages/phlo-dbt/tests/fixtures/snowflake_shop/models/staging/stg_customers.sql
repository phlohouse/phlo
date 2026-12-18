-- stg_customers: Snowflake SQL for the phlo dbt adopt tests.
select
    id as customer_id,
    first_name,
    last_name
from {{ source('shop', 'customers') }}
