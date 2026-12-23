"""Build a pharmacy database with made-up data and run reports on it.

    python pharmacy.py build
    python pharmacy.py report low_stock
"""
import argparse
import random
import re
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
MEDICINES = [  # name, price, needs a prescription
    ("Paracetamol 500mg", 30, 0), ("Ibuprofen 400mg", 45, 0), ("Cetirizine 10mg", 60, 0),
    ("Loratadine 10mg", 70, 0), ("Antacid tablets", 55, 0), ("Cough syrup", 180, 0),
    ("Vitamin C 500mg", 120, 0), ("Oral rehydration salts", 25, 0), ("Zinc 20mg", 90, 0),
    ("Omeprazole 20mg", 150, 0), ("Amoxicillin 250mg", 210, 1), ("Azithromycin 250mg", 340, 1),
    ("Metformin 500mg", 130, 1), ("Amlodipine 5mg", 160, 1), ("Lisinopril 10mg", 190, 1),
    ("Atorvastatin 20mg", 260, 1), ("Salbutamol inhaler", 420, 1), ("Levothyroxine 50mcg", 170, 1),
    ("Losartan 50mg", 230, 1), ("Insulin pen", 1450, 1)]
CITIES = ["Lahore", "Karachi", "Quetta", "Islamabad", "Peshawar"]
SPECIALTIES = ["General practice", "Cardiology", "Endocrinology", "Paediatrics", "Chest medicine"]


def connect(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def create(path=":memory:"):
    db = connect(path)
    db.executescript((HERE / "schema.sql").read_text())
    return db


def sell(db, pharmacist, day, medicine, quantity, customer=None, prescription=None, discount=0, payment="cash"):
    """Record a sale of one medicine, using the batches that expire first. All of it happens, or none."""
    batches = db.execute(
        "SELECT batch_id, remaining FROM batch_stock WHERE medicine_id = ? AND remaining > 0"
        " AND ? BETWEEN received_date AND expiry_date ORDER BY expiry_date, batch_id", (medicine, day)).fetchall()
    if sum(remaining for _, remaining in batches) < quantity:
        raise ValueError("not enough stock")
    price, = db.execute("SELECT price FROM medicine WHERE medicine_id = ?", (medicine,)).fetchone()
    with db:
        sale = db.execute("INSERT INTO sale VALUES (NULL, ?, ?, ?, ?, ?, ?)",
                          (pharmacist, customer, prescription, day, discount, payment)).lastrowid
        for batch, remaining in batches:
            taken = min(quantity, remaining)
            db.execute("INSERT INTO sale_item VALUES (?, ?, ?, ?)", (sale, batch, taken, price))
            quantity -= taken
            if quantity == 0:
                return sale


def fill(db, today, seed=1):
    """Add a year of made-up activity that ends on `today`."""
    rng = random.Random(seed)

    def day(offset):
        return (today + timedelta(days=offset)).isoformat()

    def add(table, rows):
        rows = list(rows)
        db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)

    with db:
        add("supplier", ((n, f"Supplier {n}", f"000-{n:04}") for n in range(1, 7)))
        add("medicine", ((n, name, price, rng.choice([40, 60, 80]), rx)
                         for n, (name, price, rx) in enumerate(MEDICINES, 1)))
        add("doctor", ((n, f"Doctor {n}", rng.choice(SPECIALTIES)) for n in range(1, 13)))
        add("customer", ((n, f"Customer {n}", rng.choice(CITIES)) for n in range(1, 121)))
        add("pharmacist", ((n, f"Pharmacist {n}") for n in range(1, 7)))
        for offset in range(-30, 7):
            on_duty = rng.sample(range(1, 7), 3)
            add("shift", ((who, day(offset), period) for who, period
                          in zip(on_duty, ("morning", "evening", "night")) if rng.random() > 0.15))

    # Every month each medicine is ordered from one supplier.
    for offset in range(-365, 0, 30):
        with db:
            for supplier in range(1, 7):
                wanted = [m for m in range(1, 21) if m % 6 + 1 == supplier]
                order = db.execute("INSERT INTO purchase_order VALUES (NULL, ?, ?, ?)",
                                   (supplier, day(offset), day(offset + 7))).lastrowid
                for medicine in wanted:
                    amount = rng.randint(12, 55)
                    db.execute("INSERT INTO purchase_order_item VALUES (?, ?, ?)", (order, medicine, amount))
                    arrives = offset + rng.randint(3, 8 + supplier // 3)
                    if arrives <= 0:
                        db.execute("INSERT INTO batch VALUES (NULL, ?, ?, ?, ?, ?)", (
                            order, medicine, day(arrives), day(arrives + rng.randint(40, 420)), amount))

    for offset in range(-350, 1):
        for _ in range(rng.randint(3, 9)):
            medicine, quantity = rng.randint(1, 20), rng.randint(1, 6)
            customer = rng.randint(1, 120)
            prescription = None
            if MEDICINES[medicine - 1][2]:
                with db:
                    prescription = db.execute("INSERT INTO prescription VALUES (NULL, ?, ?, ?)",
                                              (rng.randint(1, 12), customer, day(offset))).lastrowid
                    db.execute("INSERT INTO prescription_item VALUES (?, ?, ?)", (prescription, medicine, quantity))
                if rng.random() < 0.1:
                    continue  # the customer never collected it
            elif rng.random() < 0.4:
                customer = None
            try:
                sell(db, rng.randint(1, 6), day(offset), medicine, quantity, customer, prescription,
                     rng.choice([0, 0, 0, 5, 10]), rng.choice(["cash", "card"]))
            except ValueError:
                pass  # out of stock that day


def reports():
    """Name -> (description, SQL), read from reports.sql."""
    parts = re.split(r"^-- name: (\w+)\n", (HERE / "reports.sql").read_text(), flags=re.M)[1:]
    return {name: tuple(body.strip().removeprefix("-- ").split("\n", 1))
            for name, body in zip(parts[::2], parts[1::2])}


def report(db, name, today):
    cursor = db.execute(reports()[name][1], {"today": str(today)})
    return [column[0] for column in cursor.description], cursor.fetchall()


def show(headings, rows):
    table = [headings] + [["" if v is None else f"{v:,.0f}" if isinstance(v, float) and v == int(v) else str(v)
                           for v in row] for row in rows]
    widths = [max(map(len, column)) for column in zip(*table)]
    for line in table[:1] + [["-" * w for w in widths]] + table[1:]:
        print("  ".join(cell.ljust(w) for cell, w in zip(line, widths)).rstrip())


def main():
    parser = argparse.ArgumentParser(description="A small pharmacy database.")
    parser.add_argument("--db", default="pharmacy.db")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="create the database and fill it with made-up data")
    commands.add_parser("report", help="print a report").add_argument("name", choices=reports())
    args = parser.parse_args()

    exists = Path(args.db).exists()
    if args.command == "build":
        if exists:
            sys.exit(f"{args.db} already exists. Delete it first if you want a new one.")
        db = create(args.db)
        fill(db, args.today)
        print(f"Built {args.db}: {db.execute('SELECT COUNT(*) FROM sale').fetchone()[0]:,} sales.")
    else:
        if not exists:
            sys.exit(f"{args.db} not found. Run: python pharmacy.py build")
        db = connect(args.db)
        print(reports()[args.name][0], end="\n\n")
        show(*report(db, args.name, args.today))
    db.close()


if __name__ == "__main__":
    main()
