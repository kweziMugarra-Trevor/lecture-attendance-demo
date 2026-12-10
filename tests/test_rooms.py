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

    def test_location_is_not_saved_without_explicit_confirmation(self):
        self.save_room(confirmed='')
        with self.database() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM rooms').fetchone()[0], 0)
        self.assertIn(b'Confirm that the browser-reported', self.client.get(f'/admin/{self.token}?notice=Confirm%20that%20the%20browser-reported').data)

    def test_save_room_and_correct_existing_location(self):
        self.save_room()
        with self.database() as con:
            room = con.execute('SELECT * FROM rooms').fetchone()
            self.assertEqual(room['name'], 'Test Hall')
            room_id = room['id']
            self.assertAlmostEqual(room['latitude'], 1.2345)
            self.assertAlmostEqual(room['accuracy'], 8.5)
        self.save_room(room_id=room_id, latitude='1.25', longitude='32.55', accuracy='12')
        with self.database() as con:
            room = con.execute('SELECT * FROM rooms WHERE id=?', (room_id,)).fetchone()
            self.assertAlmostEqual(room['latitude'], 1.25)
            self.assertAlmostEqual(room['accuracy'], 12)

    def test_room_validation_rejects_invalid_geo_values_and_missing_confirmation(self):
        for values in [
            {'latitude': '91'}, {'longitude': '181'}, {'accuracy': '0'},
            {'latitude': 'nan'}, {'accuracy': 'inf'},
        ]:
            self.save_room(**values)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM rooms').fetchone()[0], 0)

    def test_session_keeps_immutable_room_snapshot_after_room_correction(self):
        self.save_room()
        with self.database() as con:
            room_id = con.execute('SELECT id FROM rooms').fetchone()['id']
        response = self.create_session(room_id)
        self.assertEqual(response.status_code, 302)
        sid = response.location.rsplit('/', 1)[-1]
        with self.database() as con:
            session = con.execute('SELECT * FROM sessions WHERE id=?', (sid,)).fetchone()
            self.assertEqual(session['room_id'], room_id)
            self.assertEqual(session['room_name_snapshot'], 'Test Hall')
            original = session['room_latitude_snapshot']
        self.save_room(room_id=room_id, latitude='1.9', longitude='32.8', accuracy='4')
        with self.database() as con:
            session = con.execute('SELECT * FROM sessions WHERE id=?', (sid,)).fetchone()
            room = con.execute('SELECT * FROM rooms WHERE id=?', (room_id,)).fetchone()
            self.assertAlmostEqual(session['room_latitude_snapshot'], original)
            self.assertAlmostEqual(session['room_latitude_snapshot'], 1.2345)
            self.assertAlmostEqual(room['latitude'], 1.9)
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute('UPDATE sessions SET room_latitude_snapshot=? WHERE id=?', (99, sid))
        page = self.client.get(response.location)
        self.assertIn(b'Saved room snapshot: Test Hall', page.data)
        with self.database() as con:
            con.execute('INSERT INTO attendance (session_id,student_name,student_number,number_key,method,submitted_at) VALUES (?,?,?,?,?,?)',
                        (sid, 'Fictional Student', 'TEST-1', 'test-1', 'manual', 'test-time'))
        export = self.client.get(f'/admin/{self.token}/session/{sid}/export.csv')
        self.assertIn(b'Room latitude', export.data)
        self.assertIn(b'Test Hall', export.data)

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
            self.assertIsNone(migrated.execute('SELECT room_id,room_name_snapshot FROM sessions WHERE id=?', ('old-sid',)).fetchone()[0])
            self.assertEqual(migrated.execute('SELECT COUNT(*) FROM rooms').fetchone()[0], 0)

    def test_session_can_be_created_without_room_and_bad_room_id_is_rejected(self):
        response = self.create_session()
        self.assertEqual(response.status_code, 302)
        bad = self.create_session('missing-room')
        self.assertEqual(bad.status_code, 200)
        self.assertIn(b'no longer exists', bad.data)


if __name__ == '__main__':
    unittest.main()
