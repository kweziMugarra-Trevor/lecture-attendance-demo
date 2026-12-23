import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as attendance_app
from werkzeug.security import generate_password_hash


class LectureSummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'summaries.sqlite3'
        self.original_db_path = attendance_app.DB_PATH
        self.original_testing = attendance_app.app.config.get('TESTING')
        attendance_app.DB_PATH = str(self.db_path)
        attendance_app.app.config['TESTING'] = True
        attendance_app.init_db()
        attendance_app.init_student_tables()
        attendance_app.init_coordinator_tables()
        self.client = attendance_app.app.test_client()
        self.attendee_names = ('Ari Attendee', 'Bela Attendee', 'Hidden Attendee', 'Legacy Attendee')
        with self.database() as con:
            con.execute('''INSERT INTO students(student_number,number_key,student_name,email,email_key,password_hash,email_verified_at,created_at)
                VALUES(?,?,?,?,?,?,?,?)''', ('COORD-1','coord-1','Authorized Coordinator','coord@example.edu','coord@example.edu',
                generate_password_hash('coordinator-test-password', method='pbkdf2:sha256'),'verified','test'))
            self.coordinator_id = con.execute('SELECT id FROM students WHERE number_key=?', ('coord-1',)).fetchone()[0]
            con.execute('''INSERT INTO students(student_number,number_key,student_name,email,email_key,password_hash,email_verified_at,created_at)
                VALUES(?,?,?,?,?,?,?,?)''', ('COORD-2','coord-2','Other Coordinator','other@example.edu','other@example.edu',
                generate_password_hash('other-test-password', method='pbkdf2:sha256'),'verified','test'))
            other_id = con.execute('SELECT id FROM students WHERE number_key=?', ('coord-2',)).fetchone()[0]
            con.execute('INSERT INTO classes(id,name,created_at) VALUES(?,?,?)', ('class-a','Authorized Class','test'))
            con.execute('INSERT INTO classes(id,name,created_at) VALUES(?,?,?)', ('class-b','Other Class','test'))
            con.execute('INSERT INTO class_coordinators(class_id,student_id,assigned_at) VALUES(?,?,?)', ('class-a',self.coordinator_id,'test'))
            con.execute('INSERT INTO class_coordinators(class_id,student_id,assigned_at) VALUES(?,?,?)', ('class-b',other_id,'test'))
            self.insert_session(con, 'session-a', 'class-a', 'Unit Alpha', 'open')
            self.insert_session(con, 'session-empty', 'class-a', 'Unit No Entries', 'open')
            self.insert_session(con, 'session-b', 'class-b', 'Unit Beta', 'closed')
            self.insert_session(con, 'session-legacy', None, 'Legacy Unit', 'open')
            self.insert_attendance(con, 'session-a', self.attendee_names[0], 'N-101')
            self.insert_attendance(con, 'session-a', self.attendee_names[1], 'N-102')
            self.insert_attendance(con, 'session-b', self.attendee_names[2], 'N-201')
            self.insert_attendance(con, 'session-legacy', self.attendee_names[3], 'N-301')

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
    def insert_session(con, sid, class_id, unit, status):
        con.execute('''INSERT INTO sessions(id,programme,unit,unit_code,lecturer,coordinator,lecture_date,day,semester,start_time,end_time,status,created_at,class_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (sid, 'Demo Programme', unit, 'IS 2101', 'Lecturer', 'Coordinator', '2026-12-22', 'Tuesday',
             'Semester 1', '09:00', '10:30', status, 'test', class_id))

    @staticmethod
    def insert_attendance(con, sid, name, number):
        con.execute('''INSERT INTO attendance(session_id,student_name,student_number,number_key,method,submitted_at)
            VALUES(?,?,?,?,?,?)''', (sid, name, number, number.casefold(), 'manual', 'test'))

    @staticmethod
    def summary_markup(response):
        html = response.get_data(as_text=True)
        return html.split('id="lecture-summaries"', 1)[1].split('</section>', 1)[0]

    def test_admin_sees_every_session_counts_status_and_legacy_without_attendee_identities(self):
        response = self.client.get('/admin/' + attendance_app.ADMIN_TOKEN)
        self.assertEqual(response.status_code, 200)
        summary = self.summary_markup(response)
        for sid in ('session-a', 'session-empty', 'session-b', 'session-legacy'):
            self.assertIn(f'data-session-id="{sid}"', summary)
        self.assertIn('2 recorded', summary)
        self.assertIn('0 recorded', summary)
        self.assertEqual(summary.count('1 recorded'), 2)
        self.assertIn('Authorized Class', summary)
        self.assertIn('Other Class', summary)
        self.assertIn('Unassigned — admin only', summary)
        self.assertIn('Open', summary)
        self.assertIn('Closed', summary)
        self.assertIn('2026-12-22', summary)
        self.assertIn('09:00–10:30', summary)
        self.assertIn('No roster-based percentages or absence totals', summary)
        for name in self.attendee_names:
            self.assertNotIn(name, response.get_data(as_text=True))
        for number in ('N-101', 'N-102', 'N-201', 'N-301'):
            self.assertNotIn(number, response.get_data(as_text=True))

    def test_coordinator_sees_only_currently_assigned_class_summaries_and_no_attendee_identities(self):
        self.client.get('/coordinator/login')
        with self.client.session_transaction() as session:
            csrf = session['_csrf']
        login = self.client.post('/coordinator/login', data={
            'student_number':'COORD-1', 'password':'coordinator-test-password', 'csrf_token':csrf})
        self.assertEqual(login.status_code, 302)
        response = self.client.get('/coordinator')
        self.assertEqual(response.status_code, 200)
        summary = self.summary_markup(response)
        self.assertIn('data-session-id="session-a"', summary)
        self.assertIn('2 recorded', summary)
        self.assertIn('0 recorded', summary)
        self.assertIn('Authorized Class', summary)
        self.assertNotIn('session-b', summary)
        self.assertNotIn('session-legacy', summary)
        self.assertNotIn('Other Class', summary)
        for name in self.attendee_names:
            self.assertNotIn(name, response.get_data(as_text=True))
        for number in ('N-101', 'N-102', 'N-201', 'N-301'):
            self.assertNotIn(number, response.get_data(as_text=True))
        self.assertIn('No roster-based percentages or absence totals', summary)

    def test_unrelated_visitors_cannot_open_coordinator_or_admin_summary(self):
        coordinator_response = self.client.get('/coordinator')
        self.assertEqual(coordinator_response.status_code, 302)
        self.assertNotIn('session-a', coordinator_response.get_data(as_text=True))
        self.assertEqual(self.client.get('/admin/not-the-secret-token').status_code, 404)
        public_home = self.client.get('/')
        self.assertEqual(public_home.status_code, 200)
        body = public_home.get_data(as_text=True)
        self.assertNotIn(attendance_app.ADMIN_TOKEN, body)
        for sid in ('session-a', 'session-empty', 'session-b', 'session-legacy'):
            self.assertNotIn(sid, body)


if __name__ == '__main__':
    unittest.main()
