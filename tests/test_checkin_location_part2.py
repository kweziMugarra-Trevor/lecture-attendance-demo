import math
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import app as attendance_app


class StudentLocationCheckinTests(unittest.TestCase):
    ROOM_LAT = 1.2345


    ROOM_LON = 32.5432


    EARTH_RADIUS_M = 6_371_000.0


    def tearDown(self):
        attendance_app.ATTENDANCE_PUBLIC_URL = self.original_public_url
        self.temp.cleanup()


    def setUp(self):
        self.original_public_url = attendance_app.ATTENDANCE_PUBLIC_URL
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'gps-test.sqlite3'
        attendance_app.DB_PATH = str(self.db_path)
        attendance_app.init_db()
        attendance_app.init_student_tables()
        attendance_app.app.config.update(TESTING=True)
        self.client = attendance_app.app.test_client()
        self.token = attendance_app.ADMIN_TOKEN
        self.client.get(f'/admin/{self.token}')
        with self.client.session_transaction() as sess:
            self.admin_csrf = sess['_csrf']
        attendance_app.attempts.clear()
        self.room_id = self.save_room()
        self.sid = self.create_session(self.room_id)


    def database(self):
        con = sqlite3.connect(self.db_path, factory=attendance_app.ClosingSQLiteConnection)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        return con


    def save_room(self):
        response = self.client.post(f'/admin/{self.token}/rooms/save', data={
            'room_id': '', 'name': 'Synthetic Test Room',
            'latitude': str(self.ROOM_LAT), 'longitude': str(self.ROOM_LON),
            'accuracy': '5', 'captured_at': '2026-12-10T06:00:00.000Z',
            'confirm_location': 'yes', 'csrf_token': self.admin_csrf,
        })
        self.assertEqual(response.status_code, 302)
        with self.database() as con:
            return con.execute('SELECT id FROM rooms').fetchone()['id']


    def create_session(self, room_id):
        response = self.client.post(f'/admin/{self.token}', data={
            'programme': 'Synthetic programme', 'unit': 'Synthetic unit',
            'unit_code': 'TEST 1', 'lecturer': 'Test lecturer',
            'coordinator': 'Test coordinator', 'lecture_date': '2026-12-10',
            'semester': 'Semester 1', 'start_time': '09:00', 'end_time': '10:00',
            'room_id': room_id, 'csrf_token': self.admin_csrf,
        })
        self.assertEqual(response.status_code, 302)
        return response.location.rsplit('/', 1)[-1]


    def current_payload(self, number='SYN-1', **overrides):
        with self.client.session_transaction() as sess:
            csrf = sess['_csrf']
        payload = {
            'student_name': 'Synthetic Student', 'student_number': number,
            'latitude': str(self.ROOM_LAT), 'longitude': str(self.ROOM_LON),
            'location_timestamp': str(time.time() * 1000), 'csrf_token': csrf,
        }
        payload.update(overrides)
        return payload


    def prepare_student(self, number):
        from werkzeug.security import generate_password_hash
        number_key = ''.join(number.split()).casefold()
        with self.database() as con:
            con.execute('INSERT OR IGNORE INTO students(student_number,number_key,student_name,email,email_key,password_hash,email_verified_at,created_at) VALUES(?,?,?,?,?,?,?,?)',
                        (number, number_key, 'Synthetic Student', number_key+'@student.example', number_key+'@student.example', generate_password_hash('synthetic-test-password', method='scrypt'), 'test', 'test'))
        self.client.get(f'/join/{self.sid}')
        with self.client.session_transaction() as sess:
            csrf = sess['_csrf']
        self.client.post(f'/join/{self.sid}', data={'pin': attendance_app.code_for(self.sid), 'csrf_token': csrf})
        self.client.get(f'/join/{self.sid}/account')
        with self.client.session_transaction() as sess:
            csrf = sess['_csrf']
        self.client.post(f'/join/{self.sid}/login', data={'student_number': number, 'password': 'synthetic-test-password', 'csrf_token': csrf})


    def submit(self, number='SYN-1', **overrides):
        self.prepare_student(number)
        return self.client.post(f'/join/{self.sid}/checkin', data=self.current_payload(number, **overrides))


    def test_missing_invalid_nonfinite_out_of_range_and_stale_location_fail_closed(self):
        now_ms = time.time() * 1000
        cases = [
            ('no fields', {'latitude': '', 'longitude': '', 'location_timestamp': ''}),
            ('missing latitude', {'latitude': ''}),
            ('missing longitude', {'longitude': ''}),
            ('missing timestamp', {'location_timestamp': ''}),
            ('NaN latitude', {'latitude': 'nan'}),
            ('infinite longitude', {'longitude': 'inf'}),
            ('latitude out of range', {'latitude': '90.00001'}),
            ('longitude out of range', {'longitude': '180.00001'}),
            ('NaN timestamp', {'location_timestamp': 'nan'}),
            ('stale timestamp', {'location_timestamp': str(now_ms - 61_000)}),
            ('future timestamp', {'location_timestamp': str(now_ms + 60_000)}),
            ('outside radius', {'latitude': str(self.ROOM_LAT + math.degrees(8.01 / self.EARTH_RADIUS_M))}),
        ]
        for index, (label, values) in enumerate(cases):
            with self.subTest(case=label):
                response = self.submit(f'SYN-BAD-{index}', **values)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(b'Attendance submitted', response.data)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM attendance').fetchone()[0], 0)


    def test_sessions_without_a_saved_room_reject_phone_but_keep_manual_fallback(self):
        roomless_sid = self.create_session('')
        original_sid, self.sid = self.sid, roomless_sid
        phone_response = self.submit('SYN-ROOMLESS')
        self.assertIn(b'no saved room location', phone_response.data)
        manage = self.client.get(f'/admin/{self.token}/session/{roomless_sid}')
        self.assertIn(b'Phone check-in is unavailable without a saved room location', manage.data)
        with self.client.session_transaction() as sess:
            admin_csrf = sess['_csrf']
        manual = self.client.post(f'/admin/{self.token}/session/{roomless_sid}/manual', data={
            'student_name': 'Synthetic Manual Student', 'student_number': 'SYN-MANUAL', 'csrf_token': admin_csrf,
        })
        self.assertEqual(manual.status_code, 302)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT method FROM attendance WHERE session_id=?', (roomless_sid,)).fetchone()['method'], 'manual')
        self.sid = original_sid
