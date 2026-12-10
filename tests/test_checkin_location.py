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
        attendance_app.app.config.update(TESTING=True)
        self.client = attendance_app.app.test_client()
        self.token = attendance_app.ADMIN_TOKEN
        attendance_app.attempts.clear()
        self.room_id = self.save_room()
        self.sid = self.create_session(self.room_id)

    def database(self):
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        return con

    def save_room(self):
        response = self.client.post(f'/admin/{self.token}/rooms/save', data={
            'room_id': '', 'name': 'Synthetic Test Room',
            'latitude': str(self.ROOM_LAT), 'longitude': str(self.ROOM_LON),
            'accuracy': '5', 'captured_at': '2026-12-10T06:00:00.000Z',
            'confirm_location': 'yes',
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
            'room_id': room_id,
        })
        self.assertEqual(response.status_code, 302)
        return response.location.rsplit('/', 1)[-1]

    def current_payload(self, number='SYN-1', **overrides):
        payload = {
            'student_name': 'Synthetic Student',
            'student_number': number,
            'pin': attendance_app.code_for(self.sid),
            'latitude': str(self.ROOM_LAT),
            'longitude': str(self.ROOM_LON),
            'location_timestamp': str(time.time() * 1000),
        }
        payload.update(overrides)
        return payload

    def submit(self, number='SYN-1', **overrides):
        return self.client.post(f'/join/{self.sid}', data=self.current_payload(number, **overrides))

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
            'captured_at': '2026-12-10T06:00:00.000Z', 'confirm_location': 'yes',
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
            ('future timestamp', {'location_timestamp': str(now_ms + 31_000)}),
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
        manual = self.client.post(f'/admin/{self.token}/session/{roomless_sid}/manual', data={
            'student_name': 'Synthetic Manual Student', 'student_number': 'SYN-MANUAL',
        })
        self.assertEqual(manual.status_code, 302)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT method FROM attendance WHERE session_id=?', (roomless_sid,)).fetchone()['method'], 'manual')
        self.sid = original_sid

    def test_pin_duplicate_handling_csv_and_manual_entry_are_unchanged(self):
        self.assertIn(b'Attendance submitted', self.submit('SYN-DUP').data)
        duplicate = self.submit('syn-dup')
        self.assertIn(b'already recorded', duplicate.data)
        bad_pin = self.submit('SYN-BAD-PIN', pin='000000')
        self.assertIn(b'Invalid or expired code', bad_pin.data)
        manual = self.client.post(f'/admin/{self.token}/session/{self.sid}/manual', data={
            'student_name': 'Synthetic Manual Student', 'student_number': 'SYN-MANUAL',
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
