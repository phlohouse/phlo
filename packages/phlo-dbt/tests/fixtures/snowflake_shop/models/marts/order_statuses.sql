select * exclude (is_returned)
from {{ ref('stg_orders') }}
