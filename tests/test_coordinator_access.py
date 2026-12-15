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

    def test_login_requires_assigned_existing_verified_account_and_csrf(self):
        self.client.get('/coordinator/login')
        missing_csrf = self.client.post('/coordinator/login', data={'student_number':'S-1','password':'coordinator-password-123'})
        self.assertEqual(missing_csrf.status_code, 400)
        no_assignment = self.client.post('/coordinator/login', data={'student_number':'S-2','password':'unknown-password','csrf_token':self.csrf()})
        self.assertEqual(no_assignment.status_code, 200)
        self.assertIn(b'Unable to sign in', no_assignment.data)
        with self.client.session_transaction() as session:
            self.assertNotIn('coordinator_student_id', session)

    def test_class_id_not_programme_text_gates_every_management_endpoint_and_revoke_is_immediate(self):
        self.sign_in()
        self.assertEqual(self.client.get('/coordinator/class/class-a').status_code, 200)
        self.assertEqual(self.client.get('/coordinator/session/session-a').status_code, 200)
        denied_gets = [
            '/coordinator/class/class-b', '/coordinator/session/session-b',
            '/coordinator/session/session-b/code', '/coordinator/session/session-b/qr.png',
            '/coordinator/session/session-b/export.csv',
        ]
        for path in denied_gets:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)
        csrf = self.csrf()
        denied_posts = [
            ('/coordinator/session/session-b/manual', {'student_name':'Someone','student_number':'N-2'}),
            ('/coordinator/session/session-b/ack', {'lecturer_ack':'x','coordinator_ack':'y'}),
            ('/coordinator/session/session-b/close', {}),
        ]
        for path, fields in denied_posts:
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path, data={**fields,'csrf_token':csrf}).status_code, 404)
        with self.database() as con:
            con.execute('DELETE FROM class_coordinators WHERE class_id=? AND student_id=?', ('class-a',self.student_id))
        self.assertEqual(self.client.get('/coordinator/session/session-a').status_code, 404)
        self.assertEqual(self.client.post('/coordinator/session/session-a/close', data={'csrf_token':csrf}).status_code, 404)

    def test_coordinator_created_session_uses_server_registered_class_and_supports_management(self):
        self.sign_in()
        response = self.client.post('/coordinator/class/class-a', data={
            'csrf_token':self.csrf(),'unit':'New Unit','unit_code':'IS 100','lecturer':'Lecturer',
            'semester':'Semester 1','lecture_date':'2026-12-16','start_time':'09:00','end_time':'10:00',
            'programme':'Attacker supplied scope','class_id':'class-b','room_id':''})
        self.assertEqual(response.status_code, 302)
        sid = response.location.rsplit('/',1)[-1]
        with self.database() as con:
            row = con.execute('SELECT class_id,programme,coordinator FROM sessions WHERE id=?',(sid,)).fetchone()
        self.assertEqual(row['class_id'],'class-a')
        self.assertEqual(row['programme'],'Registered Class A')
        self.assertEqual(row['coordinator'],'Verified User')
        self.assertEqual(self.client.get('/coordinator/session/'+sid).status_code, 200)
        denied = self.client.post('/coordinator/session/session-b/close', data={'csrf_token':self.csrf()})
        self.assertEqual(denied.status_code,404)



if __name__ == '__main__':
    unittest.main()
