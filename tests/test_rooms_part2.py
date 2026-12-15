import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as attendance_app


class RoomManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'test.sqlite3'
        attendance_app.DB_PATH = str(self.db_path)
        attendance_app.init_db()
        attendance_app.init_student_tables()
        attendance_app.app.config.update(TESTING=True)
        self.client = attendance_app.app.test_client()
        self.token = attendance_app.ADMIN_TOKEN
        self.client.get(f'/admin/{self.token}')
        with self.client.session_transaction() as sess:
            self.admin_csrf = sess['_csrf']


    def tearDown(self):
        self.temp.cleanup()


    def database(self):
        con = sqlite3.connect(self.db_path, factory=attendance_app.ClosingSQLiteConnection)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        return con


    def save_room(self, *, room_id='', name='Test Hall', latitude='1.2345', longitude='32.5432', accuracy='8.5', confirmed='yes'):
        return self.client.post(f'/admin/{self.token}/rooms/save', data={
            'room_id': room_id, 'name': name, 'latitude': latitude,
            'longitude': longitude, 'accuracy': accuracy,
            'captured_at': '2026-12-10T06:00:00.000Z', 'confirm_location': confirmed, 'csrf_token': self.admin_csrf,
        })


    def create_session(self, room_id=''):
        return self.client.post(f'/admin/{self.token}', data={
            'programme': 'Demo programme', 'unit': 'Test unit', 'unit_code': 'DEMO 1',
            'lecturer': 'Test lecturer', 'coordinator': 'Test coordinator',
            'lecture_date': '2026-12-10', 'semester': 'Semester 1',
            'start_time': '09:00', 'end_time': '10:00', 'room_id': room_id, 'csrf_token': self.admin_csrf,
        })


    def test_legacy_database_migration_is_idempotent_and_preserves_rows(self):
        legacy = Path(self.temp.name) / 'legacy.sqlite3'
        con = sqlite3.connect(legacy)
        con.executescript("""
            CREATE TABLE sessions (
              id TEXT PRIMARY KEY, programme TEXT NOT NULL, unit TEXT NOT NULL, unit_code TEXT NOT NULL,
              lecturer TEXT NOT NULL, coordinator TEXT NOT NULL, lecture_date TEXT NOT NULL, day TEXT NOT NULL,
              semester TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
              lecturer_ack TEXT NOT NULL DEFAULT '', coordinator_ack TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL
            );
            CREATE TABLE attendance (
              id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
              student_name TEXT NOT NULL, student_number TEXT NOT NULL, number_key TEXT NOT NULL,
              method TEXT NOT NULL, submitted_at TEXT NOT NULL, UNIQUE(session_id, number_key)
            );
            INSERT INTO sessions VALUES ('old-sid','P','U','C','L','K','2026-01-01','Thursday','S1','09:00','10:00','','','open','created');
            INSERT INTO attendance VALUES (1,'old-sid','Fictional Student','TEST1','test1','manual','submitted');
        """)
        con.commit()
        con.close()
        attendance_app.DB_PATH = str(legacy)
        attendance_app.init_db()
        attendance_app.init_student_tables()
        attendance_app.init_db()
        attendance_app.init_student_tables()
        with sqlite3.connect(legacy, factory=attendance_app.ClosingSQLiteConnection) as migrated:
            self.assertEqual(migrated.execute("SELECT COUNT(*) FROM sessions WHERE id='old-sid'").fetchone()[0], 1)
            self.assertEqual(migrated.execute('SELECT COUNT(*) FROM attendance').fetchone()[0], 1)
            migrated_session = migrated.execute('SELECT room_id,room_name_snapshot,class_id FROM sessions WHERE id=?', ('old-sid',)).fetchone()
            self.assertIsNone(migrated_session[0])
            self.assertIsNone(migrated_session[2])
            self.assertEqual(migrated.execute('SELECT COUNT(*) FROM rooms').fetchone()[0], 0)
            self.assertEqual(migrated.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='class_coordinators'").fetchone()[0], 1)


    def test_session_can_be_created_without_room_and_bad_room_id_is_rejected(self):
        response = self.create_session()
        self.assertEqual(response.status_code, 302)
        bad = self.create_session('missing-room')
        self.assertEqual(bad.status_code, 200)
        self.assertIn(b'no longer exists', bad.data)
