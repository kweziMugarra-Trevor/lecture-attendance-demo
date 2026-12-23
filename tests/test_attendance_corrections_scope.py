import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as attendance_app
from werkzeug.security import generate_password_hash


class AttendanceCorrectionScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'corrections.sqlite3'
        self.old_db_path = attendance_app.DB_PATH
        self.old_testing = attendance_app.app.config.get('TESTING')
        attendance_app.DB_PATH = str(self.db_path)
        attendance_app.init_db()
        attendance_app.init_student_tables()
        attendance_app.init_coordinator_tables()
        attendance_app.app.config['TESTING'] = True
        self.client = attendance_app.app.test_client()
        self.token = attendance_app.ADMIN_TOKEN
        self.client.get(f'/admin/{self.token}')
        self.admin_csrf = self.csrf()
        with self.database() as con:
            con.execute('INSERT INTO classes(id,name,created_at) VALUES(?,?,?)', ('class-a','Synthetic Class A','test'))
            con.execute('INSERT INTO classes(id,name,created_at) VALUES(?,?,?)', ('class-b','Synthetic Class B','test'))
            con.execute('''INSERT INTO students(student_number,number_key,student_name,email,email_key,password_hash,email_verified_at,created_at)
                VALUES(?,?,?,?,?,?,?,?)''', ('S-COORD','s-coord','Coordinator One','coord@example.test','coord@example.test',
                generate_password_hash('synthetic-password-123', method='scrypt'),'verified','test'))
            self.coordinator_id = con.execute('SELECT id FROM students WHERE number_key=?', ('s-coord',)).fetchone()[0]
            con.execute('INSERT INTO class_coordinators(class_id,student_id,assigned_at) VALUES(?,?,?)', ('class-a',self.coordinator_id,'test'))
            self._insert_session(con, 'session-a', 'class-a')
            self._insert_session(con, 'session-b', 'class-b')
            self.entry_a = self._insert_attendance(con, 'session-a', 'Original Student', 'N-001')
            self.entry_duplicate = self._insert_attendance(con, 'session-a', 'Other Student', 'N-002')
            self.entry_b = self._insert_attendance(con, 'session-b', 'Private Student', 'N-002')

    def tearDown(self):
        attendance_app.DB_PATH = self.old_db_path
        attendance_app.app.config['TESTING'] = self.old_testing
        self.temp.cleanup()

    def database(self):
        con = sqlite3.connect(self.db_path, factory=attendance_app.ClosingSQLiteConnection)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        return con

    @staticmethod
    def _insert_session(con, sid, class_id):
        con.execute('''INSERT INTO sessions(id,programme,unit,unit_code,lecturer,coordinator,lecture_date,day,semester,start_time,end_time,created_at,class_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''', (sid,class_id,'Test Unit','T-1','Lecturer','Coordinator','2026-12-23','Wednesday','S1','09:00','10:00','test',class_id))

    @staticmethod
    def _insert_attendance(con, sid, name, number):
        cur = con.execute('''INSERT INTO attendance(session_id,student_name,student_number,number_key,method,submitted_at)
            VALUES(?,?,?,?,?,?)''', (sid,name,number,''.join(number.split()).casefold(),'manual','test-time'))
        return cur.lastrowid

    def csrf(self):
        with self.client.session_transaction() as session:
            return session['_csrf']

    def sign_in(self):
        self.client.get('/coordinator/login')
        response = self.client.post('/coordinator/login', data={
            'student_number':'S-COORD','password':'synthetic-password-123','csrf_token':self.csrf()})
        self.assertEqual(response.status_code, 302)
        return self.csrf()

    def admin_path(self, entry_id, action='correct', sid='session-a'):
        return f'/admin/{self.token}/session/{sid}/attendance/{entry_id}/{action}'

    def coordinator_path(self, entry_id, action='correct', sid='session-a'):
        return f'/coordinator/session/{sid}/attendance/{entry_id}/{action}'

    def payload(self, csrf=None, revision='0', **extra):
        data={'csrf_token':csrf or self.admin_csrf,'expected_revision':revision,
              'student_name':'Corrected Student','student_number':'N-001','reason':'Typographical error'}
        data.update(extra)
        return data

    def test_coordinator_scope_and_history_are_isolated_to_assigned_session(self):
        csrf=self.sign_in()
        denied=self.client.post(self.coordinator_path(self.entry_b,sid='session-b'),data=self.payload(csrf=csrf))
        self.assertEqual(denied.status_code,404)
        self.assertEqual(self.client.get('/coordinator/session/session-b').status_code,404)
        allowed=self.client.post(self.coordinator_path(self.entry_a),data=self.payload(csrf=csrf,student_name='Coordinator fixed name'))
        self.assertEqual(allowed.status_code,302)
        page=self.client.get('/coordinator/session/session-a')
        self.assertIn(b'Coordinator fixed name',page.data)
        self.assertIn(b'Coordinator One',page.data)
        self.assertNotIn(b'Private Student',page.data)
        with self.database() as con:
            audit=con.execute('SELECT * FROM attendance_correction_audit WHERE session_id=?',('session-a',)).fetchone()
        self.assertEqual((audit['actor_type'],audit['actor_id'],audit['actor_name']),('coordinator',str(self.coordinator_id),'Coordinator One'))

    def test_revoked_assignment_blocks_edits_and_audit_read(self):
        csrf=self.sign_in()
        with self.database() as con:
            con.execute('DELETE FROM class_coordinators WHERE class_id=? AND student_id=?',('class-a',self.coordinator_id))
        response=self.client.post(self.coordinator_path(self.entry_a),data=self.payload(csrf=csrf))
        self.assertEqual(response.status_code,404)
        self.assertEqual(self.client.get('/coordinator/session/session-a').status_code,404)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM attendance_correction_audit').fetchone()[0],0)

    def test_removed_highest_entry_id_is_not_reused_for_later_attendance(self):
        removed_id=self.entry_b
        response=self.client.post(self.admin_path(removed_id,'remove',sid='session-b'),data=self.payload(confirm_remove='yes',reason='Wrong student'))
        self.assertEqual(response.status_code,302)
        response=self.client.post(f'/admin/{self.token}/session/session-a/manual',data={
            'csrf_token':self.admin_csrf,'student_name':'Later Student','student_number':'N-LATER'})
        self.assertEqual(response.status_code,302)
        with self.database() as con:
            later=con.execute("SELECT id FROM attendance WHERE student_number='N-LATER'").fetchone()[0]
            audit=con.execute('SELECT attendance_id,action FROM attendance_correction_audit WHERE session_id=?',('session-b',)).fetchone()
        self.assertGreater(later,removed_id)
        self.assertEqual(tuple(audit),(removed_id,'removed'))

    def test_existing_database_migration_is_idempotent_and_preserves_rows(self):
        legacy=Path(self.temp.name)/'legacy.sqlite3'
        con=sqlite3.connect(legacy)
        con.executescript('''CREATE TABLE sessions(id TEXT PRIMARY KEY,programme TEXT NOT NULL,unit TEXT NOT NULL,unit_code TEXT NOT NULL,lecturer TEXT NOT NULL,coordinator TEXT NOT NULL,lecture_date TEXT NOT NULL,day TEXT NOT NULL,semester TEXT NOT NULL,start_time TEXT NOT NULL,end_time TEXT NOT NULL,lecturer_ack TEXT NOT NULL DEFAULT '',coordinator_ack TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT 'open',created_at TEXT NOT NULL);
            CREATE TABLE attendance(id INTEGER PRIMARY KEY,session_id TEXT NOT NULL REFERENCES sessions(id),student_name TEXT NOT NULL,student_number TEXT NOT NULL,number_key TEXT NOT NULL,method TEXT NOT NULL,submitted_at TEXT NOT NULL,UNIQUE(session_id,number_key));
            INSERT INTO sessions VALUES('legacy','P','U','C','L','C','2026-12-23','Wednesday','S1','09:00','10:00','','','closed','old');
            INSERT INTO attendance(session_id,student_name,student_number,number_key,method,submitted_at) VALUES('legacy','Legacy Student','OLD-1','old-1','manual','old-time');''')
        con.close()
        current=attendance_app.DB_PATH
        try:
            attendance_app.DB_PATH=str(legacy)
            attendance_app.init_db()
            attendance_app.init_db()
            with sqlite3.connect(legacy) as migrated:
                row=migrated.execute('SELECT student_name,student_number,revision FROM attendance').fetchone()
                status=migrated.execute('SELECT status FROM sessions WHERE id=?',('legacy',)).fetchone()[0]
                tables={r[0] for r in migrated.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(row,('Legacy Student','OLD-1',0))
            self.assertEqual(status,'closed')
            self.assertIn('attendance_correction_audit',tables)
        finally:
            attendance_app.DB_PATH=current

