# -*- coding: utf-8 -*-
import os
import sqlite3
from contextlib import closing
import tempfile
import unittest

import user_auth


class TestUserAuth(unittest.TestCase):
    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_ctx.name, 'users.db')

    def tearDown(self):
        self.tmp_ctx.cleanup()

    def test_password_upgrade_from_plaintext(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            with conn:
                conn.execute('CREATE TABLE users (id integer primary key autoincrement, username varchar(15), password varchar(15))')
                conn.execute('INSERT INTO users (username, password) VALUES (?, ?)', ('admin', '123456'))
        user_auth.ensure_passwords_hashed(self.db_path)

        with closing(sqlite3.connect(self.db_path)) as conn:
            stored = conn.execute('SELECT password FROM users WHERE username=?', ('admin',)).fetchone()[0]
        self.assertTrue(stored.startswith('pbkdf2_sha256$'))
        self.assertNotEqual(stored, '123456')

        ok, _ = user_auth.verify_login(self.db_path, 'admin', '123456')
        self.assertTrue(ok)
        ok, _ = user_auth.verify_login(self.db_path, 'admin', '654321')
        self.assertFalse(ok)

    def test_register_login_change_delete(self):
        user_auth.ensure_passwords_hashed(self.db_path)
        ok, msg = user_auth.register_user(self.db_path, 'alice', 'pass123')
        self.assertTrue(ok, msg)
        ok, msg = user_auth.register_user(self.db_path, 'alice', 'other')
        self.assertFalse(ok)

        self.assertTrue(user_auth.verify_login(self.db_path, 'alice', 'pass123')[0])
        self.assertFalse(user_auth.verify_login(self.db_path, 'alice', 'wrong')[0])
        self.assertFalse(user_auth.verify_login(self.db_path, 'bob', 'pass123')[0])
        self.assertFalse(user_auth.verify_login(self.db_path, '', 'pass123')[0])

        ok, _ = user_auth.change_password(self.db_path, 'alice', 'newPass456')
        self.assertTrue(ok)
        self.assertFalse(user_auth.verify_login(self.db_path, 'alice', 'pass123')[0])
        self.assertTrue(user_auth.verify_login(self.db_path, 'alice', 'newPass456')[0])

        # 错误密码不能注销
        self.assertFalse(user_auth.delete_user(self.db_path, 'alice', 'bad')[0])
        self.assertTrue(user_auth.verify_login(self.db_path, 'alice', 'newPass456')[0])
        self.assertTrue(user_auth.delete_user(self.db_path, 'alice', 'newPass456')[0])
        self.assertFalse(user_auth.verify_login(self.db_path, 'alice', 'newPass456')[0])

    def test_sql_injection_protection(self):
        user_auth.ensure_passwords_hashed(self.db_path)
        user_auth.register_user(self.db_path, 'admin', 'secret')
        user_auth.register_user(self.db_path, 'bob', 'bobpwd')

        # 经典永真注入无法绕过登录
        self.assertFalse(user_auth.verify_login(self.db_path, "' OR '1'='1", "' OR '1'='1")[0])
        self.assertFalse(user_auth.verify_login(self.db_path, "' OR '1'='1' --", 'x')[0])
        # 注入式注销不能删掉 admin
        self.assertFalse(user_auth.delete_user(self.db_path, "admin' OR '1'='1", 'anything')[0])
        self.assertTrue(user_auth.verify_login(self.db_path, 'admin', 'secret')[0])
        # 注入式改密不能改到 admin
        self.assertFalse(user_auth.change_password(self.db_path, "admin' --", 'hacked')[0])
        self.assertTrue(user_auth.verify_login(self.db_path, 'admin', 'secret')[0])
        # 两个用户都在
        self.assertTrue(user_auth.verify_login(self.db_path, 'bob', 'bobpwd')[0])


if __name__ == '__main__':
    unittest.main()
