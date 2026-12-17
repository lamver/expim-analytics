-- name: pnl_by_product_marketplace
-- Прибыль и маржинальность по товарам и площадкам за период.
-- Период фильтрует ПРОДАЖИ; себестоимость берётся из fifo_allocations,
-- которые посчитаны по всей истории партий (иначе FIFO был бы неверным).
WITH s AS (
    SELECT id, marketplace, product_id, qty, qty * unit_price AS revenue
    FROM sales
    WHERE op_date BETWEEN :date_from AND :date_to
),
cogs AS (
    SELECT a.sale_id, SUM(a.qty * a.unit_cost) AS cogs
    FROM fifo_allocations a JOIN s ON s.id = a.sale_id
    GROUP BY a.sale_id
),
exp AS (
    SELECT e.sale_id,
           SUM(CASE WHEN e.kind = 'commission' THEN e.amount ELSE 0 END) AS commission,
           SUM(CASE WHEN e.kind = 'logistics'  THEN e.amount ELSE 0 END) AS logistics,
           SUM(CASE WHEN e.kind = 'ads'        THEN e.amount ELSE 0 END) AS ads,
           SUM(CASE WHEN e.kind = 'other'      THEN e.amount ELSE 0 END) AS other
    FROM expenses e JOIN s ON s.id = e.sale_id
    GROUP BY e.sale_id
)
SELECT p.id                               AS product_id,
       p.name                             AS product,
       s.marketplace,
       SUM(s.qty)                         AS qty,
       SUM(s.revenue)                     AS revenue,
       SUM(COALESCE(c.cogs, 0))           AS cogs,
       SUM(COALESCE(x.commission, 0))     AS commission,
       SUM(COALESCE(x.logistics, 0))      AS logistics,
       SUM(COALESCE(x.ads, 0))            AS ads,
       SUM(COALESCE(x.other, 0))          AS other,
       SUM(s.revenue - COALESCE(c.cogs, 0)
           - COALESCE(x.commission, 0) - COALESCE(x.logistics, 0)
           - COALESCE(x.ads, 0) - COALESCE(x.other, 0))  AS profit
FROM s
JOIN products p ON p.id = s.product_id
LEFT JOIN cogs c ON c.sale_id = s.id
LEFT JOIN exp  x ON x.sale_id = s.id
GROUP BY p.id, p.name, s.marketplace
ORDER BY profit DESC;

-- name: daily_pnl
-- Выручка, себестоимость, расходы и прибыль по дням и площадкам (для графика).
SELECT s.op_date AS day, s.marketplace,
       SUM(s.qty * s.unit_price) AS revenue,
       SUM(COALESCE((SELECT SUM(a.qty * a.unit_cost) FROM fifo_allocations a WHERE a.sale_id = s.id), 0)) AS cogs,
       SUM(COALESCE((SELECT SUM(e.amount) FROM expenses e WHERE e.sale_id = s.id), 0)) AS expenses
FROM sales s
WHERE s.op_date BETWEEN :date_from AND :date_to
GROUP BY s.op_date, s.marketplace
ORDER BY s.op_date, s.marketplace;

-- name: stock_at_date
-- Остатки по партиям на дату: поступило до даты минус списано продажами до даты.
SELECT p.id AS product_id, p.name AS product,
       pu.id AS purchase_id, pu.op_date, pu.unit_cost,
       pu.qty - COALESCE((
           SELECT SUM(a.qty) FROM fifo_allocations a
           JOIN sales s ON s.id = a.sale_id
           WHERE a.purchase_id = pu.id AND s.op_date <= :date_to
       ), 0) AS qty_left
FROM purchases pu
JOIN products p ON p.id = pu.product_id
WHERE pu.op_date <= :date_to
ORDER BY p.name, pu.op_date, pu.id;
