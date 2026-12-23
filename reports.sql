-- name: low_stock
-- Medicines at or below their reorder level, counting only stock that has not expired.
SELECT m.name AS medicine, COALESCE(SUM(b.remaining), 0) AS in_stock, m.reorder_level
FROM medicine m
LEFT JOIN batch_stock b ON b.medicine_id = m.medicine_id AND b.expiry_date >= :today
GROUP BY m.medicine_id
HAVING in_stock <= m.reorder_level
ORDER BY in_stock * 1.0 / m.reorder_level, m.name;

-- name: expiring_soon
-- Batches that expire within 90 days and still have stock.
SELECT m.name AS medicine, b.batch_id, b.expiry_date, b.remaining, b.remaining * m.price AS value
FROM batch_stock b JOIN medicine m USING (medicine_id)
WHERE b.remaining > 0 AND b.expiry_date BETWEEN :today AND date(:today, '+90 days')
ORDER BY b.expiry_date, m.name;

-- name: monthly_sales
-- Sales per month, with the change from the month before.
WITH monthly AS (
    SELECT strftime('%Y-%m', sale_date) AS month, COUNT(*) AS sales, SUM(total) AS revenue
    FROM sale_total GROUP BY month)
SELECT month, sales, ROUND(revenue) AS revenue,
       ROUND(100.0 * (revenue / LAG(revenue) OVER (ORDER BY month) - 1), 1) AS change_percent
FROM monthly ORDER BY month;

-- name: best_sellers
-- The ten medicines that earned the most, after discounts, and their share of all sales.
SELECT m.name AS medicine, SUM(i.quantity) AS units,
       ROUND(SUM(i.quantity * i.unit_price * (100 - s.discount_percent) / 100.0)) AS revenue,
       ROUND(100.0 * SUM(i.quantity * i.unit_price * (100 - s.discount_percent) / 100.0)
             / (SELECT SUM(total) FROM sale_total), 1) AS share_percent
FROM sale_item i JOIN sale s USING (sale_id) JOIN batch b USING (batch_id) JOIN medicine m USING (medicine_id)
GROUP BY m.medicine_id
ORDER BY revenue DESC, m.name LIMIT 10;

-- name: late_deliveries
-- How often each supplier delivered after the expected date.
SELECT s.name AS supplier, COUNT(*) AS deliveries,
       SUM(b.received_date > o.expected_date) AS late,
       ROUND(100.0 * AVG(b.received_date > o.expected_date), 1) AS late_percent
FROM batch b JOIN purchase_order o USING (order_id) JOIN supplier s USING (supplier_id)
GROUP BY s.supplier_id
ORDER BY late_percent DESC, s.name;

-- name: unfilled_prescriptions
-- Prescribed medicine from the last 30 days that has not been fully handed out.
WITH handed_out AS (
    SELECT s.prescription_id, b.medicine_id, SUM(i.quantity) AS quantity
    FROM sale s JOIN sale_item i USING (sale_id) JOIN batch b USING (batch_id)
    WHERE s.prescription_id IS NOT NULL
    GROUP BY s.prescription_id, b.medicine_id)
SELECT p.prescription_id, c.name AS customer, m.name AS medicine,
       pi.quantity AS prescribed, COALESCE(h.quantity, 0) AS given
FROM prescription p
JOIN prescription_item pi USING (prescription_id)
JOIN customer c USING (customer_id)
JOIN medicine m USING (medicine_id)
LEFT JOIN handed_out h ON h.prescription_id = p.prescription_id AND h.medicine_id = pi.medicine_id
WHERE COALESCE(h.quantity, 0) < pi.quantity AND p.issue_date BETWEEN date(:today, '-30 days') AND :today
ORDER BY p.prescription_id, m.name;

-- name: uncovered_shifts
-- Shifts in the next 7 days with no pharmacist. A 24-hour pharmacy needs all three.
WITH RECURSIVE day(d) AS (
    SELECT :today UNION ALL SELECT date(d, '+1 day') FROM day WHERE d < date(:today, '+6 days'))
SELECT d AS date, p.period
FROM day CROSS JOIN (SELECT 'morning' AS period, 1 AS n UNION SELECT 'evening', 2 UNION SELECT 'night', 3) p
LEFT JOIN shift s ON s.shift_date = d AND s.period = p.period
WHERE s.pharmacist_id IS NULL
ORDER BY d, p.n;
