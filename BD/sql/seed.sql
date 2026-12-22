CREATE TEMP TABLE seed_clock ON COMMIT DROP AS
SELECT date_trunc('minute', coalesce(nullif(current_setting('virazh.anchor',true),'')::timestamptz,now())) AS t;

INSERT INTO models(name,range_km) VALUES
 ('Ninebot Max G30',65),('Kugoo M4',45),('Xiaomi Pro 2',45),('Ninebot F2',40);
INSERT INTO tariffs(name,start_price,minute_price,enabled) VALUES
 ('Городской',49,6,true),('Прогулка',99,4.50,true),('Поминутный',0,8,true),('Летний',25,5,false);
INSERT INTO extras(name,price) VALUES ('Шлем',50),('Замок',30),('Держатель телефона',40),('Дождевик',90);
INSERT INTO scooters(code,model_id,battery,in_service)
SELECT 'VR-'||lpad(i::text,3,'0'), 1+(i-1)%4,
       CASE i WHEN 11 THEN 0 WHEN 12 THEN 19 WHEN 13 THEN 20 WHEN 14 THEN 100 ELSE 44+(i*17)%57 END,
       i<>36
FROM generate_series(1,36) i;

WITH names AS (
    SELECT ARRAY['Алексей','Даниил','Семён','Лев','Михаил','Артём','Кирилл','Никита','Тимур','Илья'] AS m,
           ARRAY['Вера','Анна','Алиса','Елена','Софья','Мария','Ирина','Валерия','Ольга','Полина'] AS f,
           ARRAY['Зайцев','Петров','Морозов','Орлов','Лебедев','Волков','Смирнов','Новиков','Крылов','Котов','Иванов','Громов'] AS lastnames
)
INSERT INTO clients(full_name,phone,enabled,created_at)
SELECT CASE WHEN i%2=0 THEN m[1+i/2%10] ELSE f[1+i/2%10] END||' '||
       lastnames[1+(i/20+(i%20)*7)%12]||CASE WHEN i%2=0 THEN '' ELSE 'а' END,
       '+7000'||lpad((1000+i)::text,7,'0'),i<236,t-(160+i%48)*interval '1 day'
FROM generate_series(0,239) i CROSS JOIN names CROSS JOIN seed_clock ORDER BY i;

WITH slots AS (
    SELECT d,h, ((d*19+h)*37)%(CASE WHEN d>74 THEN 236 ELSE 182 END)+1 AS customer,
           (d*7+h*5)%34+1 AS unit,
           CASE WHEN d>95 THEN 4 ELSE 1+(d+h)%3 END AS plan,
           date_trunc('day',t) - d*interval '1 day' + (8+h*0.68)*interval '1 hour' AS ts
    FROM generate_series(1,112) d CROSS JOIN generate_series(0,18) h CROSS JOIN seed_clock
    WHERE h < (ARRAY[11,14,12,17,14,18,19])[1+d%7] AND (d<>112 OR h<5)
)
INSERT INTO bookings(client_id,scooter_id,tariff_id,created_at,starts_at,ends_at,state,start_price,minute_price)
SELECT customer,unit,plan,ts-(5+h*8)*interval '1 minute',ts,
       ts+(30+15*((h+d)%5))*interval '1 minute',
       CASE WHEN (d+h*3)%11=0 THEN 'cancelled' ELSE 'done' END,
       p.start_price,CASE WHEN d>70 AND plan=1 THEN 5.50 ELSE p.minute_price END
FROM slots JOIN tariffs p ON p.id=plan ORDER BY ts;

INSERT INTO bookings(client_id,scooter_id,tariff_id,created_at,starts_at,ends_at,state,start_price,minute_price)
SELECT 50+i,(ARRAY[18,20,21,24,25,26])[i],p.id,t-(135+5*i)*interval '1 minute',
       t-(95+3*i)*interval '1 minute',t-(5+9*i)*interval '1 minute','done',p.start_price,p.minute_price
FROM generate_series(1,6) i JOIN tariffs p ON p.id=1+i%3 CROSS JOIN seed_clock ORDER BY i;

INSERT INTO bookings(client_id,scooter_id,tariff_id,created_at,starts_at,ends_at,state,start_price,minute_price)
SELECT i,i,p.id,t-interval '2 hours',
       t+offset_min*interval '1 minute', t+(offset_min+90)*interval '1 minute',
       CASE WHEN i<=4 THEN 'active' ELSE 'booked' END, p.start_price,p.minute_price
FROM (VALUES (1,-104),(2,-39),(3,-22),(4,-11),(5,-4),(6,20),(7,45),(8,80),
             (17,110),(19,180),(22,270),(23,360),(27,480),(28,720)) AS x(i,offset_min)
JOIN tariffs p ON p.id=1+(i-1)%3 CROSS JOIN seed_clock ORDER BY i;

INSERT INTO booking_extras(booking_id,extra_id,price)
SELECT b.id,e.id,e.price FROM bookings b CROSS JOIN extras e
WHERE (e.id=1 AND b.id%2=0) OR (e.id=2 AND b.id%5=0)
   OR (e.id=3 AND b.id%7=0) OR (e.id=4 AND b.id%17=0);

INSERT INTO rides(booking_id,started_at,start_battery,returned_at,end_battery)
SELECT b.id,b.starts_at+interval '2 minutes',
       CASE WHEN b.state='active' THEN s.battery ELSE 80+b.id%21 END,
       CASE WHEN b.state='done' THEN b.ends_at+(b.id%8-5)*interval '1 minute' END,
       CASE WHEN b.state='done' THEN 24+b.id%48 END
FROM bookings b JOIN scooters s ON s.id=b.scooter_id WHERE b.state IN ('active','done');

INSERT INTO payments(booking_id,paid_at,method,amount)
SELECT b.id,r.returned_at,(ARRAY['sbp','card','card','cash'])[1+b.id%4],
       b.start_price+b.minute_price*ceil(extract(epoch FROM r.returned_at-r.started_at)/60)
           +coalesce((SELECT sum(price) FROM booking_extras WHERE booking_id=b.id),0)
FROM bookings b JOIN rides r ON r.booking_id=b.id WHERE b.state='done';

INSERT INTO repairs(scooter_id,reason,opened_at,closed_at,cost)
SELECT 1+(i*11)%34,(ARRAY['Замена камеры','Настройка тормозов','Проверка контроллера'])[1+i%3],
       date_trunc('day',t)-i*interval '1 day'+interval '5 hours',
       date_trunc('day',t)-i*interval '1 day'+interval '7 hours',300+(i%7)*150
FROM generate_series(1,84) i CROSS JOIN seed_clock;
INSERT INTO repairs(scooter_id,reason,opened_at)
SELECT 9,'Изношены колодки',t-interval '1 hour' FROM seed_clock
UNION ALL SELECT 10,'Прокол заднего колеса',t-interval '30 minutes' FROM seed_clock;
