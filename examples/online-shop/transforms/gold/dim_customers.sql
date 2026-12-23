-- @key version_id
-- @owner Sales
select
    version_id,
    customer_id,
    name,
    city,
    cast(updated_at as timestamp) as valid_from,
    cast(lead(updated_at) over (partition by customer_id order by updated_at) as timestamp) as valid_to
from raw.customers
