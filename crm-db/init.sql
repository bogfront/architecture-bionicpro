CREATE TABLE IF NOT EXISTS customers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100),
    email VARCHAR(100),
    age NUMERIC,
    gender VARCHAR(10),
    country VARCHAR(100),
    address VARCHAR(255),
    phone VARCHAR(25),
    -- Links a CRM customer to their portal identity in Keycloak. NULL for
    -- customers who don't have (or don't yet have) a self-service account.
    keycloak_username VARCHAR(100),
    prosthesis_type VARCHAR(50)
);

CREATE UNIQUE INDEX IF NOT EXISTS customers_keycloak_username_idx
    ON customers (keycloak_username)
    WHERE keycloak_username IS NOT NULL AND keycloak_username <> '';

COPY customers(id, name, email, age, gender, country, address, phone, keycloak_username, prosthesis_type)
FROM '/docker-entrypoint-initdb.d/crm.csv'
WITH (FORMAT csv, HEADER true, NULL '');

SELECT setval('customers_id_seq', (SELECT MAX(id) FROM customers));
