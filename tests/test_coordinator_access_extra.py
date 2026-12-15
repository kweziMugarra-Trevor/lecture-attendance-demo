import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as attendance_app
from werkzeug.security import generate_password_hash


class CoordinatorAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'coordinator.sqlite3'
        self.original_db_path = attendance_app.DB_PATH
        self.original_testing = attendance_app.app.config.get('TESTING')
        attendance_app.DB_PATH = str(self.db_path)
        attendance_app.init_db()
        attendance_app.init_student_tables()
        attendance_app.init_coordinator_tables()
        attendance_app.app.config['TESTING'] = True
        self.client = attendance_app.app.test_client()
        with self.database() as con:
            con.execute('''INSERT INTO students(student_number,number_key,student_name,email,email_key,password_hash,email_verified_at,created_at)
                VALUES(?,?,?,?,?,?,?,?)''', ('S-1','s-1','Verified User','coord@example.edu','coord@example.edu',
                generate_password_hash('coordinator-password-123', method='scrypt'),'verified','test'))
            self.student_id = con.execute('SELECT id FROM students WHERE number_key=?', ('s-1',)).fetchone()[0]
            con.execute('INSERT INTO classes(id,name,created_at) VALUES(?,?,?)', ('class-a','Registered Class A','test'))
            con.execute('INSERT INTO classes(id,name,created_at) VALUES(?,?,?)', ('class-b','Registered Class B','test'))
            con.execute('INSERT INTO class_coordinators(class_id,student_id,assigned_at) VALUES(?,?,?)', ('class-a',self.student_id,'test'))
            self._insert_session(con, 'session-a', 'class-a', 'Synthetic programme A')
            self._insert_session(con, 'session-b', 'class-b', 'Programme controlled by someone else')

    def tearDown(self):
        attendance_app.DB_PATH = self.original_db_path
        attendance_app.app.config['TESTING'] = self.original_testing
        self.temp.cleanup()

    def database(self):
        con = sqlite3.connect(self.db_path, factory=attendance_app.ClosingSQLiteConnection)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        return con

    @staticmethod
    def _insert_session(con, sid, class_id, programme):
        con.execute('''INSERT INTO sessions(id,programme,unit,unit_code,lecturer,coordinator,lecture_date,day,semester,start_time,end_time,created_at,class_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''', (sid,programme,'Unit','UNIT 1','Lecturer','Coordinator','2026-12-15','Tuesday','Semester 1','09:00','10:00','test',class_id))

    def csrf(self):
        with self.client.session_transaction() as session:
            return session['_csrf']

    def sign_in(self):
        self.client.get('/coordinator/login')
        response = self.client.post('/coordinator/login', data={
            'student_number':'S-1','password':'coordinator-password-123','csrf_token':self.csrf()})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, '/coordinator')

    def test_revocation_between_initial_check_and_write_blocks_mutations(self):
        from unittest.mock import patch
        self.sign_in()
        original = attendance_app._coordinator_session
        for suffix, fields in [('manual', {'student_name':'Fictional','student_number':'N-123'}),
                               ('ack', {'lecturer_ack':'Test','coordinator_ack':'Test'}), ('close', {})]:
            with self.subTest(suffix=suffix):
                with self.database() as con:
                    con.execute('INSERT OR IGNORE INTO class_coordinators(class_id,student_id,assigned_at) VALUES(?,?,?)',
                                ('class-a', self.student_id, 'test'))
                def revoke_after_check(sid):
                    result = original(sid)
                    with self.database() as con:
                        con.execute('DELETE FROM class_coordinators WHERE class_id=? AND student_id=?', ('class-a', self.student_id))
                    return result
                with patch.object(attendance_app, '_coordinator_session', side_effect=revoke_after_check):
                    result = self.client.post('/coordinator/session/session-a/' + suffix,
                                              data={**fields, 'csrf_token':self.csrf()})
                self.assertEqual(result.status_code, 404)
        with self.database() as con:
            row = con.execute('SELECT status,lecturer_ack,coordinator_ack FROM sessions WHERE id=?', ('session-a',)).fetchone()
            self.assertEqual(tuple(row), ('open', '', ''))
            self.assertEqual(con.execute('SELECT COUNT(*) FROM attendance WHERE session_id=?', ('session-a',)).fetchone()[0], 0)

    def test_admin_assignment_and_revocation_are_csrf_protected_and_verified_only(self):
        token = attendance_app.ADMIN_TOKEN
        admin_url = f'/admin/{token}'
        self.assertEqual(self.client.get(admin_url).status_code,200)
        csrf = self.csrf()
        bad_csrf = self.client.post(f'/admin/{token}/classes/create', data={'name':'Nope'})
        self.assertEqual(bad_csrf.status_code,400)
        create = self.client.post(f'/admin/{token}/classes/create', data={'name':'New Class','csrf_token':csrf})
        self.assertEqual(create.status_code,302)
        with self.database() as con:
            class_id = con.execute('SELECT id FROM classes WHERE name=?',('New Class',)).fetchone()['id']
        missing_account = self.client.post(f'/admin/{token}/classes/assign', data={'class_id':class_id,'email':'not-a-user@example.edu','csrf_token':csrf})
        self.assertEqual(missing_account.status_code,302)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM class_coordinators WHERE class_id=?',(class_id,)).fetchone()[0],0)
        assigned = self.client.post(f'/admin/{token}/classes/assign', data={'class_id':class_id,'email':'coord@example.edu','csrf_token':csrf})
        self.assertEqual(assigned.status_code,302)
        with self.database() as con:
            assignment_id = con.execute('SELECT id FROM class_coordinators WHERE class_id=?',(class_id,)).fetchone()['id']
        self.assertEqual(self.client.post(f'/admin/{token}/classes/revoke/{assignment_id}', data={'csrf_token':csrf}).status_code,302)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM class_coordinators WHERE id=?',(assignment_id,)).fetchone()[0],0)

    def test_legacy_sessions_migrate_without_implicit_class_assignment(self):
        legacy_dir = tempfile.TemporaryDirectory()
        try:
            legacy_path = Path(legacy_dir.name) / 'legacy.sqlite3'
            con = sqlite3.connect(legacy_path)
            con.execute('''CREATE TABLE sessions (
                id TEXT PRIMARY KEY, programme TEXT NOT NULL, unit TEXT NOT NULL, unit_code TEXT NOT NULL,
                lecturer TEXT NOT NULL, coordinator TEXT NOT NULL, lecture_date TEXT NOT NULL, day TEXT NOT NULL,
                semester TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
                lecturer_ack TEXT NOT NULL DEFAULT '', coordinator_ack TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL)''')
            con.execute('''INSERT INTO sessions
                (id,programme,unit,unit_code,lecturer,coordinator,lecture_date,day,semester,start_time,end_time,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                ('legacy-session','Registered Class A','Unit','UNIT 1','Lecturer','Coordinator',
                 '2026-12-15','Tuesday','Semester 1','09:00','10:00','test'))
            con.commit()
            con.close()
            attendance_app.DB_PATH = str(legacy_path)
            attendance_app.init_db()
            with attendance_app.db() as upgraded:
                row = upgraded.execute('SELECT programme,class_id FROM sessions WHERE id=?',('legacy-session',)).fetchone()
                self.assertEqual(row['programme'],'Registered Class A')
                self.assertIsNone(row['class_id'])
                self.assertEqual(upgraded.execute('SELECT COUNT(*) FROM class_coordinators').fetchone()[0],0)
        finally:
            attendance_app.DB_PATH = str(self.db_path)
            legacy_dir.cleanup()


if __name__ == '__main__':
    unittest.main()
