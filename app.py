
import subprocess
import sys

# Auto install helper (single, clean)
def install_package(package, import_name=None):
    try:
        __import__(import_name or package)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", package])

# Ensure required packages
required_packages = [
    ("Flask", "flask"),
    ("Flask-Login", "flask_login"),
    ("Werkzeug", "werkzeug"),
    ("qrcode", "qrcode"),
    ("Pillow", "PIL"),
    ("waitress", "waitress")
]
for pkg, import_name in required_packages:
    install_package(pkg, import_name)

from flask import Flask, render_template, request, redirect, url_for, flash, abort, send_file
import sqlite3, io, base64, os, zipfile, glob
from datetime import datetime
from flask_login import LoginManager, login_user, logout_user, login_required, UserMixin, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import qrcode
import random

APP_TITLE = 'Wahab Textile POS'
DB_NAME = 'wahab_pos.db'

app = Flask(__name__)
app.secret_key = 'CHANGE_THIS_SECRET'

login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ---------- DB Helpers ----------
def get_conn():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def column_exists(conn, table, column):
    info = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(col['name'] == column for col in info)

def init_db():
    with get_conn() as conn:
        c = conn.cursor()
        c.execute(
            'CREATE TABLE IF NOT EXISTS records('
            'id INTEGER PRIMARY KEY AUTOINCREMENT,'
            'item TEXT NOT NULL,'
            'worker TEXT NOT NULL,'
            'worker_rate REAL NOT NULL,'
            'rate REAL DEFAULT 0,'
            'size TEXT,'
            'issue_date TEXT,'
            'return_date TEXT,'
            'colour TEXT,'
            'quantity INTEGER NOT NULL,'
            'total REAL NOT NULL,'
            'advance REAL DEFAULT 0,'
            'created_at DATETIME DEFAULT CURRENT_TIMESTAMP)'
        )
        # migrate if advance column missing in existing DB
        if not column_exists(conn, 'records', 'advance'):
            try:
                c.execute('ALTER TABLE records ADD COLUMN advance REAL DEFAULT 0')
            except Exception:
                pass

        c.execute(
            'CREATE TABLE IF NOT EXISTS users('
            'id INTEGER PRIMARY KEY AUTOINCREMENT,'
            'username TEXT UNIQUE NOT NULL,'
            'password_hash TEXT NOT NULL,'
            'role TEXT NOT NULL DEFAULT "user",'
            'created_at DATETIME DEFAULT CURRENT_TIMESTAMP)'
        )
        # seed users
        row = c.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if not row:
            c.execute('INSERT INTO users(username, password_hash, role) VALUES(?,?,?)',
                      ('admin', generate_password_hash('wahab1233'), 'admin'))
        row2 = c.execute("SELECT id FROM users WHERE username='staff'").fetchone()
        if not row2:
            c.execute('INSERT INTO users(username, password_hash, role) VALUES(?,?,?)',
                      ('staff', generate_password_hash('staff123'), 'user'))
        conn.commit()

class User(UserMixin):
    def __init__(self, row):
        self.id = row['id']
        self.username = row['username']
        self.role = row['role']

@login_manager.user_loader
def load_user(user_id):
    with get_conn() as conn:
        row = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
        return User(row) if row else None

def roles_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if current_user.role not in roles:
                flash('Not allowed for your role.', 'warning')
                return redirect(url_for('index'))
            return fn(*args, **kwargs)
        return wrapper
    return decorator

# ---------- Utils ----------
def parse_float(s, default=None):
    try:
        return float(s)
    except:
        return default

def parse_int(s, default=None):
    try:
        return int(float(s))
    except:
        return default

def build_record(form):
    item = (form.get('item') or '').strip()
    worker = (form.get('worker') or '').strip()
    worker_rate = parse_float(form.get('worker_rate'))
    rate = parse_float(form.get('rate'), 0.0)
    size = (form.get('size') or '').strip()
    issue_date = (form.get('issue_date') or '').strip()
    return_date = (form.get('return_date') or '').strip()
    colour = (form.get('colour') or '').strip()
    quantity = parse_int(form.get('quantity'))
    advance = parse_float(form.get('advance'), 0.0)
    if not item or not worker:
        return None, 'Item & Worker required.'
    if worker_rate is None:
        return None, 'Worker rate incorrect.'
    if quantity is None:
        return None, 'Quantity incorrect.'
    total = round((worker_rate or 0.0) * (quantity or 0), 2)
    return (item, worker, worker_rate or 0.0, rate or 0.0, size, issue_date, return_date, colour, quantity or 0, total, advance or 0.0), None

# ---------- Auth ----------
@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        with get_conn() as conn:
            row = conn.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
        if row and check_password_hash(row['password_hash'], password):
            login_user(User(row))
            flash('Welcome '+username, 'success')
            return redirect(url_for('index'))
        flash('Invalid credentials', 'danger')
    return render_template('login.html', title=APP_TITLE)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out', 'info')
    return redirect(url_for('login'))

@app.route('/users', methods=['GET','POST'])
@roles_required('admin')
def users_admin():
    with get_conn() as conn:
        if request.method == 'POST':
            username = (request.form.get('username') or '').strip()
            password = request.form.get('password') or ''
            role = (request.form.get('role') or 'user').strip()
            if not username or not password:
                flash('Username & password required', 'danger')
            else:
                try:
                    conn.execute('INSERT INTO users(username, password_hash, role) VALUES(?,?,?)',
                                 (username, generate_password_hash(password), role))
                    conn.commit()
                    flash('User added', 'success')
                except sqlite3.IntegrityError:
                    flash('Username already exists', 'warning')
        rows = conn.execute('SELECT id, username, role, created_at FROM users ORDER BY id').fetchall()
    return render_template('users.html', title=APP_TITLE, users=rows)

# ---------- Core ----------
@app.route('/')
@login_required
def index():
    q = request.args.get('q','').strip()
    with get_conn() as conn:
        if q:
            like = f'%{q}%'
            rows = conn.execute('SELECT id, item, worker, worker_rate, rate, size, issue_date, return_date, colour, quantity, total, COALESCE(advance,0.0) as advance FROM records WHERE item LIKE ? OR worker LIKE ? OR colour LIKE ? ORDER BY id DESC', (like, like, like)).fetchall()
        else:
            rows = conn.execute('SELECT id, item, worker, worker_rate, rate, size, issue_date, return_date, colour, quantity, total, COALESCE(advance,0.0) as advance FROM records ORDER BY id DESC').fetchall()
    total_sum = sum([(r['total'] or 0) for r in rows])
    return render_template('index.html', title=APP_TITLE, rows=rows, total_sum=total_sum, q=q)

@app.route('/new', methods=['GET','POST'])
@login_required
def new_record():
    if request.method == 'POST':
        data, err = build_record(request.form)
        if err:
            flash(err, 'danger')
            return render_template('form.html', title=APP_TITLE, form=request.form, mode='new')
        with get_conn() as conn:
            conn.execute('INSERT INTO records(item,worker,worker_rate,rate,size,issue_date,return_date,colour,quantity,total,advance) VALUES(?,?,?,?,?,?,?,?,?,?,?)', data)
            conn.commit()
        flash('Record added', 'success')
        return redirect(url_for('index'))
    return render_template('form.html', title=APP_TITLE, form={}, mode='new')

@app.route('/edit/<int:rid>', methods=['GET','POST'])
@roles_required('admin')
def edit_record(rid):
    with get_conn() as conn:
        row = conn.execute('SELECT id, item, worker, worker_rate, rate, size, issue_date, return_date, colour, quantity, total, COALESCE(advance,0.0) as advance FROM records WHERE id=?', (rid,)).fetchone()
        if not row:
            flash('Record not found', 'warning')
            return redirect(url_for('index'))
    if request.method == 'POST':
        data, err = build_record(request.form)
        if err:
            flash(err, 'danger')
            return render_template('form.html', title=APP_TITLE, form=request.form, mode='edit', rid=rid)
        with get_conn() as conn:
            conn.execute('UPDATE records SET item=?, worker=?, worker_rate=?, rate=?, size=?, issue_date=?, return_date=?, colour=?, quantity=?, total=?, advance=? WHERE id=?', (*data, rid))
            conn.commit()
        flash('Updated', 'success')
        return redirect(url_for('index'))
    return render_template('form.html', title=APP_TITLE, form=row, mode='edit', rid=rid)

@app.route('/delete/<int:rid>', methods=['POST'])
@roles_required('admin')
def delete_record(rid):
    with get_conn() as conn:
        conn.execute('DELETE FROM records WHERE id=?', (rid,))
        conn.commit()
    flash('Deleted', 'info')
    return redirect(url_for('index'))

# ---------- Receipt (Admin-only, Thermal 80mm) ----------
@app.route('/receipt/<int:rid>')
@roles_required('admin')
def receipt(rid):
    with get_conn() as conn:
        r = conn.execute('SELECT id, item, worker, worker_rate, rate, size, issue_date, return_date, colour, quantity, total, COALESCE(advance,0.0) as advance FROM records WHERE id=?', (rid,)).fetchone()
        if not r:
            abort(404)
    bill_text = f"Wahab Textile\nNTN: Serial Voice Ho\nPhone: 0347-2259122\nBill#: {r['id']}\nDate: {datetime.now().strftime('%Y-%m-%d %H:%M')}\nTotal: {r['total']}"
    img = qrcode.make(bill_text)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    qr_b64 = base64.b64encode(buf.getvalue()).decode('utf-8')
    return render_template('receipt_thermal.html', r=r, qr_b64=qr_b64, now=datetime.now())

# ---------- Item Report (Group by Worker) ----------
@app.route('/item_report')
@login_required
def item_report():
    date_from = request.args.get('date_from','').strip()
    date_to = request.args.get('date_to','').strip()
    item_like = request.args.get('item','').strip()
    worker = request.args.get('worker', '').strip()

    sql = 'SELECT id, item, worker, worker_rate, rate, size, issue_date, return_date, colour, quantity, total, COALESCE(advance,0.0) as advance FROM records'
    params = []
    clauses = []
    if date_from:
        clauses.append('issue_date >= ?'); params.append(date_from)
    if date_to:
        clauses.append('issue_date <= ?'); params.append(date_to)
    if item_like:
        clauses.append('item LIKE ?'); params.append(f'%{item_like}%')
    if worker:
        clauses.append('worker = ?'); params.append(worker)
    if clauses:
        sql += ' WHERE ' + ' AND '.join(clauses)
    sql += ' ORDER BY worker ASC, issue_date ASC, id ASC'

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    grouped = {}
    for r in rows:
        w = r['worker']
        if w not in grouped:
            grouped[w] = {'rows': [], 'qty': 0, 'total': 0.0}
        grouped[w]['rows'].append(r)
        grouped[w]['qty'] += (r['quantity'] or 0)
        grouped[w]['total'] += (r['total'] or 0.0)

    return render_template('item_report_worker.html', title=APP_TITLE, grouped=grouped, date_from=date_from, date_to=date_to, item=item_like)

# ---------- Print Worker (Thermal style) ----------
@app.route('/print_worker')
@login_required
def print_worker():
    # Filters
    worker = request.args.get('worker','').strip()
    date_from = request.args.get('date_from','').strip()
    date_to = request.args.get('date_to','').strip()
    item_like = request.args.get('item','').strip()

    sql = 'SELECT id, item, worker, worker_rate, rate, size, issue_date, return_date, colour, quantity, total, COALESCE(advance,0.0) as advance FROM records WHERE 1=1'
    params = []
    if worker:
        sql += ' AND worker = ?'; params.append(worker)
    if date_from:
        sql += ' AND issue_date >= ?'; params.append(date_from)
    if date_to:
        sql += ' AND issue_date <= ?'; params.append(date_to)
    if item_like:
        sql += ' AND item LIKE ?'; params.append(f'%{item_like}%')
    sql += ' ORDER BY issue_date ASC, id ASC'

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    total_qty = sum([(r['quantity'] or 0) for r in rows]) if rows else 0
    total_amt = sum([(r['total'] or 0.0) for r in rows]) if rows else 0.0
    total_adv = sum([(r['advance'] if 'advance' in r.keys() else 0.0) for r in rows]) if rows else 0.0

    # Random 7-digit NTN per print
    ntn = str(random.randint(1000000, 9999999))
    now = datetime.now().strftime('%d-%m-%Y %H:%M')

    return render_template('print_worker.html',
                           title='Worker Slip',
                           worker=worker or 'All',
                           rows=rows,
                           total_qty=total_qty,
                           total_amt=total_amt, total_adv=total_adv, net_amt=(total_amt - total_adv),
                           ntn=ntn,
                           now=now,
                           date_from=date_from, date_to=date_to, item=item_like)

# ---------- Admin Backup ----------
@app.route('/admin/backup')
@roles_required('admin')
def backup():
    # Only admins allowed
    os.makedirs("backups", exist_ok=True)
    # Find all .db files in project
    db_files = glob.glob("*.db")
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    filename = f"backup_{timestamp}.zip"
    filepath = os.path.join("backups", filename)

    # Create zip in memory and save to backups folder
    mem_zip = io.BytesIO()
    with zipfile.ZipFile(mem_zip, 'w') as zf:
        for db in db_files:
            zf.write(db)
    with open(filepath, "wb") as f:
        f.write(mem_zip.getvalue())

    # Reset pointer for sending to browser
    mem_zip.seek(0)
    return send_file(mem_zip, mimetype='application/zip', as_attachment=True, download_name=filename)

if __name__ == '__main__':
    init_db()
    try:
        from waitress import serve
        print('🚀 Wahab Textile POS running on http://127.0.0.1:5000')
        serve(app, host='0.0.0.0', port=5000)
    except Exception:
        # Fallback to Flask dev server
        app.run(host='0.0.0.0', port=5000, debug=False)
