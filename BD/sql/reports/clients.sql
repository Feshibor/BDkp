SELECT c.full_name,c.phone,count(*) AS trips,sum(p.amount) AS revenue,
       round(avg(p.amount),2) AS avg_check,max(p.paid_at)::date AS last_visit
FROM clients c JOIN bookings b ON c.id=b.client_id JOIN payments p ON b.id=p.booking_id
WHERE p.paid_at>=%(lo)s AND p.paid_at<%(hi)s
GROUP BY c.id HAVING count(*)>=2 ORDER BY revenue DESC,c.id
