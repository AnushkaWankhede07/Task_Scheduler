import sqlite3, os, socket
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, render_template_string, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.urandom(24)
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)
DB_NAME = "tasknexus_data.db"

# --- Database Helper (Simplifies all DB calls) ---
def db_op(sql, args=(), commit=False, one=False):
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(sql, args)
    if commit: conn.commit()
    rv = cur.fetchone() if one else cur.fetchall()
    conn.close()
    return rv

def init_db():
    db_op('''CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT, created_at TEXT)''', commit=True)
    db_op('''CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, user_id INTEGER, title TEXT, category TEXT, priority TEXT, deadline TEXT, is_completed INTEGER DEFAULT 0, created_at TEXT, FOREIGN KEY(user_id) REFERENCES users(id))''', commit=True)

# --- Decorator ---
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

# --- Shared Template Parts ---
COMMON_HEAD = """
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
<style>
    body { font-family: 'Segoe UI', system-ui, sans-serif; background: #f3f4f6; }
    .card-custom { border-radius: 16px; border:none; box-shadow: 0 4px 6px rgba(0,0,0,0.05); }
</style>
"""

# --- Routes ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = db_op('SELECT * FROM users WHERE username = ?', (request.form['username'].lower(),), one=True)
        if user and check_password_hash(user['password'], request.form['password']):
            session.update(user_id=user['id'], username=user['username'], permanent=True)
            return redirect(url_for('index'))
        flash('Invalid credentials.', 'danger')
    return render_template_string(AUTH_TEMPLATE, title="Welcome Back", btn="Login", is_login=True, head=COMMON_HEAD)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        try:
            db_op('INSERT INTO users (username, password, created_at) VALUES (?, ?, ?)', 
                  (request.form['username'].lower(), generate_password_hash(request.form['password']), datetime.now().strftime('%Y-%m-%d')), commit=True)
            flash('Account created! Login now.', 'success'); return redirect(url_for('login'))
        except: flash('Username exists.', 'danger')
    return render_template_string(AUTH_TEMPLATE, title="Join TaskNexus", btn="Sign Up", is_login=False, head=COMMON_HEAD)

@app.route('/logout')
def logout():
    session.clear(); flash('Logged out.', 'info'); return redirect(url_for('login'))

@app.route('/')
@login_required
def index():
    q, cat, sort = request.args.get('q', '').strip(), request.args.get('category', ''), request.args.get('sort', 'deadline')
    sql = "SELECT * FROM tasks WHERE user_id = ?"
    params = [session['user_id']]
    
    if q: sql += " AND title LIKE ?"; params.append(f'%{q}%')
    if cat: sql += " AND category = ?"; params.append(cat)
    
    order = "ORDER BY is_completed ASC, " + ("CASE priority WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END ASC" if sort == 'priority' else "CASE WHEN deadline IS NULL OR deadline = '' THEN 1 ELSE 0 END, deadline ASC")
    tasks = [dict(t) for t in db_op(f"{sql} {order}", params)]
    
    today = datetime.now().strftime('%Y-%m-%d')
    for t in tasks: t['is_overdue'] = (t['deadline'] < today and not t['is_completed']) if t['deadline'] else False

    all_t = db_op("SELECT is_completed FROM tasks WHERE user_id = ?", (session['user_id'],))
    pending = sum(1 for t in all_t if not t['is_completed'])
    return render_template_string(DASHBOARD_TEMPLATE, tasks=tasks, pending=pending, completed=len(all_t)-pending, session=session, head=COMMON_HEAD)

@app.route('/add', methods=['POST'])
@login_required
def add():
    if request.form['title']:
        db_op('INSERT INTO tasks (user_id, title, category, priority, deadline, created_at) VALUES (?,?,?,?,?,?)',
              (session['user_id'], request.form['title'], request.form.get('category'), request.form.get('priority'), request.form.get('deadline'), datetime.now().strftime('%Y-%m-%d')), commit=True)
        flash('Task added!', 'success')
    return redirect(url_for('index'))

@app.route('/toggle/<int:id>')
@login_required
def toggle(id):
    db_op('UPDATE tasks SET is_completed = NOT is_completed WHERE id = ? AND user_id = ?', (id, session['user_id']), commit=True)
    return redirect(url_for('index'))

@app.route('/delete/<int:id>')
@login_required
def delete(id):
    db_op('DELETE FROM tasks WHERE id = ? AND user_id = ?', (id, session['user_id']), commit=True)
    flash('Task deleted.', 'info'); return redirect(url_for('index'))

@app.route('/edit/<int:id>', methods=['GET', 'POST'])
@login_required
def edit(id):
    if request.method == 'POST':
        db_op('UPDATE tasks SET title=?, priority=?, deadline=? WHERE id=? AND user_id=?',
              (request.form['title'], request.form['priority'], request.form['deadline'], id, session['user_id']), commit=True)
        flash('Updated.', 'success'); return redirect(url_for('index'))
    task = db_op('SELECT * FROM tasks WHERE id=? AND user_id=?', (id, session['user_id']), one=True)
    return render_template_string(EDIT_TEMPLATE, task=task, head=COMMON_HEAD) if task else redirect(url_for('index'))

@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        db_op('UPDATE users SET password = ? WHERE id = ?', (generate_password_hash(request.form['new_password']), session['user_id']), commit=True)
        flash('Password updated.', 'success'); return redirect(url_for('index'))
    return render_template_string(PROFILE_TEMPLATE, session=session, head=COMMON_HEAD, joined=db_op('SELECT created_at FROM users WHERE id=?',(session['user_id'],), one=True)['created_at'])

# --- Templates (Minified but UI preserved) ---
AUTH_TEMPLATE = """<!DOCTYPE html><html><head>{{ head|safe }}<title>{{ title }}</title><style>
body{background:linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%);min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px}
.auth-card{background:rgba(255,255,255,0.95);padding:40px;border-radius:24px;width:100%;max-width:400px}
.logo-icon{font-size:3rem;background:-webkit-linear-gradient(#4f46e5,#7c3aed);-webkit-background-clip:text;-webkit-text-fill-color:transparent}
.form-control:focus{border-color:#7c3aed;box-shadow:0 0 0 4px rgba(124,58,237,0.1)}
.btn-primary{background:linear-gradient(to right,#4f46e5,#7c3aed);border:none;padding:12px;font-weight:600}
</style></head><body>
<div class="auth-card"><div class="text-center mb-4"><i class="fas fa-cube logo-icon"></i><h2 class="fw-bold">TaskNexus</h2><p class="text-muted">{{ title }}</p></div>
{% for c, m in get_flashed_messages(with_categories=true) %}<div class="alert alert-{{c}} py-2 small">{{m}}</div>{% endfor %}
<form method="POST"><div class="mb-3"><label class="small fw-bold text-muted">USERNAME</label><input type="text" name="username" class="form-control" required></div>
<div class="mb-4"><label class="small fw-bold text-muted">PASSWORD</label><input type="password" name="password" class="form-control" required></div>
<button class="btn btn-primary w-100">{{ btn }}</button></form>
<div class="text-center mt-4 pt-3 border-top"><p class="small text-muted">{% if is_login %}No account? <a href="/register" class="fw-bold" style="color:#7c3aed">Sign Up</a>{% else %}Has account? <a href="/login" class="fw-bold" style="color:#7c3aed">Login</a>{% endif %}</p></div></div></body></html>"""

DASHBOARD_TEMPLATE = """<!DOCTYPE html><html><head>{{ head|safe }}<title>Dashboard</title>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;600;700&display=swap" rel="stylesheet">
<style>
:root{--primary:#4f46e5;--bg:#f3f4f6;--card:#fff;--text:#111827} [data-theme="dark"]{--bg:#111827;--card:#1f2937;--text:#f9fafb}
body{background:var(--bg);color:var(--text);font-family:'Plus Jakarta Sans',sans-serif;padding-bottom:80px}
.navbar{background:var(--card);box-shadow:0 1px 3px rgba(0,0,0,0.1)} .stat-card{background:var(--card);border-radius:16px;padding:1.5rem;border:1px solid #e5e7eb}
.task-card{background:var(--card);border-radius:16px;padding:1.25rem;border:1px solid #e5e7eb;border-left:4px solid transparent}
.priority-high{border-left-color:#ef4444} .priority-medium{border-left-color:#f59e0b} .priority-low{border-left-color:#10b981}
.completed .task-title{text-decoration:line-through;color:#9ca3af} .fab{position:fixed;bottom:20px;right:20px;width:60px;height:60px;background:linear-gradient(135deg,#4f46e5,#7c3aed);color:white;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:1.5rem;border:none}
.badge-soft{padding:.35em .65em;font-size:.75em;border-radius:6px;font-weight:600} .bg-cat-Work{background:#e0e7ff;color:#4338ca} .bg-cat-Personal{background:#fce7f3;color:#be185d} .overdue-tag{color:#ef4444;font-weight:700;animation:pulse 2s infinite}
@keyframes pulse{50%{opacity:.6}} [data-theme="dark"] .form-control{background:#374151;border-color:#4b5563;color:#fff}
</style></head><body>
<nav class="navbar navbar-expand-lg sticky-top"><div class="container"><a class="navbar-brand fw-bold" href="#" style="color:#4f46e5"><i class="fas fa-cube me-2"></i>TaskNexus</a>
<div class="d-flex align-items-center ms-auto"><button class="btn btn-link nav-link me-3" onclick="toggleTheme()"><i class="fas fa-moon" id="theme-icon"></i></button>
<div class="dropdown"><a class="nav-link dropdown-toggle d-flex align-items-center" data-bs-toggle="dropdown"><div class="bg-primary text-white rounded-circle d-flex center fw-bold me-2" style="width:32px;height:32px;justify-content:center;align-items:center">{{ session['username'][0].upper() }}</div></a>
<ul class="dropdown-menu dropdown-menu-end shadow-sm border-0"><li><a class="dropdown-item" href="/profile">Settings</a></li><li><a class="dropdown-item text-danger" href="/logout">Logout</a></li></ul></div></div></div></nav>
<div class="container py-4">{% for c,m in get_flashed_messages(with_categories=true) %}<div class="alert alert-{{c}} alert-dismissible fade show">{{m}}<button class="btn-close" data-bs-dismiss="alert"></button></div>{% endfor %}
<div class="row g-3 mb-4"><div class="col-12 col-md-8"><h4 class="fw-bold">Hello, {{ session['username'] }}! 👋</h4><p class="text-muted">You have <strong class="text-primary">{{ pending }} tasks</strong> pending.</p></div>
<div class="col-6 col-md-2"><div class="stat-card text-center"><h3 class="fw-bold text-success mb-0">{{ completed }}</h3><small class="text-muted fw-bold">DONE</small></div></div>
<div class="col-6 col-md-2"><div class="stat-card text-center"><h3 class="fw-bold text-warning mb-0">{{ pending }}</h3><small class="text-muted fw-bold">PENDING</small></div></div></div>
<form class="row g-2 mb-4"><div class="col-md-6"><input name="q" class="form-control" placeholder="Search..." value="{{ request.args.get('q','') }}"></div>
<div class="col-6 col-md-3"><select name="category" class="form-select" onchange="this.form.submit()"><option value="">All Categories</option><option value="Work">Work</option><option value="Personal">Personal</option><option value="Shopping">Shopping</option></select></div>
<div class="col-6 col-md-3"><select name="sort" class="form-select" onchange="this.form.submit()"><option value="deadline">Sort: Date</option><option value="priority">Sort: Priority</option></select></div></form>
<div class="d-flex flex-column gap-3">{% for t in tasks %}<div class="task-card priority-{{ t.priority|lower }} {% if t.is_completed %}completed{% endif %}"><div class="d-flex gap-3">
<a href="/toggle/{{ t.id }}" class="btn btn-sm {% if t.is_completed %}btn-success{% else %}btn-outline-secondary{% endif %} rounded-circle" style="width:24px;height:24px;padding:0"><i class="fas fa-check" style="font-size:10px"></i></a>
<div class="flex-grow-1"><div class="d-flex justify-content-between"><h6 class="task-title fw-bold mb-1">{{ t.title }}</h6>
<div class="dropdown"><button class="btn btn-link text-muted p-0" data-bs-toggle="dropdown"><i class="fas fa-ellipsis-v"></i></button><ul class="dropdown-menu dropdown-menu-end shadow"><li><a class="dropdown-item" href="/edit/{{ t.id }}">Edit</a></li><li><a class="dropdown-item text-danger" href="/delete/{{ t.id }}">Delete</a></li></ul></div></div>
<div class="d-flex gap-2 align-items-center mt-1">{% if t.category %}<span class="badge-soft bg-cat-{{ t.category }}">{{ t.category }}</span>{% endif %}
{% if t.deadline %}<small class="text-muted {% if t.is_overdue %}overdue-tag{% endif %}"><i class="far fa-clock me-1"></i>{{ t.deadline }}</small>{% endif %}</div></div></div></div>{% else %}<div class="text-center py-5 text-muted">No tasks found.</div>{% endfor %}</div></div>
<button class="fab shadow" data-bs-toggle="modal" data-bs-target="#m"><i class="fas fa-plus"></i></button>
<div class="modal fade" id="m"><div class="modal-dialog modal-dialog-centered"><div class="modal-content border-0 shadow"><div class="modal-body">
<form action="/add" method="POST"><h5 class="fw-bold mb-3">New Task</h5><input type="text" name="title" class="form-control mb-3" placeholder="Title" required>
<div class="row g-2 mb-3"><div class="col-6"><select name="category" class="form-select"><option value="Work">Work</option><option value="Personal">Personal</option><option value="Shopping">Shopping</option></select></div>
<div class="col-6"><select name="priority" class="form-select"><option value="Medium">Medium</option><option value="High">High</option><option value="Low">Low</option></select></div></div>
<input type="date" name="deadline" class="form-control mb-3"><button class="btn btn-primary w-100">Add Task</button></form></div></div></div></div>
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js"></script>
<script>
function toggleTheme(){let b=document.body,t=b.getAttribute('data-theme')==='dark'?'light':'dark';b.setAttribute('data-theme',t);localStorage.setItem('t',t);updateIcon(t)}
function updateIcon(t){document.getElementById('theme-icon').className=t==='dark'?'fas fa-sun':'fas fa-moon'}
let s=localStorage.getItem('t');if(s){document.body.setAttribute('data-theme',s);updateIcon(s)}
</script></body></html>"""

EDIT_TEMPLATE = """<!DOCTYPE html><html><head>{{ head|safe }}<title>Edit</title><style>body{display:flex;align-items:center;justify-content:center;min-height:100vh} .box{background:#fff;padding:30px;border-radius:16px;width:100%;max-width:500px}</style></head>
<body><div class="box"><h4 class="mb-4 fw-bold">Edit Task</h4><form method="POST"><div class="mb-3"><label class="small text-muted fw-bold">TITLE</label><input name="title" class="form-control" value="{{ task.title }}" required></div>
<div class="row mb-4"><div class="col-6"><label class="small text-muted fw-bold">PRIORITY</label><select name="priority" class="form-select"><option value="High" {% if task.priority=='High' %}selected{% endif %}>High</option><option value="Medium" {% if task.priority=='Medium' %}selected{% endif %}>Medium</option><option value="Low" {% if task.priority=='Low' %}selected{% endif %}>Low</option></select></div>
<div class="col-6"><label class="small text-muted fw-bold">DATE</label><input type="date" name="deadline" class="form-control" value="{{ task.deadline }}"></div></div>
<div class="d-flex justify-content-between"><a href="/" class="btn btn-light">Cancel</a><button class="btn btn-primary px-4">Save</button></div></form></div></body></html>"""

PROFILE_TEMPLATE = """<!DOCTYPE html><html><head>{{ head|safe }}<title>Settings</title><style>body{padding:20px}.card{background:#fff;border-radius:16px;padding:2rem}</style></head>
<body><div class="container" style="max-width:600px"><div class="d-flex align-items-center mb-4"><a href="/" class="btn btn-light rounded-circle me-3"><i class="fas fa-arrow-left"></i></a><h4 class="mb-0 fw-bold">Profile</h4></div>
<div class="card text-center"><div class="bg-primary text-white rounded-circle d-flex center mx-auto mb-3" style="width:80px;height:80px;justify-content:center;align-items:center;font-size:2rem">{{ session['username'][0].upper() }}</div>
<h5>{{ session['username'] }}</h5><p class="text-muted small">Joined {{ joined }}</p><hr><form method="POST"><input type="password" name="new_password" class="form-control mb-3" placeholder="New Password" required><button class="btn btn-primary w-100">Update Password</button></form></div></div></body></html>"""

if __name__ == '__main__':
    init_db()
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=not os.environ.get("PORT"))