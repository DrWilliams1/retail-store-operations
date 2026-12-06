# Real product data, demonstration operations

The application starts with **100 real product codes and names** derived from Daqing Chen's [Online Retail dataset at UCI](https://archive.ics.uci.edu/dataset/352/online+retail). The source contains historical invoice lines from a UK online gift retailer, covering 1 December 2010 through 9 December 2011. It is not a current inventory feed or a record of the demonstration stores.

Citation: Chen, D. (2015). *Online Retail* [Dataset]. UCI Machine Learning Repository. [https://doi.org/10.24432/C5BW33](https://doi.org/10.24432/C5BW33).

UCI distributes the source under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). The derived CSV files retain that attribution and license. The project's code license does not replace the source-data license. Changes include filtering, selecting 100 products, normalizing descriptions, and deriving one reference price per product.

## What is real and what is simulated

| Item | Origin |
| --- | --- |
| Product SKU and description | Actual source invoice records, selected and normalized as described below |
| Reference price | Median historical positive unit price for that SKU among eligible source lines; expressed as integer GBP pence |
| Branches, opening stock and reorder points | Explicit demonstration assumptions; absent from this source dataset |
| Application users, customers and transactions | Demonstration fixtures or examples entered while using the application |
| Payment approval or decline | Simulated application workflow, not a real payment authorization |

The derived prices are historical reference values, **not current prices, supplier quotations, or tax guidance**. Quantities sold in old invoices do not determine opening stock. Source invoices are not replayed into the application's operational stock ledger. The dataset's original `CustomerID` values are never exported or used to seed application customers. No source customer contact information is included.

## Reproduce the catalogue

The committed catalogue works without downloading the original workbook. To rebuild it from the official source:

```bash
python -m pip install openpyxl==3.1.5
python prepare_data.py
```

The script downloads the approximately 24 MB official archive into `.cache/`, verifies both archive and workbook fingerprints, and reconstructs the three derived data files. `--cache-dir` and `--output-dir` can point to alternative folders. The archive and workbook remain local and are not part of the published repository.

The ordered eligibility filters are:

1. Country is `United Kingdom`.
2. Invoice number does not start with `C`, UCI's cancellation marker.
3. Quantity is a positive integer and unit price is positive and finite.
4. SKU is five digits with zero to two uppercase letters. This excludes non-product stock codes such as postage, manual entries, and fee codes.
5. The uppercase, whitespace-normalized description is nonempty and contains none of the non-product terms recorded in the provenance file.

The 100 SKUs with the most eligible invoice lines are selected, breaking ties by ascending SKU. For each SKU, the most frequent normalized description is used, breaking ties alphabetically. Price is the **unweighted median unit price across eligible invoice lines**, multiplied by 100 and rounded to the nearest penny using decimal half-up rounding. No binary floating-point arithmetic is used to round the published reference price. The catalogue itself is sorted by SKU.

Apparent exact duplicate source lines are retained: this is a reproducible demonstration catalogue, not an estimate of unique demand. Selection favors frequently recorded historical products and should not be interpreted as a representative modern product assortment. Code and description filters are pragmatic catalogue rules; they do not establish a complete retail product taxonomy.

## Reconciled source counts

| Outcome, in filter order | Invoice lines |
| --- | ---: |
| Source records | 541,909 |
| Excluded outside the UK | 46,431 |
| Excluded cancellation invoices | 7,856 |
| Excluded nonpositive or invalid quantities | 1,336 |
| Excluded nonpositive or invalid prices | 1,163 |
| Excluded non-catalogue stock codes | 1,152 |
| Excluded missing or non-product descriptions | 168 |
| Eligible UK sale lines | 483,803 |

These mutually exclusive exclusions plus eligible lines equal the source row count. The eligible set contains 3,782 product codes. The selected 100 products account for 91,538 eligible source lines. Their historical quantities in the evidence file are descriptive source counts and do not initialize inventory.

## Files

| File | Contents |
| --- | --- |
| `products.csv` | Minimal application input: `sku`, `name`, `price_pence` |
| `product_evidence.csv` | Selection rank, source line counts, most-frequent-name support, historical units, unrounded median, derived pence |
| `provenance.json` | Source citation/license, exact download URL and SHA-256 hashes, selection rules, count reconciliation and CSV fingerprints |

No endorsement or operational use of this application by the original retailer or UCI is implied.
