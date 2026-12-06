"""Exercise real catalogue products through simulated operations in a fresh database."""
from datetime import datetime, timezone
from pathlib import Path
import argparse
import csv
import hashlib
import json
import platform
import tempfile

from core import DomainError, RetailStore

ROOT = Path(__file__).resolve().parent


def run_scenario(shop):
    """Requires a newly initialized database; never run against an operational DB."""
    products = shop.products(1)
    if shop.list_sales(1) or len(products) < 6 or any(p['on_hand'] != 30 for p in products):
        raise ValueError('This scenario requires a fresh demo database with at least six products.')
    manager = shop.authenticate('manager', 'DemoAccess2026!')['id']
    cashier = shop.authenticate('cashier', 'DemoAccess2026!')['id']
    inventory = shop.authenticate('inventory', 'DemoAccess2026!')['id']
    a, b, c, d, e, f = [p['sku'] for p in products[:6]]
    steps = []

    def balance(sku, store=1):
        return next(p['on_hand'] for p in shop.products(store) if p['sku'] == sku)

    def blocked(name, function):
        before = shop.reconciliation()
        try:
            function()
        except DomainError as error:
            assert shop.reconciliation() == before
            steps.append({'operation': name, 'outcome': 'rejected_without_mutation', 'status': error.status, 'message': str(error)})
        else:
            raise AssertionError(f'{name} should have been rejected')

    initial = {str(s['id']): shop.dashboard(s['id']) for s in shop.stores()}
    basket = [{'sku': a, 'quantity': 25}, {'sku': b, 'quantity': 2}]
    sale = shop.sell(cashier, 1, basket, 'demo-sale-0001')
    assert balance(a) == 5 and balance(b) == 28
    steps.append({'operation': 'approved_sale', 'outcome': 'recorded', **sale})
    assert shop.sell(cashier, 1, basket, 'demo-sale-0001') == sale
    assert balance(a) == 5
    steps.append({'operation': 'identical_sale_retry', 'outcome': 'same_sale_no_second_stock_change', 'sale_id': sale['id']})
    blocked('changed_payload_same_key', lambda: shop.sell(cashier, 1, [{'sku': a, 'quantity': 1}], 'demo-sale-0001'))
    declined = shop.sell(cashier, 1, [{'sku': a, 'quantity': 3}], 'demo-decline-001', 'declined')
    assert balance(a) == 5
    steps.append({'operation': 'declined_payment', 'outcome': 'stock_unchanged', **declined})
    blocked('oversell', lambda: shop.sell(cashier, 1, [{'sku': a, 'quantity': 6}], 'demo-oversell-01'))
    refund = shop.return_items(manager, sale['id'], [{'sku': a, 'quantity': 2}], 'demo-refund-0001')
    assert balance(a) == 7
    steps.append({'operation': 'partial_return', 'outcome': 'original_price_refund_and_stock_restored', **refund})
    blocked('return_more_than_sold', lambda: shop.return_items(manager, sale['id'], [{'sku': a, 'quantity': 24}], 'demo-overreturn'))
    transfer = shop.dispatch_transfer(manager, 1, 2, c, 5, 'demo-transfer-01')
    assert balance(c) == 25 and balance(c, 2) == 20
    arrived = shop.receive_transfer(manager, transfer['id'], 'demo-arrival-01')
    assert balance(c, 2) == 25
    steps.append({'operation': 'transfer_dispatch_and_receipt', 'outcome': 'destination_changes_only_after_receipt', **arrived})
    blocked('second_transfer_receipt', lambda: shop.receive_transfer(manager, transfer['id'], 'demo-arrival-02'))
    pending_transfer = shop.dispatch_transfer(manager, 1, 2, d, 4, 'demo-transfer-02')
    steps.append({'operation': 'transfer_left_in_transit', 'outcome': 'destination_stock_unchanged', **pending_transfer})
    request = shop.request_replenishment(inventory, 1, a, 23, 'demo-replenish-01')
    received = shop.receive_replenishment(inventory, request['id'], 'demo-delivery-01')
    assert balance(a) == 30
    steps.append({'operation': 'replenishment_received', 'outcome': 'stock_restored_to_target', **received})
    blocked('second_replenishment_receipt', lambda: shop.receive_replenishment(inventory, request['id'], 'demo-delivery-02'))
    low_sale = shop.sell(cashier, 1, [{'sku': b, 'quantity': 24}], 'demo-sale-0002')
    assert balance(b) == 4
    open_request = shop.request_replenishment(inventory, 1, b, 26, 'demo-replenish-02')
    steps.append({'operation': 'low_stock_request_opened', 'outcome': 'awaiting_delivery', **open_request})
    blocked('duplicate_open_replenishment', lambda: shop.request_replenishment(inventory, 1, b, 26, 'demo-replenish-03'))
    shop.receive_stock(inventory, 1, e, 7, 'Demonstration delivery', 'demo-stock-receipt')
    shop.adjust_stock(manager, 1, f, -3, 'Demonstration count correction', 'demo-adjustment')
    blocked('cashier_stock_adjustment', lambda: shop.adjust_stock(cashier, 1, f, -1, 'Unauthorized demonstration', 'demo-denied-role'))
    blocked('cashier_other_store_sale', lambda: shop.sell(cashier, 2, [{'sku': a, 'quantity': 1}], 'demo-denied-store'))
    reconciliation = shop.reconciliation(actor_id=manager)
    assert reconciliation['status'] == 'passed'
    final = {str(s['id']): shop.dashboard(s['id']) for s in shop.stores()}
    expected_net = sale['total_pence'] + low_sale['total_pence'] - refund['total_pence']
    assert final['1']['net_sales_pence'] == expected_net
    assert final['1']['low_stock_count'] == 1 and final['1']['open_replenishments'] == 1
    assert final['1']['units_on_hand'] == initial['1']['units_on_hand'] - 31
    assert final['2']['units_on_hand'] == initial['2']['units_on_hand'] + 5
    return {'status': 'passed', 'scenario': 'simulated_operations_with_real_historical_catalogue',
            'created_utc': datetime.now(timezone.utc).isoformat(), 'python': platform.python_version(),
            'catalogue_products': len(products), 'source_catalogue_sha256': hashlib.sha256((ROOT / 'data/products.csv').read_bytes()).hexdigest(),
            'initial_dashboard': initial, 'final_dashboard': final, 'steps': steps,
            'selected_products': [{**p, 'final_store_1': balance(p['sku']), 'final_store_2': balance(p['sku'], 2)} for p in products[:6]],
            'reconciliation': reconciliation,
            'scope': 'Functional demonstration, not real retailer revenue, a live payment integration, performance test, or production certification.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'results/demo_report.json')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='retail-demo-') as folder:
        shop = RetailStore(Path(folder) / 'retail.sqlite3')
        shop.initialize(ROOT / 'data/products.csv')
        report = run_scenario(shop)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'reconciliation': report['reconciliation'], 'output': str(args.output)}, indent=2))


if __name__ == '__main__':
    main()
