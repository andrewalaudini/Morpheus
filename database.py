import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'morpheus.db')


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    db = get_db()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        -- One daily routine per user: wake, meals, bedtime, other events (JSON list)
        CREATE TABLE IF NOT EXISTS routines (
            user_id INTEGER PRIMARY KEY,
            wake_time TEXT DEFAULT '07:00',
            breakfast_time TEXT DEFAULT '08:00',
            lunch_time TEXT DEFAULT '12:30',
            dinner_time TEXT DEFAULT '18:30',
            bed_time TEXT DEFAULT '22:30',
            events_json TEXT DEFAULT '[]',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        -- The patient's prescription; it always overrides label defaults
        CREATE TABLE IF NOT EXISTS medications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            display_name TEXT NOT NULL,
            rxcui TEXT,
            ingredient TEXT,
            dose TEXT,
            times_per_day INTEGER DEFAULT 1,
            start_date TEXT,              -- YYYY-MM-DD, the patient's local date
            end_date TEXT,                -- last day of the course; NULL = ongoing
            weekday INTEGER,              -- 0 = Monday ... 6 = Sunday for once-a-week; NULL = daily
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        -- What actually happened to each planned dose (the patient's local date)
        CREATE TABLE IF NOT EXISTS dose_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            med_id INTEGER NOT NULL,
            day TEXT NOT NULL,             -- YYYY-MM-DD
            dose_index INTEGER NOT NULL,   -- 0 = first dose of the day
            status TEXT NOT NULL,          -- 'taken', 'late' or 'skipped'
            taken_time TEXT,               -- HH:MM, for taken and late
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (med_id) REFERENCES medications(id),
            UNIQUE(user_id, med_id, day, dose_index)
        );

        -- Symptoms the patient logged, with the label/FAERS check done at the time
        CREATE TABLE IF NOT EXISTS side_effect_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            symptom TEXT NOT NULL,
            severity TEXT,                 -- 'mild', 'moderate' or 'severe'
            occurred_at TEXT NOT NULL,     -- YYYY-MM-DDTHH:MM, the patient's local time
            note TEXT,
            result_json TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    ''')
    # Databases created before these columns existed
    existing = {row['name'] for row in db.execute('PRAGMA table_info(medications)')}
    for column in ('start_date TEXT', 'end_date TEXT', 'weekday INTEGER'):
        if column.split()[0] not in existing:
            db.execute(f'ALTER TABLE medications ADD COLUMN {column}')
    # Older rows stored "Synthroid (levothyroxine)"; the generic name is now shown separately
    db.execute("""
        UPDATE medications SET display_name = substr(display_name, 1, length(display_name) - length(ingredient) - 3)
        WHERE ingredient IS NOT NULL AND display_name LIKE '% (' || ingredient || ')'
    """)
    db.execute("""
        UPDATE medications SET display_name = upper(substr(display_name, 1, 1)) || substr(display_name, 2)
        WHERE display_name = lower(display_name)
    """)
    db.commit()
    db.close()


# ── USER FUNCTIONS ──

def create_user(username, password_hash):
    db = get_db()
    try:
        db.execute('INSERT INTO users (username, password_hash) VALUES (?, ?)', (username, password_hash))
        db.commit()
        user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        return dict(user)
    except sqlite3.IntegrityError:
        return None
    finally:
        db.close()


def get_user_by_username(username):
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    db.close()
    return dict(user) if user else None


def get_user_by_id(user_id):
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    db.close()
    return dict(user) if user else None


# ── ROUTINE FUNCTIONS ──

def get_routine(user_id):
    db = get_db()
    row = db.execute('SELECT * FROM routines WHERE user_id = ?', (user_id,)).fetchone()
    db.close()
    return dict(row) if row else None


def save_routine(user_id, wake_time, breakfast_time, lunch_time, dinner_time, bed_time):
    db = get_db()
    db.execute('''
        INSERT INTO routines (user_id, wake_time, breakfast_time, lunch_time, dinner_time, bed_time, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(user_id) DO UPDATE SET
            wake_time = excluded.wake_time,
            breakfast_time = excluded.breakfast_time,
            lunch_time = excluded.lunch_time,
            dinner_time = excluded.dinner_time,
            bed_time = excluded.bed_time,
            updated_at = excluded.updated_at
    ''', (user_id, wake_time, breakfast_time, lunch_time, dinner_time, bed_time))
    db.commit()
    db.close()


# ── MEDICATION FUNCTIONS ──

def add_medication(user_id, display_name, rxcui, ingredient, dose, times_per_day,
                   start_date=None, end_date=None, weekday=None):
    db = get_db()
    cur = db.execute(
        'INSERT INTO medications (user_id, display_name, rxcui, ingredient, dose, times_per_day, '
        'start_date, end_date, weekday) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (user_id, display_name, rxcui, ingredient, dose, times_per_day, start_date, end_date, weekday)
    )
    db.commit()
    med = db.execute('SELECT * FROM medications WHERE id = ?', (cur.lastrowid,)).fetchone()
    db.close()
    return dict(med)


def delete_medication(med_id, user_id):
    """Delete a medication and its dose history. Verifies ownership."""
    db = get_db()
    db.execute('DELETE FROM dose_logs WHERE med_id = ? AND user_id = ?', (med_id, user_id))
    cur = db.execute('DELETE FROM medications WHERE id = ? AND user_id = ?', (med_id, user_id))
    db.commit()
    db.close()
    return cur.rowcount > 0


# ── DOSE LOG FUNCTIONS ──

def log_dose(user_id, med_id, day, dose_index, status, taken_time=None):
    db = get_db()
    db.execute('''
        INSERT INTO dose_logs (user_id, med_id, day, dose_index, status, taken_time)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, med_id, day, dose_index) DO UPDATE SET
            status = excluded.status, taken_time = excluded.taken_time, created_at = CURRENT_TIMESTAMP
    ''', (user_id, med_id, day, dose_index, status, taken_time))
    db.commit()
    db.close()


def undo_dose(user_id, med_id, day, dose_index):
    db = get_db()
    db.execute('DELETE FROM dose_logs WHERE user_id = ? AND med_id = ? AND day = ? AND dose_index = ?',
               (user_id, med_id, day, dose_index))
    db.commit()
    db.close()


def get_dose_logs(user_id, day):
    db = get_db()
    rows = db.execute('SELECT * FROM dose_logs WHERE user_id = ? AND day = ?', (user_id, day)).fetchall()
    db.close()
    return [dict(r) for r in rows]

def get_medications(user_id):
    db = get_db()
    rows = db.execute(
        'SELECT * FROM medications WHERE user_id = ? ORDER BY created_at',
        (user_id,)
    ).fetchall()
    db.close()
    return [dict(r) for r in rows]



# ── SIDE-EFFECT LOG FUNCTIONS ──

def add_side_effect(user_id, symptom, severity, occurred_at, note, result_json):
    db = get_db()
    cur = db.execute(
        'INSERT INTO side_effect_logs (user_id, symptom, severity, occurred_at, note, result_json) VALUES (?, ?, ?, ?, ?, ?)',
        (user_id, symptom, severity, occurred_at, note, result_json)
    )
    db.commit()
    row = db.execute('SELECT * FROM side_effect_logs WHERE id = ?', (cur.lastrowid,)).fetchone()
    db.close()
    return dict(row)


def get_side_effects(user_id):
    db = get_db()
    rows = db.execute('SELECT * FROM side_effect_logs WHERE user_id = ? ORDER BY occurred_at DESC, id DESC',
                      (user_id,)).fetchall()
    db.close()
    return [dict(r) for r in rows]


def delete_side_effect(entry_id, user_id):
    db = get_db()
    cur = db.execute('DELETE FROM side_effect_logs WHERE id = ? AND user_id = ?', (entry_id, user_id))
    db.commit()
    db.close()
    return cur.rowcount > 0


if __name__ == '__main__':
    init_db()
    print('Database initialized.')
