WITH sold AS (
    SELECT x.extra_id,x.price FROM booking_extras x JOIN payments p USING(booking_id)
    WHERE p.paid_at>=%(lo)s AND p.paid_at<%(hi)s
)
SELECT e.name AS extra,count(s.extra_id) AS quantity,coalesce(sum(s.price),0) AS revenue,
       round(avg(s.price),2) AS avg_price
FROM extras e LEFT JOIN sold s ON s.extra_id=e.id GROUP BY e.id ORDER BY quantity DESC,e.id
