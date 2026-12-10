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


    def test_pin_duplicate_handling_csv_and_manual_entry_are_unchanged(self):
        self.assertIn(b'Attendance submitted', self.submit('SYN-DUP').data)
        duplicate = self.submit('syn-dup')
        self.assertIn(b'already recorded', duplicate.data)
        self.client.get(f'/join/{self.sid}')
        with self.client.session_transaction() as sess:
            code_csrf = sess['_csrf']
        bad_pin = self.client.post(f'/join/{self.sid}', data={'pin': '000000', 'csrf_token': code_csrf})
        self.assertIn(b'Invalid or expired code', bad_pin.data)
        with self.client.session_transaction() as sess:
            admin_csrf = sess['_csrf']
        manual = self.client.post(f'/admin/{self.token}/session/{self.sid}/manual', data={
            'student_name': 'Synthetic Manual Student', 'student_number': 'SYN-MANUAL', 'csrf_token': admin_csrf,
        })
        self.assertEqual(manual.status_code, 302)
        export = self.client.get(f'/admin/{self.token}/session/{self.sid}/export.csv')
        self.assertEqual(export.status_code, 200)
        self.assertIn(b'SYN-DUP', export.data)
        self.assertIn(b'SYN-MANUAL', export.data)
        self.assertNotIn(b'Student latitude', export.data)
        with self.database() as con:
            methods = [row['method'] for row in con.execute('SELECT method FROM attendance ORDER BY id')]
        self.assertEqual(methods, ['phone', 'manual'])


    def test_default_student_link_remains_the_existing_http_lan_address(self):
        previous_public_url = attendance_app.ATTENDANCE_PUBLIC_URL
        previous_lan = attendance_app.LAN_IP
        previous_port = attendance_app.PORT
        try:
            attendance_app.ATTENDANCE_PUBLIC_URL = None
            attendance_app.LAN_IP = '192.0.2.55'
            attendance_app.PORT = 5055
            self.assertEqual(attendance_app.student_join_url('sid-test'), 'http://192.0.2.55:5055/join/sid-test')
        finally:
            attendance_app.ATTENDANCE_PUBLIC_URL = previous_public_url
            attendance_app.LAN_IP = previous_lan
            attendance_app.PORT = previous_port
