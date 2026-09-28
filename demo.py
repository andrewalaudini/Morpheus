"""A ready-made demo patient, recreated on startup.

Render's free plan wipes the SQLite file whenever the app restarts, so the demo
account is rebuilt every time. It only uses cached labels/rules (data/), so
startup never waits on the network. Set DEMO_PASSWORD to turn it on.
"""
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from database import (create_user, get_user_by_username, get_routine, save_routine,
                      get_medications, add_medication)

# A 70-year-old on six medications whose thyroid pill keeps clashing with her calcium
DEMO_ROUTINE = ('07:00', '08:00', '12:30', '18:30', '22:30')
DEMO_MEDS = [
    # (name shown, ingredient, dose, times per day)
    ('Synthroid', 'levothyroxine', '50 mcg', 1),
    ('Calcium carbonate', 'calcium carbonate', '500 mg', 2),
    ('Metformin', 'metformin', '500 mg', 2),
    ('Simvastatin', 'simvastatin', '20 mg', 1),
    ('Omeprazole', 'omeprazole', '20 mg', 1),
    ('Furosemide', 'furosemide', '20 mg', 1),
]


def seed_demo(username, password):
    if not get_user_by_username(username):
        create_user(username, generate_password_hash(password))
    user = get_user_by_username(username)  # re-read in case another worker created it first
    if not get_routine(user['id']):
        save_routine(user['id'], *DEMO_ROUTINE)
    if not get_medications(user['id']):
        # Started a while ago, so every time zone sees them as current
        start = (date.today() - timedelta(days=30)).isoformat()
        for name, ingredient, dose, times in DEMO_MEDS:
            add_medication(user['id'], name, None, ingredient, dose, times, start_date=start)
    return user
