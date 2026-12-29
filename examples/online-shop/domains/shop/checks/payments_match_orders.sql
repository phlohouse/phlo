-- Orders where the payment company was paid another amount than the items add up to.
select p.order_id, p.amount as paid, sum(i.amount) as ordered
from raw.payments as p
left join silver.order_items as i on i.order_id = p.order_id
group by p.order_id, p.amount
having sum(i.amount) is distinct from cast(p.amount as decimal(12, 2))
