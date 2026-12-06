"""Rebuild a small, attributable product catalogue from UCI Online Retail.

The application reads the committed CSV and needs no data-download dependency.
Only rebuilding this historical catalogue requires openpyxl==3.1.5.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
from statistics import median
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
SOURCE_URL = "https://archive.ics.uci.edu/static/public/352/online+retail.zip"
DATASET_URL = "https://archive.ics.uci.edu/dataset/352/online+retail"
ARCHIVE_SHA256 = "f5385cbb54bbebf7196389109c6b0621faab0c304e3702548165e71c84aede8b"
WORKBOOK_SHA256 = "43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d"
HEADERS = ("InvoiceNo", "StockCode", "Description", "Quantity", "InvoiceDate", "UnitPrice", "CustomerID", "Country")
SKU_PATTERN = re.compile(r"[0-9]{5}[A-Z]{0,2}")
NON_PRODUCT_TERMS = re.compile(r"\b(POSTAGE|CARRIAGE|DISCOUNT|COMMISSION|CHARGES|MANUAL|AMAZON FEE)\b")
CATALOGUE_SIZE = 100


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def get_workbook(cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    archive = cache_dir / "online-retail.zip"
    if not archive.exists():
        temporary = archive.with_suffix(".download")
        try:
            with urlopen(SOURCE_URL, timeout=90) as source, temporary.open("wb") as target:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
            if sha256(temporary) != ARCHIVE_SHA256:
                raise ValueError("Official archive fingerprint changed; inspect before updating this protocol.")
            temporary.replace(archive)
        finally:
            temporary.unlink(missing_ok=True)
    if sha256(archive) != ARCHIVE_SHA256:
        raise ValueError("Cached archive fingerprint does not match the pinned source.")
    workbook = cache_dir / "Online Retail.xlsx"
    if not workbook.exists():
        with ZipFile(archive) as source:
            workbook.write_bytes(source.read("Online Retail.xlsx"))
    if sha256(workbook) != WORKBOOK_SHA256:
        raise ValueError("Workbook fingerprint does not match the pinned source.")
    return workbook


def build_catalogue(workbook_path: Path) -> tuple[list[dict], list[dict], dict]:
    try:
        import openpyxl
    except ImportError as exc:
        raise RuntimeError("Rebuilding requires: python -m pip install openpyxl==3.1.5") from exc
    book = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
    sheet = book["Online Retail"]
    source_rows = sheet.iter_rows(values_only=True)
    if tuple(next(source_rows)) != HEADERS:
        raise ValueError("Unexpected source workbook schema.")
    exclusions = Counter()
    stats = defaultdict(lambda: {"prices": [], "names": Counter(), "units": 0})
    dates = []
    total_rows = 0
    for row in source_rows:
        total_rows += 1
        invoice, stock_code, description, quantity, received, unit_price, _customer, country = row
        dates.append(received.date().isoformat())
        # Ordered filters partition every input row into one exclusion or eligibility.
        if country != "United Kingdom":
            exclusions["not_united_kingdom"] += 1
            continue
        if str(invoice).upper().startswith("C"):
            exclusions["cancellation_invoice"] += 1
            continue
        if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or quantity <= 0 or quantity != int(quantity):
            exclusions["nonpositive_or_invalid_quantity"] += 1
            continue
        price = Decimal(str(unit_price))
        if not price.is_finite() or price <= 0:
            exclusions["nonpositive_or_invalid_unit_price"] += 1
            continue
        sku = str(stock_code).strip().upper()
        if not SKU_PATTERN.fullmatch(sku):
            exclusions["non_catalogue_stock_code"] += 1
            continue
        name = " ".join(str(description or "").upper().split())
        if not name or NON_PRODUCT_TERMS.search(name):
            exclusions["missing_or_non_product_description"] += 1
            continue
        stats[sku]["prices"].append(price)
        stats[sku]["names"][name] += 1
        stats[sku]["units"] += int(quantity)
    book.close()
    eligible_lines = sum(len(value["prices"]) for value in stats.values())
    if total_rows != 541_909 or sum(exclusions.values()) + eligible_lines != total_rows:
        raise ValueError("Source row-count reconciliation failed.")
    ranked = sorted(stats, key=lambda sku: (-len(stats[sku]["prices"]), sku))[:CATALOGUE_SIZE]
    products, evidence = [], []
    for rank, sku in enumerate(ranked, start=1):
        value = stats[sku]
        name = sorted(value["names"], key=lambda candidate: (-value["names"][candidate], candidate))[0]
        midpoint = median(value["prices"])
        price_pence = int((midpoint * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if price_pence <= 0:
            raise ValueError(f"Nonpositive derived price for {sku}.")
        products.append({"sku": sku, "name": name, "price_pence": price_pence})
        evidence.append({"selection_rank": rank, "sku": sku, "eligible_sale_lines": len(value["prices"]),
                         "selected_name_lines": value["names"][name], "historical_units": value["units"],
                         "median_unit_price_gbp": str(midpoint), "price_pence": price_pence})
    products.sort(key=lambda item: item["sku"])
    assert len(products) == len({row["sku"] for row in products}) == CATALOGUE_SIZE
    audit = {"source_rows": total_rows, "source_date_min": min(dates), "source_date_max": max(dates),
             "ordered_exclusions": dict(sorted(exclusions.items())), "eligible_uk_sale_lines": eligible_lines,
             "eligible_product_codes": len(stats), "selected_products": len(products),
             "selected_product_sale_lines": sum(row["eligible_sale_lines"] for row in evidence),
             "row_partition_verified": True}
    return products, evidence, audit


def main(cache_dir: Path = ROOT / ".cache", output_dir: Path = ROOT / "data") -> dict:
    workbook = get_workbook(cache_dir)
    products, evidence, audit = build_catalogue(workbook)
    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "products.csv", ["sku", "name", "price_pence"], products)
    write_csv(output_dir / "product_evidence.csv", list(evidence[0]), evidence)
    provenance = {
        "dataset": "Online Retail", "creator": "Daqing Chen", "publication_year": 2015,
        "citation": "Chen, D. (2015). Online Retail [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5BW33.",
        "dataset_url": DATASET_URL, "doi": "https://doi.org/10.24432/C5BW33",
        "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "source_url": SOURCE_URL, "archive_sha256": ARCHIVE_SHA256, "workbook_sha256": WORKBOOK_SHA256,
        "source_currency": "GBP", "source_context": "Historical transactions from a UK non-store gift retailer; many customers were wholesalers.",
        "selection": {
            "eligible": "United Kingdom; invoice not beginning C; positive integral quantity; positive finite unit price; five-digit stock code with zero to two uppercase letters; nonempty normalized product description without excluded non-product terms.",
            "excluded_description_terms": NON_PRODUCT_TERMS.pattern,
            "ranking": "100 highest eligible sale-line counts by SKU; ties use ascending SKU. CSV rows are sorted by SKU.",
            "name": "Most frequent uppercase, whitespace-normalized description within eligible SKU lines; ties use ascending description.",
            "price": "Unweighted median positive unit price across eligible SKU lines, converted to integer GBP pence using Decimal ROUND_HALF_UP.",
            "duplicate_policy": "Source invoice-line records are retained, including apparent exact duplicates. The catalogue is a deterministic source-derived demonstration subset, not an estimate of unique demand.",
            "customer_policy": "CustomerID is never selected, aggregated, or exported. No customer data is included in public outputs.",
        },
        "audit": audit,
        "files": {name: {"sha256": sha256(output_dir / name)} for name in ["products.csv", "product_evidence.csv"]},
        "boundaries": [
            "Product codes and names are real source-derived data; derived median prices are historical reference values, not current prices or supplier quotations.",
            "Stores, opening stock, reorder points, users, customers, payments, and operational transactions in the application are demonstration fixtures or user-entered examples.",
            "Historical invoice quantities are not opening stock. Source invoices are not replayed into the application's stock ledger.",
            "No claim is made that the source retailer used this software or operated the application's demonstration branches.",
        ],
    }
    (output_dir / "provenance.json").write_text(json.dumps(provenance, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return provenance


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / ".cache")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    print(json.dumps(main(args.cache_dir, args.output_dir)["audit"], indent=2))
