import sqlite3
import subprocess
import sys
from datetime import date, timedelta

import pytest

import pharmacy

TODAY = date(2026, 12, 1)
PLAIN, RX = 1, 2          # medicine 1 can be sold freely, medicine 2 needs a prescription


@pytest.fixture
def db():
    """Two batches of each medicine: 10 that expire in March 2026, and 20 that expire in June."""
    db = pharmacy.create()
    db.executescript("""
        INSERT INTO supplier VALUES (1, 'S', '0');
        INSERT INTO medicine VALUES (1, 'Plain', 100, 15, 0), (2, 'Strong', 200, 15, 1);
        INSERT INTO doctor VALUES (1, 'D', 'General practice');
        INSERT INTO customer VALUES (1, 'A', 'Lahore'), (2, 'B', 'Lahore');
        INSERT INTO pharmacist VALUES (1, 'P');
        INSERT INTO purchase_order VALUES (1, 1, '2025-12-20', '2025-12-31');
        INSERT INTO purchase_order_item VALUES (1, 1, 30), (1, 2, 30);
        INSERT INTO batch VALUES (1, 1, 1, '2026-01-01', '2026-06-30', 20), (2, 1, 1, '2026-01-01', '2026-03-31', 10),
                                 (3, 1, 2, '2026-01-01', '2026-06-30', 20), (4, 1, 2, '2026-01-01', '2026-03-31', 10);
        INSERT INTO prescription VALUES (1, 1, 1, '2026-02-01');
        INSERT INTO prescription_item VALUES (1, 2, 5);
    """)
    yield db
    db.close()


@pytest.fixture(scope="module")
def full():
    db = pharmacy.create()
    pharmacy.fill(db, TODAY)
    yield db
    db.close()


def items(db, sale):
    return db.execute("SELECT batch_id, quantity FROM sale_item WHERE sale_id = ? ORDER BY rowid", (sale,)).fetchall()


def rejected(db, message, sql):
    with pytest.raises(sqlite3.IntegrityError, match=message):
        db.execute(sql)


def test_batch_that_expires_first_is_sold_first(db):
    assert items(db, pharmacy.sell(db, 1, "2026-02-10", PLAIN, 14)) == [(2, 10), (1, 4)]
    assert items(db, pharmacy.sell(db, 1, "2026-02-10", PLAIN, 3)) == [(1, 3)]


def test_expired_batch_is_skipped(db):
    assert items(db, pharmacy.sell(db, 1, "2026-04-01", PLAIN, 5)) == [(1, 5)]


def test_overselling_records_nothing(db):
    with pytest.raises(ValueError, match="stock"):
        pharmacy.sell(db, 1, "2026-02-10", PLAIN, 31)
    assert db.execute("SELECT COUNT(*) FROM sale").fetchone() == (0,)


def test_database_itself_refuses_bad_sales(db):
    db.execute("INSERT INTO sale VALUES (1, 1, NULL, NULL, '2026-04-01', 0, 'cash')")
    rejected(db, "not enough stock", "INSERT INTO sale_item VALUES (1, 1, 21, 100)")
    rejected(db, "expired", "INSERT INTO sale_item VALUES (1, 2, 1, 100)")
    rejected(db, "prescription", "INSERT INTO sale_item VALUES (1, 3, 1, 200)")
    db.execute("INSERT INTO sale_item VALUES (1, 1, 1, 100)")
    rejected(db, "cannot be edited", "UPDATE sale_item SET quantity = 500")
    rejected(db, "cannot be edited", "UPDATE sale SET sale_date = '2026-01-05'")


def test_prescription_covers_only_its_own_quantity(db):
    pharmacy.sell(db, 1, "2026-02-10", RX, 3, customer=1, prescription=1)
    with pytest.raises(sqlite3.IntegrityError, match="not covered"):
        pharmacy.sell(db, 1, "2026-02-11", RX, 3, customer=1, prescription=1)
    assert db.execute("SELECT COUNT(*) FROM sale").fetchone() == (1,)      # the refused sale left no trace
    pharmacy.sell(db, 1, "2026-02-11", RX, 2, customer=1, prescription=1)


@pytest.mark.parametrize("customer, day", [(2, "2026-02-10"), (None, "2026-02-10"), (1, "2026-01-15")])
def test_prescription_must_match_customer_and_date(db, customer, day):
    with pytest.raises(sqlite3.IntegrityError, match="someone else"):
        pharmacy.sell(db, 1, day, RX, 1, customer=customer, prescription=1)


@pytest.mark.parametrize("sql", [
    "INSERT INTO purchase_order VALUES (9, 77, '2026-01-01', '2026-01-02')",
    "INSERT INTO purchase_order VALUES (9, 1, '2026-01-05', '2026-01-02')",
    "INSERT INTO purchase_order VALUES (9, 1, '2026-1-1', '2026-01-02')",
    "INSERT INTO batch VALUES (9, 1, 1, '2026-01-01', '2025-01-01', 5)",
    "INSERT INTO shift VALUES (1, '2026-01-01', 'noon')",
    "INSERT INTO sale VALUES (9, 1, NULL, NULL, '2026-01-01', 101, 'cash')"])
def test_bad_rows_are_rejected(db, sql):
    rejected(db, "constraint failed", sql)


def test_old_sales_keep_their_price(db):
    sale = pharmacy.sell(db, 1, "2026-02-10", PLAIN, 2, discount=10)
    db.execute("UPDATE medicine SET price = 999 WHERE medicine_id = 1")
    assert db.execute("SELECT total FROM sale_total WHERE sale_id = ?", (sale,)).fetchone() == (180,)


def test_stock_reports_on_a_known_day(db):
    pharmacy.sell(db, 1, "2026-02-10", PLAIN, 12)
    # On 1 April only batches 1 and 3 are in date: 20 - 2 = 18, and 20.
    assert pharmacy.report(db, "low_stock", "2026-04-01")[1] == []
    pharmacy.sell(db, 1, "2026-04-01", PLAIN, 3)
    assert pharmacy.report(db, "low_stock", "2026-04-01")[1] == [("Plain", 15, 15)]
    assert pharmacy.report(db, "expiring_soon", "2026-02-10")[1] == [("Strong", 4, "2026-03-31", 10, 2000)]


def test_unfilled_prescriptions(db):
    pharmacy.sell(db, 1, "2026-02-10", RX, 3, customer=1, prescription=1)
    assert pharmacy.report(db, "unfilled_prescriptions", "2026-02-10")[1] == [(1, "A", "Strong", 5, 3)]
    pharmacy.sell(db, 1, "2026-02-10", RX, 2, customer=1, prescription=1)
    assert pharmacy.report(db, "unfilled_prescriptions", "2026-02-10")[1] == []


def test_uncovered_shifts(db):
    db.execute("INSERT INTO shift VALUES (1, '2026-02-10', 'evening')")
    rows = pharmacy.report(db, "uncovered_shifts", "2026-02-10")[1]
    assert len(rows) == 20 and rows[:3] == [("2026-02-10", "morning"), ("2026-02-10", "night"), ("2026-02-11", "morning")]


def test_made_up_data_obeys_every_rule(full):
    assert full.execute("PRAGMA foreign_key_check").fetchall() == []
    assert full.execute("SELECT MIN(remaining) >= 0 FROM batch_stock").fetchone() == (1,)
    for name in pharmacy.reports():
        assert pharmacy.report(full, name, TODAY)[1], f"{name} is empty"


def test_totals_agree_with_a_calculation_in_python(full):
    expected = {}
    for day, discount, quantity, price in full.execute(
            "SELECT sale_date, discount_percent, quantity, unit_price FROM sale JOIN sale_item USING (sale_id)"):
        expected[day[:7]] = expected.get(day[:7], 0) + quantity * price * (100 - discount) / 100
    rows = pharmacy.report(full, "monthly_sales", TODAY)[1]
    assert [r[0] for r in rows] == sorted(expected)
    assert all(abs(r[2] - expected[r[0]]) <= 0.5 for r in rows)


def test_command_line(tmp_path):
    def run(*arguments):
        return subprocess.run([sys.executable, "pharmacy.py", "--db", str(tmp_path / "p.db"), "--today", "2026-12-01",
                               *arguments], capture_output=True, text=True)
    assert run("report", "low_stock").returncode == 1
    assert "sales" in run("build").stdout
    assert run("build").returncode == 1
    assert "in_stock" in run("report", "low_stock").stdout
