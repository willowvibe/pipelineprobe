CREATE DATABASE warehouse;
\connect warehouse

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE raw.orders (
    order_id integer PRIMARY KEY,
    order_date date,
    customer_id integer,
    amount numeric(10, 2)
);

INSERT INTO raw.orders (order_id, order_date, customer_id, amount)
SELECT
    100 + g,
    DATE '2026-12-19',
    (g % 8) + 1,
    ((g * 125)::numeric / 10)
FROM generate_series(1, 24) AS g;

INSERT INTO raw.orders (order_id, order_date, customer_id, amount)
SELECT
    200 + g,
    DATE '2026-12-18',
    (g % 8) + 1,
    ((g * 110)::numeric / 10)
FROM generate_series(1, 24) AS g;

CREATE TABLE analytics.daily_orders (
    order_id integer,
    order_date date,
    customer_id integer,
    amount numeric(10, 2)
);

CREATE TABLE analytics.daily_orders_fixed (
    order_id integer,
    order_date date,
    customer_id integer,
    amount numeric(10, 2)
);
