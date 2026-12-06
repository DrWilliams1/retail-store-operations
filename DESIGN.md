# System design

## Operational boundary

Retail Store Operations runs on one machine with a local browser interface and SQLite database. A real historical dataset supplies product references. The application generates its own demonstration stores, starting stock, accounts, and transactions.

The central invariant is that a completed business operation and its stock movements agree. A failed write must not leave a partial sale or a half-applied stock change. The supported write paths execute inside database transactions, with foreign keys and stock checks reinforcing application validation.

## Components

```mermaid
flowchart TD
    Browser["Local browser"] --> Web["Flask routes and sessions"]
    Web --> Core["Business rules and authorization"]
    Core --> DB["SQLite records and stock ledger"]
    Data["Derived UCI catalogue"] --> DB
```

The web layer translates form input into business requests. The core validates identity, role, store access, quantities, current state, and request identifiers. The database stores both the resulting business record and its inventory movements. A browser request cannot supply a trusted role or override a catalogue price.

## Sale and return consistency

A sale calculates its line values from the stored catalogue. Amounts use integer pence. Approved demonstration outcomes create sale records and reduce inventory together. Declined outcomes do not consume stock. Multiple-item sales must either complete as one transaction or leave all balances unchanged.

The recorded line price is the basis for a later refund, even if the catalogue price changes. Each return checks the original sold quantity less quantities already returned. Repeating a return request must not add stock or refund value again. The prototype models returned units as available stock; it does not implement quarantine, damaged-return grading, or external settlement.

## Store transfers

```mermaid
stateDiagram-v2
    [*] --> InTransit: Dispatch and reduce source
    InTransit --> Received: Receive and increase destination
    Received --> [*]
```

Stock in transit belongs to neither store's on-hand balance. Dispatch reduces the source inside a transaction; receipt increases the authorized destination inside another transaction. Receiving the same transfer again cannot create additional stock. This version does not model partial shipments, carrier tracking, transfer cancellations, or transit loss.

## Replenishment and adjustments

Low-stock views support a request-and-receive workflow. The demo flags balances below 10 units and suggests a quantity that would bring on-hand stock to 30. These values are demonstration rules, not demand forecasts or optimized purchasing thresholds. Creating a replenishment request does not change stock. Receipt increases stock and closes the request in one transaction. Duplicate open requests for the same store and product are rejected. A new request is also blocked when an incoming transfer plus current on-hand stock already covers the 30-unit target.

Direct receiving records a quantity and reason. A manager adjustment records a signed stock change and explanation; the result cannot be negative. An adjustment is not evidence that an independent physical count occurred. Physical counting and approval procedures remain operational responsibilities outside the software demonstration.

## Retry behavior

Every supported write receives an idempotency key. The server stores a normalized request fingerprint with the completed result. A retry of the same operation and payload returns its prior result. Reusing the key for a different payload raises a conflict. A new key represents a new operation, so this mechanism does not deduplicate two intentionally different submissions.

Write transactions acquire the SQLite write lock before reading and changing stock. Conditional updates and constraints prevent an authorized request from reducing stock below zero. This design favors simple consistency for the local demonstration; it is not a claim that a single SQLite instance is the right deployment database for a large retail chain.

## Access and audit

The local demonstration has cashier, inventory, and manager accounts. Cashier and inventory accounts are assigned to Store 1. Managers can operate across both stores. Passwords are stored as hashes, and the server looks up the current account before applying business permissions.

Aggregate dashboard totals are available to all three roles within their store access. Detailed sales and receipts require cashier or manager access. Transfer and replenishment views and operations require inventory or manager access; dispatch, returns, adjustments, and the activity log are manager operations. Retrying a previously completed write still checks the actor's current role and store assignment before returning the cached response.

The web application uses session authentication and anti-forgery checks on state-changing forms. Business write functions also check actor, role, and store permissions before applying an operation. The web layer passes the authenticated actor to its read operations; offline scripts use the trusted local read helpers directly. Server-side templates escape displayed data.

Audit entries record supported business operations and their actors. The application does not offer an audit-edit workflow. However, the log is stored in the same local database and is not cryptographically tamper-proof or protected from a person who controls that database file. Failed-login monitoring, central log collection, incident response, privileged MFA, and production secret management require additional work.

## Data and reporting definitions

| Measure | Meaning in this application |
| --- | --- |
| On-hand quantity | Units recorded as available at a store after committed movements |
| In-transit quantity | Units dispatched but not yet received at their destination |
| Sale value | Sum of stored unit-price pence multiplied by approved sale quantities |
| Return value | Sum of original sale-price pence multiplied by accepted return quantities |
| Net sales | Approved sale value less recorded return value |
| Low stock | A product/store balance strictly below its reorder level; the demo starts at 10 units |

Sales and returns in the dashboard are application demonstrations, not the historical UCI retailer's revenue. The application does not compute tax liability, profit, margin, bank settlement, inventory valuation, or realized labor savings.

## Verification and limits

The test suite should exercise successful transactions and failure paths: insufficient stock, unauthorized roles and stores, malformed quantities, declined payments, replayed requests, changed payloads, excessive returns, duplicate receipts, and transfer conservation. The reproducible demo records expected and observed behavior on the shipped catalogue. Reconciliation compares stored balances with movement totals and checks business relationships.

These checks establish specific implementation behavior. Production readiness would additionally require a payment integration design, secure deployment and identity service, monitoring, backup/restore exercises, migration reconciliation, realistic load tests, accessibility and staff usability evaluation, and a measured rollout plan. The repository does not claim the original proposal's availability, recovery, scale, or ROI targets have been achieved.
