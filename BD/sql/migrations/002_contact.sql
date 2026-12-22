ALTER TABLE clients ADD COLUMN email text;
ALTER TABLE clients ADD CONSTRAINT email_shape CHECK
    (length(email) <= 150 AND email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$') NOT VALID;
ALTER TABLE clients VALIDATE CONSTRAINT email_shape;
CREATE UNIQUE INDEX ux_client_email ON clients(lower(email)) WHERE email IS NOT NULL;
