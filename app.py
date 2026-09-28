from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import os
import re
from werkzeug.security import generate_password_hash, check_password_hash
from database import (init_db, create_user, get_user_by_username, get_user_by_id,
                      get_routine, save_routine, get_medications, add_medication, delete_medication)
import rxnorm
import extractor

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'morpheus_dev_secret_change_in_production')

init_db()


def get_current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    return get_user_by_id(user_id)


def require_login():
    if not session.get('user_id'):
        return jsonify({'error': 'Not logged in', 'redirect': '/login'}), 401
    return None


# ── AUTH ROUTES ──

@app.route('/')
def index():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    # New users set up their day first
    if not get_routine(session['user_id']):
        return redirect(url_for('setup'))
    return redirect(url_for('dashboard'))


@app.route('/login')
def login():
    if session.get('user_id'):
        return redirect(url_for('dashboard'))
    return render_template('login.html')


@app.route('/dashboard')
def dashboard():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return render_template('dashboard.html')


@app.route('/setup')
def setup():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return render_template('setup.html')


@app.route('/api/signup', methods=['POST'])
def signup():
    data = request.json
    username = data.get('username', '').strip()
    password = data.get('password', '').strip()
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    if len(username) < 3:
        return jsonify({'error': 'Username must be at least 3 characters'}), 400
    if len(password) < 6:
        return jsonify({'error': 'Password must be at least 6 characters'}), 400
    password_hash = generate_password_hash(password)
    user = create_user(username, password_hash)
    if not user:
        return jsonify({'error': 'Username already taken'}), 400
    session['user_id'] = user['id']
    session['username'] = user['username']
    return jsonify({'success': True, 'username': user['username']})


@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json
    username = data.get('username', '').strip()
    password = data.get('password', '').strip()
    user = get_user_by_username(username)
    if not user or not check_password_hash(user['password_hash'], password):
        return jsonify({'error': 'Invalid username or password'}), 401
    session['user_id'] = user['id']
    session['username'] = user['username']
    return jsonify({'success': True, 'username': user['username']})


@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'success': True})


@app.route('/api/me')
def me():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    return jsonify({'username': user['username'], 'user_id': user['id']})


@app.route('/api/dashboard')
def api_dashboard():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    return jsonify({
        'username': user['username'],
        'routine': get_routine(user['id']),
        'medications': get_medications(user['id']),
    })


# ── SETUP ROUTES ──

ROUTINE_FIELDS = ['wake_time', 'breakfast_time', 'lunch_time', 'dinner_time', 'bed_time']
DEFAULT_ROUTINE = {'wake_time': '07:00', 'breakfast_time': '08:00', 'lunch_time': '12:30',
                   'dinner_time': '18:30', 'bed_time': '22:30'}


def rule_summary(rules):
    """Short plain-language tags for what a label says, for the medication list."""
    if not rules:
        return []
    tags = []
    food = (rules.get('food') or {}).get('requirement')
    tags += {'with_food': ['with food'], 'empty_stomach': ['empty stomach'],
             'before_meal': ['before a meal']}.get(food, [])
    when = (rules.get('time_of_day') or {}).get('when')
    if when and when != 'any':
        tags.append(when)
    seps = [s for s in rules.get('separations') or [] if s.get('hours_before') or s.get('hours_after')]
    if seps:
        tags.append(f"keep apart from {len(seps)} {'thing' if len(seps) == 1 else 'things'}")
    return tags or ['no timing rule on label']


def med_with_rules(med):
    rules = extractor.load_cached_rules(med['ingredient'] or med['display_name'])
    return dict(med, rules_ready=rules is not None, rule_tags=rule_summary(rules))


@app.route('/api/routine', methods=['GET', 'POST'])
def api_routine():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    if request.method == 'GET':
        return jsonify(get_routine(user['id']) or DEFAULT_ROUTINE)
    data = request.json or {}
    values = [str(data.get(f, '')).strip() for f in ROUTINE_FIELDS]
    if not all(re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', v) for v in values):
        return jsonify({'error': 'Please fill in every time.'}), 400
    if values != sorted(values):
        return jsonify({'error': 'Times should go in order: wake, breakfast, lunch, dinner, bed.'}), 400
    save_routine(user['id'], *values)
    return jsonify({'success': True})


@app.route('/api/drugs/suggest')
def api_drug_suggest():
    if not session.get('user_id'):
        return jsonify({'error': 'Not logged in'}), 401
    try:
        return jsonify({'names': rxnorm.suggest(request.args.get('q', ''))})
    except Exception:
        return jsonify({'names': []})


@app.route('/api/medications', methods=['GET', 'POST'])
def api_medications():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    if request.method == 'GET':
        return jsonify({'medications': [med_with_rules(m) for m in get_medications(user['id'])]})

    data = request.json or {}
    name = data.get('name', '').strip()
    dose = data.get('dose', '').strip()
    try:
        times_per_day = int(data.get('times_per_day', 1))
    except (TypeError, ValueError):
        times_per_day = 0
    if not name:
        return jsonify({'error': 'Type a medication name.'}), 400
    if not 1 <= times_per_day <= 6:
        return jsonify({'error': 'Times per day should be between 1 and 6.'}), 400

    try:
        norm = rxnorm.normalize(name)
    except Exception:
        norm = None
    if not norm:
        return jsonify({'error': f'Could not find "{name}". Check the spelling or try the generic name.'}), 400
    ingredient = norm['ingredient']
    if any((m['ingredient'] or '') == ingredient for m in get_medications(user['id'])):
        return jsonify({'error': f'{ingredient.capitalize()} is already on your list.'}), 400

    # Read the label now (first time only), so the schedule is ready right away
    warning = None
    try:
        extractor.get_rules(ingredient)
    except Exception:
        warning = ("Morpheus couldn't read this drug's label, so it has no timing rules yet. "
                   "Ask your pharmacist when to take it.")
    display = name if name.lower() == ingredient else f'{name} ({ingredient})'
    med = add_medication(user['id'], display, norm['rxcui'], ingredient, dose, times_per_day)
    return jsonify({'medication': med_with_rules(med), 'warning': warning})


@app.route('/api/medications/<int:med_id>', methods=['DELETE'])
def api_delete_medication(med_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    if not delete_medication(med_id, user['id']):
        return jsonify({'error': 'Medication not found'}), 404
    return jsonify({'success': True})


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
