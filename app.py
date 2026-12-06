"""Local retail workflow demo. Run `python app.py` and open localhost:5000."""
from datetime import timedelta
from functools import wraps
from pathlib import Path
import csv
import io
import os
import re
import secrets
import time

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for
from core import DomainError, RetailStore

ROOT = Path(__file__).resolve().parent


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=ROOT / '.local' / 'retail.sqlite3', PRODUCTS_CSV=ROOT / 'data' / 'products.csv',
        MAX_CONTENT_LENGTH=64 * 1024, SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax', PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        TRUSTED_HOSTS=['localhost', '127.0.0.1', '[::1]'],
    )
    if config:
        app.config.update(config)
    if not app.config.get('SECRET_KEY'):
        key_file = Path(app.config['DATABASE']).parent / '.session-key'
        key_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, 'w') as handle:
                handle.write(secrets.token_hex(32))
        app.config['SECRET_KEY'] = key_file.read_text().strip()
    shop = RetailStore(app.config['DATABASE'])
    shop.initialize(app.config['PRODUCTS_CSV'])
    app.extensions['retail'] = shop
    login_failures = {}

    @app.before_request
    def load_context():
        g.user = shop.get_user(session['user_id']) if 'user_id' in session else None
        if 'csrf_token' not in session:
            session['csrf_token'] = secrets.token_hex(32)
        if request.method == 'POST':
            token = request.form.get('csrf_token', '')
            if not token or not secrets.compare_digest(token, session['csrf_token']):
                abort(400, description='This form expired. Reload the page and try again.')

    @app.after_request
    def response_headers(response):
        response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'self'"
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.template_filter('money')
    def money(value):
        amount = int(value or 0)
        sign = '-' if amount < 0 else ''
        amount = abs(amount)
        return f'{sign}£{amount // 100:,}.{amount % 100:02d}'

    @app.context_processor
    def utilities():
        return {'csrf_token': session.get('csrf_token'), 'request_key': lambda: secrets.token_urlsafe(24)}

    def signed_in(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            if not g.user:
                return redirect(url_for('login'))
            return function(*args, **kwargs)
        return wrapped

    def integer(name, default=None):
        value = request.values.get(name, default)
        if not isinstance(value, str) or not re.fullmatch(r'-?\d{1,9}', value):
            raise DomainError(f'{name.replace("_", " ").capitalize()} must be a whole number.')
        return int(value)

    def context():
        stores = shop.stores(actor_id=g.user['id'])
        store_id = integer('store_id', str(g.user.get('store_id') or stores[0]['id']))
        chosen = next((s for s in stores if s['id'] == store_id), None)
        if chosen is None:
            raise DomainError('You do not have access to this store.', 403)
        return {'stores': stores, 'store': chosen, 'store_id': store_id}

    @app.errorhandler(DomainError)
    def domain_error(error):
        return render_template('error.html', message=str(error)), error.status

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'POST':
            identity = request.remote_addr or 'local'
            now = time.monotonic()
            attempts = [t for t in login_failures.get(identity, []) if now - t < 300]
            if len(attempts) >= 10:
                return render_template('login.html', error='Too many attempts. Wait five minutes and retry.'), 429
            user = shop.authenticate(request.form.get('username', ''), request.form.get('password', ''))
            if user:
                login_failures.pop(identity, None)
                session.clear()
                session.update(user_id=user['id'], csrf_token=secrets.token_hex(32))
                session.permanent = True
                return redirect(url_for('page', section='dashboard'))
            login_failures[identity] = attempts + [now]
            return render_template('login.html', error='Username or password did not match.'), 401
        return render_template('login.html')

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect(url_for('login'))

    @app.get('/')
    @signed_in
    def home():
        return redirect(url_for('page', section='dashboard'))

    @app.get('/<section>')
    @signed_in
    def page(section):
        if section not in {'dashboard', 'checkout', 'inventory', 'sales', 'transfers', 'replenishment', 'audit'}:
            abort(404)
        ctx = context()
        actor, sid = g.user['id'], ctx['store_id']
        if section in {'checkout', 'sales'} and g.user['role'] not in {'manager', 'cashier'}:
            raise DomainError('This view is available to cashiers and managers.', 403)
        if section == 'audit' and g.user['role'] != 'manager':
            raise DomainError('The activity log is available to managers.', 403)
        if section in {'transfers', 'replenishment'} and g.user['role'] not in {'manager', 'inventory'}:
            raise DomainError('This view requires an inventory or manager account.', 403)
        products = shop.products(sid, actor_id=actor)
        query = request.args.get('q', '').strip().casefold()
        matching = [p for p in products if query in (p['sku'] + ' ' + p['name']).casefold()]
        ctx.update(section=section, products=products, matching=matching, query=request.args.get('q', ''),
                   dashboard=shop.dashboard(sid, actor_id=actor),
                   sales=shop.list_sales(sid, actor_id=actor) if section in {'dashboard', 'sales'} and g.user['role'] != 'inventory' else [],
                   transfers=shop.transfers(sid, actor_id=actor) if section == 'transfers' else [],
                   replenishments=shop.replenishments(sid, actor_id=actor) if section == 'replenishment' else [],
                   audit=shop.audit_log(sid, actor_id=actor) if section == 'audit' else [])
        return render_template('workspace.html', **ctx)

    @app.get('/sales/<int:sale_id>')
    @signed_in
    def receipt(sale_id):
        if g.user['role'] not in {'manager', 'cashier'}:
            raise DomainError('Sales access is required.', 403)
        sale = shop.sale_details(sale_id, actor_id=g.user['id'])
        stores = shop.stores(actor_id=g.user['id'])
        selected = next(s for s in stores if s['id'] == sale['store_id'])
        return render_template('receipt.html', sale=sale, stores=stores, store=selected, store_id=sale['store_id'], section='sales')

    def selected_items():
        skus, quantities = request.form.getlist('sku'), request.form.getlist('quantity')
        if len(skus) != len(quantities) or len(skus) > 50:
            raise DomainError('Choose between one and fifty item lines.')
        items = []
        for sku, value in zip(skus, quantities):
            if not sku and value in {'', '0'}:
                continue
            if not re.fullmatch(r'\d{1,6}', value):
                raise DomainError('Item quantities must be whole numbers.')
            if int(value) == 0:
                continue
            items.append({'sku': sku, 'quantity': int(value)})
        if not items:
            raise DomainError('Add at least one item with a positive quantity.')
        return items

    @app.post('/actions/<action>')
    @signed_in
    def action(action):
        ctx = context()
        actor, sid = g.user['id'], ctx['store_id']
        key = request.form.get('idempotency_key', '')
        sku = request.form.get('sku', '')
        reason = request.form.get('reason', '')
        if action == 'sale':
            result = shop.sell(actor, sid, selected_items(), key, request.form.get('payment_outcome', 'approved'))
            return redirect(url_for('receipt', sale_id=result['id']))
        if action == 'return':
            sale_id = integer('sale_id')
            shop.return_items(actor, sale_id, selected_items(), key)
            flash('Return recorded. Stock and refund totals have been updated.', 'success')
            return redirect(url_for('receipt', sale_id=sale_id))
        destination = 'inventory'
        if action == 'receive':
            shop.receive_stock(actor, sid, sku, integer('quantity'), reason, key)
        elif action == 'adjust':
            shop.adjust_stock(actor, sid, sku, integer('delta'), reason, key)
        elif action == 'dispatch':
            shop.dispatch_transfer(actor, sid, integer('destination_store_id'), sku, integer('quantity'), key)
            destination = 'transfers'
        elif action == 'receive_transfer':
            shop.receive_transfer(actor, integer('transfer_id'), key)
            destination = 'transfers'
        elif action == 'request':
            shop.request_replenishment(actor, sid, sku, integer('quantity'), key)
            destination = 'replenishment'
        elif action == 'receive_request':
            shop.receive_replenishment(actor, integer('request_id'), key)
            destination = 'replenishment'
        else:
            abort(404)
        flash('Operation recorded successfully.', 'success')
        return redirect(url_for('page', section=destination, store_id=sid))

    @app.get('/export/inventory.csv')
    @signed_in
    def inventory_export():
        ctx = context()
        if g.user['role'] not in {'inventory', 'manager'}:
            raise DomainError('Inventory export requires an inventory or manager account.', 403)
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(['store', 'sku', 'product', 'price_pence', 'on_hand', 'reorder_level'])
        def safe(value):
            return "'" + value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')) else value
        for item in shop.products(ctx['store_id'], actor_id=g.user['id']):
            writer.writerow([safe(ctx['store']['name']), safe(item['sku']), safe(item['name']), item['price_pence'], item['on_hand'], item['reorder_level']])
        return Response(output.getvalue(), mimetype='text/csv', headers={'Content-Disposition': 'attachment; filename=inventory.csv'})

    return app


if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=5000, debug=False)
