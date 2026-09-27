from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import os
from werkzeug.security import generate_password_hash, check_password_hash
from database import (init_db, create_user, get_user_by_username, get_user_by_id,
                      get_routine, get_medications)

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


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
