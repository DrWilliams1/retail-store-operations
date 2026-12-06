# Retail Store Operations

**Joe B. Williams**

A working local retail application that connects checkout, returns, inventory, store transfers, and replenishment to one transaction ledger. It turns a retail systems analysis proposal into a demonstrable implementation with a browser interface, role permissions, reproducible data preparation, and automated checks.

The business question is straightforward: **can a store transaction change the right stock balances exactly once, leave a useful record, and remain consistent when a request fails or is repeated?**

The catalogue contains 100 real products derived from the [UCI Online Retail dataset](https://archive.ics.uci.edu/dataset/352/online+retail). The two stores, starting quantities, staff accounts, and operational transactions are simulated. Historical reference prices are in GBP; they are not current retail quotations. No customer identities or payment-card data are imported.

[Verification results](RESULTS.md) · [System design](DESIGN.md) · [Requirements and scope](REQUIREMENTS.md) · [Data provenance](data/provenance.json)

## What you can demonstrate

| Workflow | Business behavior |
| --- | --- |
| Checkout | Sell available stock, calculate totals in integer pence, and record a simulated approved or declined payment outcome. |
| Returns | A manager returns some or all remaining eligible quantities at the original sale price. Stock and refund totals change together. |
| Inventory | Inspect store balances, receive stock, record manager adjustments with a reason, and export an inventory CSV. |
| Store transfers | Dispatch from one store, hold the quantity in transit, and receive it once at the destination. |
| Replenishment | Identify low-stock products, create a request, and receive its quantity once. |
| Management review | Inspect sales, returns, stock changes, and an application audit trail in the same system. |

Role checks and stock rules run on the server. A hidden button is not treated as authorization. Repeated writes use request identifiers so a retry does not become a second sale, refund, or receipt. All three roles can see aggregate store dashboard totals; detailed sale history and receipts are limited to cashiers and managers, while transfer and replenishment workflows require inventory or manager access.

## Run it locally

Use Python 3.12 and the complete repository. No API key, paid service, model download, or GPU is needed. The published catalogue is enough to run the app; rebuilding it from the original workbook is optional.

Windows PowerShell:

```powershell
git clone https://github.com/DrWilliams1/retail-store-operations.git
cd retail-store-operations
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

On macOS or Linux, create the environment with `python3.12 -m venv .venv` and replace `.venv\Scripts\python` with `.venv/bin/python`.

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). On first launch, the app creates `.local/retail.sqlite3` with the catalogue, two demonstration stores (Riverside and Market Square), opening stock, and three accounts. Later launches preserve that database.

Riverside starts with 30 units per SKU and Market Square with 20. The initial low-stock level is 10 units; the suggested replenishment target is 30. All are demonstration settings, not values inferred from historical demand.

| Username | Password | Scope |
| --- | --- | --- |
| `cashier` | `DemoAccess2026!` | Checkout and permitted views for Store 1 |
| `inventory` | `DemoAccess2026!` | Stock receiving and replenishment for Store 1 |
| `manager` | `DemoAccess2026!` | Management operations across both stores |

These published credentials are for the local demonstration. The app is not configured as an internet-facing store service. Its private database and session secret are excluded from Git.

## Walk through a retail operation

On a fresh installation, use one product throughout this sequence:

1. Sign in as the cashier and sell 25 units with the approved demonstration outcome. Riverside's balance changes from 30 to 5; the receipt records the original unit price.
2. Try a declined checkout for one more unit. Riverside stays at 5.
3. Sign in as the manager and return two units from the approved sale. Riverside rises to 7; the refund uses the original price and remaining eligible quantity.
4. Dispatch two units from Riverside to Market Square. Riverside falls to 5 while Market Square remains at 20. Switch stores and confirm arrival; Market Square becomes 22.
5. Return to Riverside, create its suggested 25-unit replenishment request, and receive it. Riverside becomes 30. Review the resulting activity and stock records.

The app does not contact a payment processor, supplier, or customer. “Approved” and “declined” are demonstration outcomes, and recorded refunds do not move money.

## Verify the implementation

Run the test suite:

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

The recorded run passed **40 tests: 22 core tests and 18 HTTP workflow tests**. They cover transaction rollback, request retries, partial returns, concurrent purchase of the last unit, store permissions, and the main server-rendered workflows. The [saved test report](results/test_report.json) lists each passed test and fingerprints the tested source files. See [verification results](RESULTS.md) for the evidence and its limits.

Run the reproducible business demonstration:

```powershell
.venv\Scripts\python demo.py --output results/demo_report.json
```

The demonstration creates a fresh temporary database, checks operational behavior against expected balances, and writes [results/demo_report.json](results/demo_report.json). It does not alter your working app database. It uses simulated operations on the real derived catalogue. Automated tests establish the behaviors they exercise; they do not establish a production availability, capacity, or financial-return claim.

The committed scenario reconciles **200 inventory positions and 210 stock movements with zero failures**. It records two approved sales, one declined attempt, a partial return, completed and in-transit transfers, and received and open replenishment requests. [RESULTS.md](RESULTS.md) explains the final balances and what those checks establish.

## Real data, explicit simulation

The original UCI dataset records historical transactions for a UK non-store retailer. This project derives a compact product catalogue from eligible UK sale lines. Each published SKU has a source-derived description and a median historical unit price converted to integer pence. The preparation code records the exact source fingerprint and selection rules.

The application starts a **new simulated inventory ledger**. It does not treat historical invoice quantities as physical stock, import customers, or claim to recreate the source retailer's operations. Store identities and opening quantities are demonstration assumptions. See the provenance record and preparation code for the boundary between source data and application fixtures.

The source dataset is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Dataset attribution: Daqing Chen, *Online Retail*, UCI Machine Learning Repository, DOI [10.24432/C5BW33](https://doi.org/10.24432/C5BW33). Derived catalogue values retain that attribution; the MIT code license does not replace the dataset license. [Data notes](data/README.md) explain the filtering, price calculation, and optional source rebuild.

To rebuild the catalogue rather than use the committed CSV:

```powershell
.venv\Scripts\python -m pip install openpyxl==3.1.5
.venv\Scripts\python prepare_data.py
```

This downloads the official historical workbook into an ignored local cache, verifies its fingerprints, and reconstructs the derived data files. It does not replace products or transactions in an already initialized application database.

## Implementation choices and trade-offs

- **Flask and server-rendered pages:** a small application that can be inspected and run without a JavaScript build pipeline.
- **SQLite transactions:** sales, stock movements, return records, and their audit entries commit together. A single local database keeps the demonstration reproducible, while limiting write concurrency and deployment topology.
- **Integer pence:** line values and refunds avoid floating-point currency drift. Tax, promotions, discounts, and currency conversion are outside this version.
- **A stock movement ledger:** every supported stock-changing operation has a reason and business reference. Reconciliation checks stored balances against recorded movement totals.
- **Role and store permissions:** the application reloads the current user's permissions on the server and checks access to the relevant store.
- **Request identifiers:** repeated submissions can return the original result instead of applying the same operation twice. A reused identifier with a different payload is rejected.

This is an operational prototype with implemented controls, not a certified point-of-sale system. It does not implement real payment authorization, PCI certification, privileged-user MFA, encrypted database storage, offline checkout, customer CRM, or a production backup and recovery service. The original proposal's ROI estimates, uptime goals, eight-store baseline, and recovery targets remain unvalidated planning assumptions. [REQUIREMENTS.md](REQUIREMENTS.md) identifies what is implemented, partial, and deferred.

## Repository guide

| File or directory | Purpose |
| --- | --- |
| `app.py` | Local web application, sessions, forms, and user workflows |
| `core.py` | Business rules, permissions, transaction handling, and reconciliation |
| `schema.sql` | Relational tables, constraints, and indexes |
| `prepare_data.py` | Rebuild the derived catalogue from the official source |
| `data/` | Published catalogue and source/selection evidence |
| `demo.py` | Reproducible operational walkthrough with assertions |
| `verify.py` | Run tests and save a report tied to source-file fingerprints |
| `tests/` | Automated business-rule and web-boundary checks |
| `results/` | Saved demonstration evidence |
| `DESIGN.md` | Data flow, transaction boundaries, and design decisions |
| `REQUIREMENTS.md` | Traceability to the original analysis proposal |
| `RESULTS.md` | Verified behaviors, source-data evidence, and remaining limits |

## Project context

The starting point was a retail store management systems analysis covering inventory, POS, customer relationships, and reporting, informed by Scott Tilley's *Systems Analysis and Design*, 13th edition. This repository implements a focused operational slice and makes its behavior reviewable through code, data provenance, and executable checks. The original feasibility estimates and hypothetical stakeholder interviews are not presented as measured outcomes of this application.
