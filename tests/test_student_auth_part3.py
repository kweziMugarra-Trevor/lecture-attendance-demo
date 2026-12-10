import sqlite3
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import app as attendance_app
from werkzeug.security import check_password_hash


class StudentAuthFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'auth.sqlite3'
        self.original_db_path = attendance_app.DB_PATH
        self.original_domains = attendance_app.STUDENT_EMAIL_DOMAINS
        self.original_testing = attendance_app.app.config.get('TESTING')
        attendance_app.DB_PATH = str(self.db_path)
        attendance_app.init_db()
        attendance_app.init_student_tables()
        attendance_app.STUDENT_EMAIL_DOMAINS = ('student.example',)
        attendance_app.app.config['TESTING'] = True
        self.client = attendance_app.app.test_client()
        self.sent = []
        self.mail_patch = patch.object(attendance_app, '_send_code', side_effect=lambda email, code, purpose: self.sent.append((email, code, purpose)))
        self.mail_patch.start()
        with self.database() as con:
            con.execute('INSERT INTO rooms(id,name,latitude,longitude,accuracy,captured_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)', ('room','Test room',1.2345,32.5432,5,'test','test','test'))
            con.execute('''INSERT INTO sessions(id,programme,unit,unit_code,lecturer,coordinator,lecture_date,day,semester,start_time,end_time,created_at,status,
                room_id,room_name_snapshot,room_latitude_snapshot,room_longitude_snapshot)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                ('auth-session','Synthetic programme','Synthetic unit','SYN 1','Lecturer','Coordinator','2026-12-10','Thursday','Semester 1','09:00','10:00','test','open','room','Test room',1.2345,32.5432))
        attendance_app._auth_limits.clear()


    def tearDown(self):
        self.mail_patch.stop()
        attendance_app.DB_PATH = self.original_db_path
        attendance_app.STUDENT_EMAIL_DOMAINS = self.original_domains
        attendance_app.app.config['TESTING'] = self.original_testing
        self.temp.cleanup()


    def database(self):
        con = sqlite3.connect(self.db_path, factory=attendance_app.ClosingSQLiteConnection)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        return con


    def csrf(self):
        with self.client.session_transaction() as sess:
            return sess['_csrf']


    def pass_code_first(self):
        page = self.client.get('/join/auth-session')
        self.assertEqual(page.status_code, 200)
        response = self.client.post('/join/auth-session', data={
            'pin': attendance_app.code_for('auth-session'), 'csrf_token': self.csrf(),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, '/join/auth-session/account')
        return self.client.get('/join/auth-session/account')


    def start_registration(self, number='SYN-100', email='student100@student.example'):
        self.pass_code_first()
        page = self.client.get('/join/auth-session/register')
        self.assertEqual(page.status_code, 200)
        response = self.client.post('/join/auth-session/register', data={
            'student_name': 'Synthetic Student', 'student_number': number, 'email': email,
            'csrf_token': self.csrf(),
        })
        return response


    def complete_registration(self, number='SYN-100', email='student100@student.example'):
        response = self.start_registration(number, email)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'verification code was sent', response.data)
        challenge = self.client.session_transaction
        with challenge() as sess:
            challenge_id = sess['registration_challenge']
        code = self.sent[-1][1]
        response = self.client.post('/join/auth-session/register/verify', data={
            'challenge_id': challenge_id, 'verification_code': code,
            'password': 'strong-synthetic-password', 'confirm_password': 'strong-synthetic-password',
            'csrf_token': self.csrf(),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, '/join/auth-session/checkin')
        return response


    def test_login_password_reset_and_csrf_protection(self):
        self.complete_registration()
        # Start a fresh browser session and authenticate through student-number/password.
        self.client.get('/join/auth-session')
        self.client.post('/join/auth-session', data={'pin':attendance_app.code_for('auth-session'),'csrf_token':self.csrf()})
        self.client.get('/join/auth-session/account')
        denied = self.client.post('/join/auth-session/login', data={'student_number':'SYN-100','password':'strong-synthetic-password'})
        self.assertEqual(denied.status_code, 400)
        response = self.client.post('/join/auth-session/login', data={
            'student_number':'SYN-100','password':'strong-synthetic-password','csrf_token':self.csrf(),
        })
        self.assertEqual(response.status_code, 302)
        # Reset is initiated with student number, delivered to stored verified email, and one-use code updates hash.
        self.client.get('/join/auth-session/forgot')
        response = self.client.post('/join/auth-session/forgot', data={'student_number':'SYN-100','csrf_token':self.csrf()})
        self.assertIn(b'If the account is eligible', response.data)
        code = self.sent[-1][1]
        response = self.client.post('/join/auth-session/forgot/reset', data={
            'verification_code':code,'student_number':'SYN-100','password':'updated-synthetic-password',
            'confirm_password':'updated-synthetic-password','csrf_token':self.csrf(),
        })
        self.assertIn(b'Password updated', response.data)
        with self.database() as con:
            hashed = con.execute('SELECT password_hash FROM students WHERE number_key=?',('syn-100',)).fetchone()[0]
        self.assertTrue(check_password_hash(hashed,'updated-synthetic-password'))
        revoked = self.client.get('/join/auth-session/checkin')
        self.assertEqual(revoked.status_code, 302)
        self.assertEqual(revoked.location, '/join/auth-session/account')
        with self.client.session_transaction() as sess:
            self.assertNotIn('student_id', sess)
