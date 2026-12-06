# Verification results

The completed test run passed **40 tests: 22 business-core tests and 18 HTTP workflow tests**, with no failures, errors, or skipped tests. The [saved test report](results/test_report.json) lists the passed cases, runtime versions, and source-file SHA-256 fingerprints. The suite exercises both successful retail operations and failure paths. These are software verification results on a local demonstration; they do not measure business savings, staff productivity, service availability, or production capacity.

## Reproducible business scenario

The saved [demonstration report](results/demo_report.json) passed its assertions and final reconciliation using all **100 real catalogue products** in a fresh temporary database. Its 16 recorded checkpoints include a successful checkout, an identical retry, rejected overselling, a declined payment, a partial return, a completed transfer, stock left in transit, replenishment received, and a request still awaiting delivery. Invalid duplicate and unauthorized operations were rejected without mutation.

| Recorded outcome | Result |
| --- | ---: |
| Inventory positions | 200: 100 products in each of two stores |
| Stock movement records | 210, including 200 opening balances |
| Sale records | 3: 2 approved and 1 declined |
| Approved merchandise sales | £63.05 |
| Recorded partial refund | £3.90 |
| Net merchandise sales | £59.15 |
| Transfers | 2: 1 received and 1 still dispatched |
| Replenishment requests | 2: 1 received and 1 still open |
| Final reconciliation failures | 0 |

The declined attempt's £5.85 basket is recorded as declined and excluded from sales totals. The £3.90 return is an internal refund record; no payment service or bank transaction occurred.

| Store | Opening on-hand units | Final on-hand units | Final low-stock products | Final open replenishments |
| --- | ---: | ---: | ---: | ---: |
| Riverside | 3,000 | 2,969 | 1 | 1 |
| Market Square | 2,000 | 2,005 | 0 | 0 |

Four additional units remain in transit from Riverside to Market Square and are not counted in either store's on-hand stock. The remaining low-stock item has four units on hand and an open request for 26. The scenario deliberately leaves work outstanding so that a dashboard distinguishes stock that is available, in transit, and still requested.

Run it again without changing the working app database:

```bash
python demo.py --output results/demo_report.json
```

The result is an observed software scenario with simulated transactions. Its amounts and quantities are not historical retailer performance or realized business benefits.

## Automated checks

| Area | Verified behavior |
| --- | --- |
| Sale consistency | Integer-pence totals match stored prices; approved sales reduce stock; declined outcomes leave stock unchanged. |
| Atomic failure | A multi-item sale with insufficient stock rolls back the entire sale rather than applying only the available lines. |
| Input validation | Invalid quantities, empty baskets, and unknown products are rejected without a partial stock change. |
| Request retries | Identical requests produce one business operation; changed payloads conflict; current role and store permissions are checked on cached retries. |
| Returns | Partial returns cannot exceed the remaining sold quantity, require a manager, and use the original sale price even after a catalogue price change. |
| Stock adjustments | Receiving and corrections preserve nonnegative balances and recorded movement history. |
| Transfers | Dispatch reduces source stock; receipt changes destination stock once; same-store and insufficient-stock dispatches fail. |
| Replenishment | Duplicate open requests are blocked and a receipt cannot add stock twice; an incoming transfer covering the target prevents redundant replenishment. |
| Concurrent checkout | Two competing sales cannot both purchase the last remaining unit. |
| Reconciliation | Stored balances match the ledger in valid scenarios, and an out-of-band balance alteration is detected. |
| Persistent initialization | Starting an existing database does not replace its business records. |
| Web workflows | Checkout, receipts, partial returns, transfer arrival, and replenishment are exercised through HTTP requests. |
| Web access boundaries | Login, logout, role/store scope, session/anti-forgery behavior, trusted hosts, exports, and response protections are checked. |

The test implementations are in [test_core.py](tests/test_core.py) and [test_web.py](tests/test_web.py). Reproduce the suite from the complete repository:

```bash
python -m unittest discover -s tests -v
```

The test-suite duration is not a response-time benchmark. The concurrency check establishes one controlled last-unit outcome, not throughput at the original proposal's eight-store or 75-user scale.

The web checks use Flask's HTTP test client to submit forms and inspect server responses. They do not constitute an automated real-browser click test, JavaScript interaction test, mobile-device test, or accessibility audit. To regenerate the test report for your source version, run `python verify.py`.

## Data reconstruction evidence

The catalogue preparation processed **541,909 historical invoice lines**. Ordered exclusions left **483,803 eligible UK sale lines** and **3,782 product codes**. The deterministic selection retained 100 products supported by 91,538 eligible source lines. Source and output fingerprints, exclusion counts, and derivation rules are recorded in [data/provenance.json](data/provenance.json); per-product support is in [data/product_evidence.csv](data/product_evidence.csv).

These counts describe the historical source and derived catalogue. They are not application sales, current stock, unique shoppers, or estimates of present-day demand. The application's opening quantities and operations are simulated, and no source customer identifiers are imported.

## Interpretation

The delivered project demonstrates how a retail analysis can become testable transaction rules: sale and inventory updates remain consistent, retries avoid duplicate effects, stock moves through explicit states, and permissions are enforced on the server. The evidence supports those specific behaviors.

The original proposal also included real payment integration, tax and promotions, CRM and loyalty, privileged MFA, backup/recovery targets, availability targets, and chain-wide scaling assumptions. Those are not validated by these results. [REQUIREMENTS.md](REQUIREMENTS.md) records the delivered subset and remaining scope.
