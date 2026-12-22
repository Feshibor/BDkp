SELECT s.code,m.name AS model,count(*) AS repairs,
       count(*) FILTER (WHERE r.closed_at IS NULL) AS pending,
       round(avg(extract(epoch FROM r.closed_at-r.opened_at)/3600),1) AS avg_hours,
       coalesce(sum(r.cost),0) AS costs
FROM repairs r JOIN scooters s ON r.scooter_id=s.id JOIN models m ON s.model_id=m.id
WHERE r.opened_at>=%(lo)s AND r.opened_at<%(hi)s
GROUP BY s.id,m.name ORDER BY costs DESC,s.id
