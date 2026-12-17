-- Схема БД управленческой аналитики.
-- Деньги храним в копейках (INTEGER), чтобы не было ошибок округления float.
-- DDL совместим с PostgreSQL (кроме AUTOINCREMENT -> GENERATED ALWAYS AS IDENTITY).

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sku         TEXT NOT NULL UNIQUE,          -- внутренний артикул компании
    name        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplaces (
    code        TEXT PRIMARY KEY,              -- 'ozon', 'wb'
    name        TEXT NOT NULL
);

-- Один товар -> разные идентификаторы на разных площадках
CREATE TABLE IF NOT EXISTS marketplace_listings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id   INTEGER NOT NULL REFERENCES products(id),
    marketplace  TEXT    NOT NULL REFERENCES marketplaces(code),
    external_id  TEXT    NOT NULL,             -- SKU Ozon / nmID WB
    UNIQUE (marketplace, external_id)
);

-- Поступления = партии для FIFO
CREATE TABLE IF NOT EXISTS purchases (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    op_date      DATE    NOT NULL,
    product_id   INTEGER NOT NULL REFERENCES products(id),
    qty          INTEGER NOT NULL CHECK (qty > 0),
    unit_cost    INTEGER NOT NULL CHECK (unit_cost >= 0),   -- коп.
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sales (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    op_date      DATE    NOT NULL,
    marketplace  TEXT    NOT NULL REFERENCES marketplaces(code),
    product_id   INTEGER NOT NULL REFERENCES products(id),
    qty          INTEGER NOT NULL CHECK (qty > 0),
    unit_price   INTEGER NOT NULL CHECK (unit_price >= 0),  -- коп.
    external_id  TEXT,                         -- id операции на площадке (идемпотентность)
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (marketplace, external_id)
);

-- Расходы площадки, привязанные к продаже (комиссия, логистика, реклама, ...)
CREATE TABLE IF NOT EXISTS expenses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id      INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    kind         TEXT    NOT NULL CHECK (kind IN ('commission','logistics','ads','other')),
    amount       INTEGER NOT NULL,             -- коп.
    UNIQUE (sale_id, kind)
);

-- Результат FIFO: какая продажа сколько штук взяла из какой партии.
-- Это производная таблица: пересчитывается целиком из purchases + sales,
-- поэтому правки задним числом всегда дают корректный результат.
CREATE TABLE IF NOT EXISTS fifo_allocations (
    sale_id      INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    purchase_id  INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
    qty          INTEGER NOT NULL CHECK (qty > 0),
    unit_cost    INTEGER NOT NULL,
    PRIMARY KEY (sale_id, purchase_id)
);

-- Сырые ответы API маркетплейсов (слой интеграции, см. docs/ARCHITECTURE.md).
-- Храним как есть, нормализуем отдельно -> можно переобработать без повторной загрузки.
CREATE TABLE IF NOT EXISTS raw_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT    NOT NULL,             -- 'ozon.finance', 'wb.reportDetail', ...
    external_id  TEXT    NOT NULL,
    payload      TEXT    NOT NULL,             -- JSON (в PostgreSQL — JSONB)
    payload_hash TEXT    NOT NULL,             -- изменилось ли содержимое задним числом
    fetched_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMP,
    UNIQUE (source, external_id)
);

CREATE INDEX IF NOT EXISTS ix_purchases_product_date ON purchases(product_id, op_date, id);
CREATE INDEX IF NOT EXISTS ix_sales_product_date     ON sales(product_id, op_date, id);
CREATE INDEX IF NOT EXISTS ix_sales_date             ON sales(op_date);
CREATE INDEX IF NOT EXISTS ix_alloc_purchase         ON fifo_allocations(purchase_id);
