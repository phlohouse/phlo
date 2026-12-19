-- no_negative_payments: Snowflake SQL for the phlo dbt adopt tests.
select * from {{ ref('stg_payments') }} where amount < 0
