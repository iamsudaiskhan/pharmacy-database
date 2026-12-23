-- Pharmacy database (SQLite). Dates are text in the form YYYY-MM-DD.

CREATE TABLE supplier (
    supplier_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    phone       TEXT NOT NULL
);

CREATE TABLE medicine (
    medicine_id           INTEGER PRIMARY KEY,
    name                  TEXT NOT NULL UNIQUE,
    price                 INTEGER NOT NULL CHECK (price > 0),          -- rupees
    reorder_level         INTEGER NOT NULL CHECK (reorder_level >= 0),
    requires_prescription INTEGER NOT NULL CHECK (requires_prescription IN (0, 1))
);

CREATE TABLE doctor (
    doctor_id INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    specialty TEXT NOT NULL
);

CREATE TABLE customer (
    customer_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    city        TEXT NOT NULL
);

CREATE TABLE pharmacist (
    pharmacist_id INTEGER PRIMARY KEY,
    name          TEXT NOT NULL
);

CREATE TABLE shift (
    pharmacist_id INTEGER NOT NULL REFERENCES pharmacist,
    shift_date    TEXT NOT NULL CHECK (date(shift_date) IS shift_date),
    period        TEXT NOT NULL CHECK (period IN ('morning', 'evening', 'night')),
    PRIMARY KEY (pharmacist_id, shift_date)       -- one shift a day each
);

CREATE TABLE purchase_order (
    order_id      INTEGER PRIMARY KEY,
    supplier_id   INTEGER NOT NULL REFERENCES supplier,
    order_date    TEXT NOT NULL CHECK (date(order_date) IS order_date),
    expected_date TEXT NOT NULL CHECK (date(expected_date) IS expected_date),
    CHECK (expected_date >= order_date)
);

CREATE TABLE purchase_order_item (
    order_id    INTEGER NOT NULL REFERENCES purchase_order,
    medicine_id INTEGER NOT NULL REFERENCES medicine,
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, medicine_id)
);

-- One delivery of one ordered medicine. The same medicine can have many batches,
-- each with its own expiry date.
CREATE TABLE batch (
    batch_id      INTEGER PRIMARY KEY,
    order_id      INTEGER NOT NULL,
    medicine_id   INTEGER NOT NULL,
    received_date TEXT NOT NULL CHECK (date(received_date) IS received_date),
    expiry_date   TEXT NOT NULL CHECK (date(expiry_date) IS expiry_date),
    quantity      INTEGER NOT NULL CHECK (quantity > 0),
    CHECK (expiry_date > received_date),
    FOREIGN KEY (order_id, medicine_id) REFERENCES purchase_order_item
);

CREATE TABLE prescription (
    prescription_id INTEGER PRIMARY KEY,
    doctor_id       INTEGER NOT NULL REFERENCES doctor,
    customer_id     INTEGER NOT NULL REFERENCES customer,
    issue_date      TEXT NOT NULL CHECK (date(issue_date) IS issue_date)
);

CREATE TABLE prescription_item (
    prescription_id INTEGER NOT NULL REFERENCES prescription,
    medicine_id     INTEGER NOT NULL REFERENCES medicine,
    quantity        INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (prescription_id, medicine_id)
);

CREATE TABLE sale (
    sale_id          INTEGER PRIMARY KEY,
    pharmacist_id    INTEGER NOT NULL REFERENCES pharmacist,
    customer_id      INTEGER REFERENCES customer,                      -- empty for a walk-in
    prescription_id  INTEGER REFERENCES prescription,
    sale_date        TEXT NOT NULL CHECK (date(sale_date) IS sale_date),
    discount_percent INTEGER NOT NULL DEFAULT 0 CHECK (discount_percent BETWEEN 0 AND 100),
    payment          TEXT NOT NULL CHECK (payment IN ('cash', 'card'))
);

CREATE TABLE sale_item (
    sale_id    INTEGER NOT NULL REFERENCES sale,
    batch_id   INTEGER NOT NULL REFERENCES batch,
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL CHECK (unit_price > 0),                -- the price on that day
    PRIMARY KEY (sale_id, batch_id)
);

CREATE INDEX batch_by_medicine ON batch (medicine_id, expiry_date);
CREATE INDEX sale_item_by_batch ON sale_item (batch_id);
CREATE INDEX sale_by_date ON sale (sale_date);
CREATE INDEX sale_by_prescription ON sale (prescription_id);

-- Stock and totals are worked out from the records, never stored, so they cannot go out of date.

CREATE VIEW batch_stock AS
SELECT b.*, b.quantity - COALESCE((SELECT SUM(quantity) FROM sale_item WHERE batch_id = b.batch_id), 0) AS remaining
FROM batch b;

CREATE VIEW sale_total AS
SELECT s.sale_id, s.sale_date, s.pharmacist_id, s.customer_id,
       SUM(i.quantity * i.unit_price) * (100 - s.discount_percent) / 100.0 AS total
FROM sale s JOIN sale_item i USING (sale_id)
GROUP BY s.sale_id;

-- Rules that a CHECK cannot express.

CREATE TRIGGER sale_item_in_stock BEFORE INSERT ON sale_item
WHEN NEW.quantity > (SELECT remaining FROM batch_stock WHERE batch_id = NEW.batch_id)
BEGIN SELECT RAISE(ABORT, 'not enough stock in this batch'); END;

CREATE TRIGGER sale_item_in_date BEFORE INSERT ON sale_item
WHEN (SELECT sale_date FROM sale WHERE sale_id = NEW.sale_id)
     NOT BETWEEN (SELECT received_date FROM batch WHERE batch_id = NEW.batch_id)
             AND (SELECT expiry_date   FROM batch WHERE batch_id = NEW.batch_id)
BEGIN SELECT RAISE(ABORT, 'batch is expired or not received yet'); END;

CREATE TRIGGER sale_item_prescribed BEFORE INSERT ON sale_item
WHEN (SELECT requires_prescription FROM medicine JOIN batch USING (medicine_id) WHERE batch_id = NEW.batch_id)
 AND NEW.quantity > COALESCE((
        SELECT pi.quantity
        FROM sale s
        JOIN prescription_item pi USING (prescription_id)
        WHERE s.sale_id = NEW.sale_id
          AND pi.medicine_id = (SELECT medicine_id FROM batch WHERE batch_id = NEW.batch_id)), 0)
     - COALESCE((                                  -- already handed out on this prescription
        SELECT SUM(i.quantity)
        FROM sale s
        JOIN sale_item i USING (sale_id)
        JOIN batch b USING (batch_id)
        WHERE s.prescription_id = (SELECT prescription_id FROM sale WHERE sale_id = NEW.sale_id)
          AND b.medicine_id = (SELECT medicine_id FROM batch WHERE batch_id = NEW.batch_id)), 0)
BEGIN SELECT RAISE(ABORT, 'not covered by a prescription'); END;

CREATE TRIGGER sale_matches_prescription BEFORE INSERT ON sale
WHEN NEW.prescription_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM prescription
    WHERE prescription_id = NEW.prescription_id AND customer_id = NEW.customer_id AND issue_date <= NEW.sale_date)
BEGIN SELECT RAISE(ABORT, 'prescription belongs to someone else or is dated later'); END;

-- Records that stock depends on cannot be edited afterwards.
CREATE TRIGGER sale_fixed      BEFORE UPDATE ON sale      BEGIN SELECT RAISE(ABORT, 'sales cannot be edited'); END;
CREATE TRIGGER sale_item_fixed BEFORE UPDATE ON sale_item BEGIN SELECT RAISE(ABORT, 'sales cannot be edited'); END;
CREATE TRIGGER batch_fixed     BEFORE UPDATE ON batch     BEGIN SELECT RAISE(ABORT, 'batches cannot be edited'); END;
