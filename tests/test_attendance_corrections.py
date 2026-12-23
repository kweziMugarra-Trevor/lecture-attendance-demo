import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as attendance_app
from werkzeug.security import generate_password_hash


class AttendanceCorrectionTests(unittest.TestCase):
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

    def test_admin_edit_audits_snapshot_and_does_not_touch_student_identity(self):
        response=self.client.post(self.admin_path(self.entry_a), data=self.payload())
        self.assertEqual(response.status_code,302)
        with self.database() as con:
            entry=con.execute('SELECT * FROM attendance WHERE id=?',(self.entry_a,)).fetchone()
            audit=con.execute('SELECT * FROM attendance_correction_audit WHERE session_id=?',( 'session-a',)).fetchone()
            student=con.execute('SELECT student_name,student_number FROM students WHERE id=?',(self.coordinator_id,)).fetchone()
        self.assertEqual((entry['student_name'],entry['student_number'],entry['number_key'],entry['revision']),
                         ('Corrected Student','N-001','n-001',1))
        self.assertEqual((audit['action'],audit['actor_type'],audit['actor_name'],audit['reason']),
                         ('updated','administrator','Administrator','Typographical error'))
        self.assertEqual((audit['before_name'],audit['after_name'],audit['after_number']),
                         ('Original Student','Corrected Student','N-001'))
        self.assertEqual((student['student_name'],student['student_number']),('Coordinator One','S-COORD'))

    def test_csrf_reason_validation_duplicate_number_and_explicit_removal(self):
        missing=self.client.post(self.admin_path(self.entry_a),data={'expected_revision':'0','student_name':'x','student_number':'x','reason':'why'})
        self.assertEqual(missing.status_code,400)
        empty_reason=self.client.post(self.admin_path(self.entry_a),data=self.payload(reason='   '))
        self.assertEqual(empty_reason.status_code,302)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT revision FROM attendance WHERE id=?',(self.entry_a,)).fetchone()[0],0)
        duplicate=self.client.post(self.admin_path(self.entry_a),data=self.payload(student_number=' n-002 '))
        self.assertEqual(duplicate.status_code,302)
        with self.database() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM attendance_correction_audit').fetchone()[0],0)
        no_confirm=self.client.post(self.admin_path(self.entry_a,'remove'),data=self.payload())
        self.assertEqual(no_confirm.status_code,302)
        with self.database() as con:
            self.assertIsNotNone(con.execute('SELECT id FROM attendance WHERE id=?',(self.entry_a,)).fetchone())
        removed=self.client.post(self.admin_path(self.entry_a,'remove'),data=self.payload(confirm_remove='yes',reason='Recorded against wrong person'))
        self.assertEqual(removed.status_code,302)
        with self.database() as con:
            self.assertIsNone(con.execute('SELECT id FROM attendance WHERE id=?',(self.entry_a,)).fetchone())
            audit=con.execute('SELECT * FROM attendance_correction_audit WHERE attendance_id=?',(self.entry_a,)).fetchone()
        self.assertEqual((audit['action'],audit['before_name'],audit['after_name'],audit['reason']),
                         ('removed','Original Student',None,'Recorded against wrong person'))
        page=self.client.get('/admin/'+self.token+'/session/session-a')
        self.assertIn(b'Recorded against wrong person',page.data)

    def test_duplicate_normalized_number_stale_revision_and_closed_session_semantics(self):
        duplicate=self.client.post(self.admin_path(self.entry_a),data=self.payload(student_number=' n-002 '))
        self.assertEqual(duplicate.status_code,302)
        with self.database() as con:
            con.execute("UPDATE sessions SET status='closed' WHERE id='session-a'")
        first=self.client.post(self.admin_path(self.entry_a),data=self.payload(student_number='N-001-EDIT'))
        self.assertEqual(first.status_code,302)
        stale=self.client.post(self.admin_path(self.entry_a),data=self.payload(student_name='Overwritten',student_number='N-001-STALE'))
        self.assertEqual(stale.status_code,302)
        with self.database() as con:
            current=con.execute('SELECT student_name,student_number,revision FROM attendance WHERE id=?',(self.entry_a,)).fetchone()
            status=con.execute('SELECT status FROM sessions WHERE id=?',('session-a',)).fetchone()[0]
            audit_count=con.execute('SELECT COUNT(*) FROM attendance_correction_audit').fetchone()[0]
        self.assertEqual(tuple(current),('Corrected Student','N-001-EDIT',1))
        self.assertEqual(status,'closed')
        self.assertEqual(audit_count,1)

