WITH income AS (
    SELECT b.scooter_id,count(*) AS trips,sum(p.amount) AS revenue
    FROM payments p JOIN bookings b ON p.booking_id=b.id
    WHERE p.paid_at>=%(lo)s AND p.paid_at<%(hi)s GROUP BY b.scooter_id
), spending AS (
    SELECT scooter_id,sum(cost) AS costs FROM repairs
    WHERE closed_at>=%(lo)s AND closed_at<%(hi)s GROUP BY scooter_id
), totals AS (
    SELECT s.code,m.name AS model,coalesce(i.trips,0) AS trips,
           coalesce(i.revenue,0) AS revenue,coalesce(w.costs,0) AS costs
    FROM scooters s JOIN models m ON s.model_id=m.id
    LEFT JOIN income i ON s.id=i.scooter_id LEFT JOIN spending w ON s.id=w.scooter_id
), result AS (
    SELECT *,revenue-costs AS margin FROM totals
)
SELECT rank() OVER (ORDER BY margin DESC) AS position,code,model,trips,revenue,costs,margin
FROM result ORDER BY position,code
