# -*- coding: utf-8 -*-
"""用户认证纯逻辑：参数化 SQL + PBKDF2 加盐哈希密码"""
import hashlib
import hmac
import os
import sqlite3
from contextlib import closing

PREFIX = 'pbkdf2_sha256$'
ITERATIONS = 100000


def _hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, ITERATIONS)
    return f'{PREFIX}{salt.hex()}${dk.hex()}'


def _verify_password(password, stored):
    if stored is None:
        return False
    stored = str(stored)
    if not stored.startswith(PREFIX):
        return hmac.compare_digest(password, stored)
    try:
        _, salt_hex, hash_hex = stored.split('$')
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, ITERATIONS)
    return hmac.compare_digest(dk, expected)


def _connect(db_path):
    parent = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(parent, exist_ok=True)
    return sqlite3.connect(db_path, timeout=10)


def ensure_passwords_hashed(db_path):
    """确保 users 表存在，并将所有明文密码原位升级为哈希存储"""
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS users (
                id integer primary key autoincrement,
                username varchar(15) not null,
                password varchar(15) not null)''')
            rows = conn.execute(
                "SELECT id, password FROM users WHERE password NOT LIKE ?",
                (PREFIX + '%',)
            ).fetchall()
            for row_id, plain_pwd in rows:
                conn.execute('UPDATE users SET password=? WHERE id=?', (_hash_password(str(plain_pwd)), row_id))


def register_user(db_path, username, password):
    if not username or not password:
        return False, '您的用户名或密码不能为空！'
    with closing(_connect(db_path)) as conn:
        row = conn.execute('SELECT id FROM users WHERE username=?', (username,)).fetchone()
        if row is not None:
            return False, '用户已存在，请重新输入'
        with conn:
            conn.execute('INSERT INTO users (username, password) VALUES (?, ?)',
                         (username, _hash_password(password)))
    return True, '注册成功！'


def verify_login(db_path, username, password):
    if not username or not password:
        return False, '您的用户名或密码不能为空'
    with closing(_connect(db_path)) as conn:
        row = conn.execute('SELECT password FROM users WHERE username=?', (username,)).fetchone()
    if row is None:
        return False, '用户名不存在，请先注册！'
    if _verify_password(password, row[0]):
        return True, ''
    return False, '密码错误,请重新输入密码！'


def change_password(db_path, username, new_password):
    if not username or not new_password:
        return False, '您的用户名或密码不能为空'
    with closing(_connect(db_path)) as conn:
        row = conn.execute('SELECT id FROM users WHERE username=?', (username,)).fetchone()
        if row is None:
            return False, '您要密码修改的用户不存在'
        with conn:
            conn.execute('UPDATE users SET password=? WHERE username=?',
                         (_hash_password(new_password), username))
    return True, '密码修改成功'


def delete_user(db_path, username, password):
    if not username or not password:
        return False, '您的用户名或密码不能为空'
    with closing(_connect(db_path)) as conn:
        row = conn.execute('SELECT password FROM users WHERE username=?', (username,)).fetchone()
        if row is None or not _verify_password(password, row[0]):
            return False, '用户名或密码错误'
        with conn:
            conn.execute('DELETE FROM users WHERE username=?', (username,))
    return True, '用户注销成功'
