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


    def test_https_public_url_is_used_for_qr_student_link_and_must_be_origin_only(self):
        attendance_app.ATTENDANCE_PUBLIC_URL = 'https://attendance.example.edu'
        page = self.client.get(f'/admin/{self.token}/session/{self.sid}')
        self.assertIn(f'https://attendance.example.edu/join/{self.sid}'.encode(), page.data)
        expected_link = f'https://attendance.example.edu/join/{self.sid}'
        self.assertEqual(attendance_app.student_join_url('sid-test'), 'https://attendance.example.edu/join/sid-test')
        with patch.object(attendance_app.qrcode, 'make', wraps=attendance_app.qrcode.make) as make_qr:
            qr_response = self.client.get(f'/admin/{self.token}/session/{self.sid}/qr.png')
        self.assertEqual(qr_response.status_code, 200)
        self.assertEqual(qr_response.mimetype, 'image/png')
        self.assertEqual(make_qr.call_args.args[0], expected_link)
        for value in ('http://attendance.example.edu', 'https://user:pass@example.edu',
                      'https://example.edu/path', 'https://example.edu/?x=1',
                      'https://example.edu:not-a-port', 'https://example.edu:99999'):
            with self.subTest(url=value), patch.dict('os.environ', {'ATTENDANCE_PUBLIC_URL': value}):
                with self.assertRaises(SystemExit):
                    attendance_app.configured_public_url()


    def test_browser_help_and_secure_context_copy_are_rendered(self):
        page = self.client.get(f'/join/{self.sid}')
        self.assertIn(b'GPS, Wi-Fi, cellular networks', page.data)
        self.assertIn(b'HTTPS or localhost', page.data)
        self.assertIn(b'permission was denied', Path('static/checkin.js').read_bytes())
        self.assertIn(b'not stored', page.data)
