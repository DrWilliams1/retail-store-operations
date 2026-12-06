# Requirements and implementation scope

The original retail systems analysis proposed a wider system covering POS, inventory, CRM, loyalty, reporting, security, and enterprise interfaces. This implementation delivers the transaction and inventory core with a local browser interface. The table preserves the original requirement identifiers so a reviewer can see the gap between the proposal and delivered behavior.

**Implemented** means the described requirement is covered within this local demonstration. **Partial** means a useful subset is implemented and the remainder is stated. **Deferred** means no implementation or operational validation is claimed. A passing software test is not evidence of a deployment SLA, compliance certification, or realized financial benefit.

## Functional requirements

| ID | Original requirement | Status | Delivered behavior and remaining scope |
| --- | --- | --- | --- |
| FR-01 | Authentication and role permissions for cashier, inventory, manager, marketing, IT, and corporate roles | Partial | Server-side authentication, role checks, and store permissions for cashier, inventory, and manager. No user administration, marketing, IT, or corporate role workflow. |
| FR-02 | Central SKU master with price, tax category, barcode, status, and availability | Partial | Source-derived SKU, description, historical reference price, and store stock. No catalogue editor, tax-category engine, barcode hardware integration, or full product lifecycle. |
| FR-03 | Store stock updated by sales, returns, receipts, transfers, and adjustments | Implemented | Supported stock changes commit with their business records and movement ledger; negative stock is rejected. This is central local state, not offline multi-store synchronization. |
| FR-04 | Receiving with vendor/shipment, quantity, user, time, and exceptions | Partial | Receiving records quantities, actor, time, and reason. Supplier master, shipment-document matching, and discrepancy resolution are deferred. |
| FR-05 | Transfers with source/destination state and reconciliation | Implemented | Dispatch reduces source stock; receipt increases destination stock once. In-transit state is explicit. Partial shipment, carrier, and transit-loss workflows are deferred extensions. |
| FR-06 | Low-stock alerts and replenishment using configurable thresholds | Partial | Low-stock views and request/receive lifecycle. A full configurable purchasing policy, approval thresholds, supplier transmission, and purchase orders are deferred. |
| FR-07 | POS entry/scanning with subtotal, discounts, tax, and total | Partial | Item selection, quantity validation, integer-pence totals, and sale records. Tax, promotions, discount overrides, barcode devices, and receipt printers are deferred. |
| FR-08 | Payment-processor authorization and approved/declined outcomes | Partial | A clearly labeled payment simulator exercises approved and declined paths. No processor integration, real authorization, card fields, or settlement. |
| FR-09 | Returns/exchanges/refunds with configurable policy and approvals | Partial | Manager-only partial returns, original-price calculation, and over-return prevention. No external money movement, exchange flow, configurable return window, or tiered approval policy. |
| FR-10 | Stock and transaction history after sales, returns, voids, and adjustments | Partial | Sales, returns, receipts, transfers, and adjustments have linked movements. A separate void/reversal workflow is not implemented. |
| FR-11 | Customer profiles, contact/consent fields, and loyalty identity | Deferred | No customer records are imported or collected. |
| FR-12 | Authorized cross-store customer purchase and return history | Deferred | Sales history is operational; no customer identity or customer-linked history. |
| FR-13 | Loyalty status, balances, and checkout promotions | Deferred | No loyalty or promotion engine. |
| FR-14 | Store/chain sales dashboards by date, category, SKU, cashier, and tender | Partial | Operational sales/returns and store summaries. The full set of analysis dimensions and scheduled reporting is deferred. |
| FR-15 | Inventory dashboards with on-hand, low stock, transfers, adjustments, and exceptions | Partial | Store stock, low-stock indicators, transfer/replenishment state, and movement/audit visibility. Advanced exception detection is deferred. |
| FR-16 | Return, void, discount, and loss-prevention exception reports | Partial | Return and stock-change history with actors. No fraud inference, void/discount engine, loss model, or full approval exception reporting. |
| FR-17 | Customer frequency, preferences, and loyalty analytics | Deferred | No customer analytics or inferred preferences. |
| FR-18 | Accounting/digital-channel integration for sales, tax, and settlement | Deferred | An inventory CSV export supports inspection, but it is not the specified sales/tax/settlement integration. No accounting connector or digital-channel synchronization. |

## Non-functional requirements

| ID | Original target | Status | Evidence boundary |
| --- | --- | --- | --- |
| NFR-01 | At least 95% of normal POS/inventory requests within 3 seconds | Not validated | Functional checks do not establish response-time percentiles under representative store load. |
| NFR-02 | 99.9% availability during planned operating periods | Not validated | Local development server; no hosted service or uptime observation. |
| NFR-03 | Eight stores/~75 users, scalable to three times the baseline | Not validated | Two simulated stores demonstrate separation. No representative multi-store capacity test or architecture-scale claim. |
| NFR-04 | Applicable PCI DSS controls and minimized card exposure | Deferred integration | No card collection or real payment processing. Absence of card fields is not a PCI compliance assessment. |
| NFR-05 | Least privilege, privileged MFA, encryption, and security logging | Partial | Server-side role/store checks, password hashing, sessions, anti-forgery forms, and business audit entries. MFA, TLS deployment, encrypted database storage, and centralized security monitoring are deferred. |
| NFR-06 | Learnable cashier/inventory workflows validated with users | Partial | Working browser workflows and documentation. No staff usability study or training-effectiveness claim. |
| NFR-07 | Transaction RPO 15 minutes and service RTO 4 hours | Not validated | Persistent local state is not a backup policy. No scheduled backup/recovery service or timed restore exercise. |
| NFR-08 | Documented interfaces/exports, monitoring, configuration, and change control | Partial | Readable business functions, schema, setup instructions, tests, and versioned source. No public integration API, production monitoring, or deployed change-management system. |

## Core use cases

**UC-01 — Process Sale:** the implemented path authenticates an authorized cashier/manager, validates product quantities and stock, uses stored prices, applies a simulated payment outcome, and commits the approved sale with stock movements and audit evidence. Declines and validation failures do not consume stock. Customer/loyalty linkage, tax, payment authorization, and device integration remain outside this slice.

**UC-02 — Create Replenishment Request:** an authorized inventory user or manager reviews stock and records a request. Duplicate open requests are blocked, as are requests when incoming transfers plus on-hand stock already cover the demo's 30-unit target. Receiving closes the request and updates stock once. Supplier APIs, purchase-order approval, configurable purchasing policies, and partial shipment handling remain future work.

## Business evaluation

The original feasibility document used hypothetical stakeholder interviews, constructed sample reports, and illustrative costs and benefits. This repository tests implementation behavior with source-derived catalogue data and simulated operations. It does not turn those planning assumptions into verified operational savings, retailer interviews, procurement quotes, or deployment results.

A practical pilot would first measure current stock discrepancy rates, checkout errors, return handling time, and reconciliation work. It would then test a controlled deployment with actual store processes and staff. Those measurements would support a later benefit assessment; they are not outcomes claimed here.
