-- @key sold_on, city, category
-- @owner Finance
select
    s.ordered_on as sold_on,
    c.city,
    p.category,
    count(distinct s.order_id) as orders,
    sum(s.amount) as revenue
from gold.fct_sales as s
join gold.dim_customers as c on c.version_id = s.customer_version_id
join gold.dim_products as p on p.product_id = s.product_id
where not s.returned
group by s.ordered_on, c.city, p.category
