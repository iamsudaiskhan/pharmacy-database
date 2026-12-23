# Pharmacy database

[![tests](https://github.com/iamsudaiskhan/pharmacy-database/actions/workflows/tests.yml/badge.svg)](https://github.com/iamsudaiskhan/pharmacy-database/actions/workflows/tests.yml)

A SQL database for a small 24-hour pharmacy: orders, batches, prescriptions, sales and shifts. The database itself refuses to sell expired medicine, to sell more than is left, or to hand out medicine without a prescription that covers it.

It uses SQLite and Python's standard library, so there is nothing to install.

```
$ python pharmacy.py build
$ python pharmacy.py report expiring_soon
Batches that expire within 90 days and still have stock.

medicine            batch_id  expiry_date  remaining  value
------------------  --------  -----------  ---------  -----
Paracetamol 500mg   204       2027-01-18   5          150
Insulin pen         211       2027-01-19   4          5800
Azithromycin 250mg  241       2027-01-23   44         14960
...
```

All the data is made up. The sample above was built with `--today 2026-12-01`.

## Tables

```mermaid
erDiagram
    supplier ||--o{ purchase_order : receives
    purchase_order ||--|{ purchase_order_item : lists
    medicine ||--o{ purchase_order_item : "ordered as"
    purchase_order_item ||--o{ batch : "arrives as"
    doctor ||--o{ prescription : writes
    customer ||--o{ prescription : has
    prescription ||--|{ prescription_item : lists
    medicine ||--o{ prescription_item : "prescribed as"
    customer |o--o{ sale : makes
    prescription |o--o{ sale : allows
    pharmacist ||--o{ sale : handles
    pharmacist ||--o{ shift : works
    sale ||--|{ sale_item : contains
    batch ||--o{ sale_item : "sold from"
```

## Design choices

- **Batches are separate from medicines.** One medicine can arrive many times with different expiry dates. `sell()` uses the batch that expires first.
- **Stock and totals are never stored.** Views work them out from deliveries and sales, so they cannot disagree with the records.
- **The rules live in the database.** Triggers check stock, dates and prescriptions, so a bad sale is refused whichever program sends it. A refused sale leaves nothing behind.
- **A sale keeps the price of that day.** Changing a price later does not change old sales.

## Reports

`python pharmacy.py report <name>` runs one of these from [`reports.sql`](reports.sql):

| Name | What it shows | SQL it uses |
|---|---|---|
| `low_stock` | medicines to reorder, not counting expired stock | view, `LEFT JOIN`, `HAVING` |
| `expiring_soon` | batches to sell in the next 90 days | view, date range |
| `monthly_sales` | sales per month and the change | CTE, `LAG` window function |
| `best_sellers` | top ten medicines and their share of sales | four-table join, subquery |
| `late_deliveries` | how often each supplier is late | conditional average |
| `unfilled_prescriptions` | medicine prescribed but not collected | CTE, `LEFT JOIN` |
| `uncovered_shifts` | shifts with no pharmacist | recursive CTE |

## Tests

```bash
pip install pytest
python -m pytest
```

The tests try to break each rule, check the reports on small cases worked out by hand, and compare a year of sales totals with a separate calculation in Python.

## Limits

It handles one pharmacy and has no web page or logins. There are no returns or refunds, and sales cannot be edited.

## Background

Started as a group project for a database course at Forman Christian College, written for SQL Server. This is my later version, rebuilt with batches, stock rules, new reports and tests.
