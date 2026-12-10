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


    def test_fresh_in_range_location_records_phone_without_persisting_coordinates(self):
        response = self.submit()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Attendance submitted', response.data)
        with self.database() as con:
            rows = con.execute('SELECT * FROM attendance').fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['method'], 'phone')
            columns = {row['name'] for row in con.execute('PRAGMA table_info(attendance)')}
            self.assertFalse({'latitude', 'longitude', 'location', 'location_timestamp'} & columns)
            self.assertEqual(rows[0]['student_number'], 'SYN-1')


    def test_zero_latitude_and_longitude_are_valid_room_and_student_coordinates(self):
        response = self.client.post(f'/admin/{self.token}/rooms/save', data={
            'room_id': '', 'name': 'Equator Prime Meridian Room',
            'latitude': '0', 'longitude': '0', 'accuracy': '5',
            'captured_at': '2026-12-10T06:00:00.000Z', 'confirm_location': 'yes', 'csrf_token': self.admin_csrf,
        })
        self.assertEqual(response.status_code, 302)
        with self.database() as con:
            zero_room_id = con.execute("SELECT id FROM rooms WHERE name='Equator Prime Meridian Room'").fetchone()['id']
        self.sid = self.create_session(zero_room_id)
        with self.database() as con:
            snapshot = con.execute('SELECT room_latitude_snapshot,room_longitude_snapshot FROM sessions WHERE id=?', (self.sid,)).fetchone()
            self.assertEqual((snapshot['room_latitude_snapshot'], snapshot['room_longitude_snapshot']), (0.0, 0.0))
        response = self.submit('SYN-ZERO', latitude='0', longitude='0')
        self.assertIn(b'Attendance submitted', response.data)


    def test_exact_eight_metre_boundary_is_inclusive_and_just_outside_is_rejected(self):
        delta_lat = math.degrees(8.0 / self.EARTH_RADIUS_M)
        boundary = self.submit('SYN-BOUNDARY', latitude=str(self.ROOM_LAT + delta_lat))
        self.assertIn(b'Attendance submitted', boundary.data)
        outside_delta = math.degrees(8.000001 / self.EARTH_RADIUS_M)
        outside = self.submit('SYN-OUTSIDE', latitude=str(self.ROOM_LAT + outside_delta))
        self.assertIn(b'outside the 8 metre', outside.data)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM attendance').fetchone()[0], 1)
