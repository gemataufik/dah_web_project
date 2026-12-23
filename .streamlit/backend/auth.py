"""Login & manajemen akun.

Akun disimpan di <root>/.streamlit/secrets.toml bagian [users] (username = password).
Jika belum ada, dipakai akun demo. Password yang dibuat/diubah lewat halaman Admin disimpan
sebagai hash (PBKDF2); password teks biasa dari file lama tetap bisa dipakai untuk login.
"""
import base64
import hashlib
import hmac
import json
import os
import re
from pathlib import Path

DEMO_USERS = {"admin": "admin123"}
ADMIN_USERS = {"admin"}  # akun yang boleh mengelola user lain di halaman Admin
MIN_PASSWORD = 6


def _find_secrets():
    """Lokasi secrets.toml: di sebelah config.toml (folder .streamlit). Jika sebelumnya sudah
    terlanjur dibuat di .streamlit/.streamlit/, file lama itu tetap dipakai."""
    root = Path(__file__).resolve().parents[1]
    if root.name == ".streamlit":  # backend/ ada di dalam folder .streamlit
        main, legacy = root / "secrets.toml", root / ".streamlit" / "secrets.toml"
    else:  # backend/ sejajar dengan folder .streamlit
        main, legacy = root / ".streamlit" / "secrets.toml", root / ".streamlit" / ".streamlit" / "secrets.toml"
    return main if main.exists() or not legacy.exists() else legacy


_SECRETS = _find_secrets()
_SCHEME, _ITER = "pbkdf2_sha256", 200_000
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


# ---------------------------- baca & login ----------------------------
def _load():
    """Dict [users] dari secrets.toml; None jika file/bagian [users] memang belum ada.
    File ada tapi rusak -> ValueError (tidak diam-diam memakai akun demo)."""
    import tomllib
    if not _SECRETS.exists():
        return None
    try:
        return tomllib.loads(_SECRETS.read_text(encoding="utf-8")).get("users") or None
    except Exception as e:
        raise ValueError(f"File akun tidak bisa dibaca ({_SECRETS}): {e}") from e


def secrets_path():
    return str(_SECRETS)


def _users():
    return _load() or DEMO_USERS


def is_demo():
    return _load() is None


def hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"{_SCHEME}${_ITER}${b64(salt)}${b64(dk)}"


def _verify(stored, password):
    stored = str(stored)
    if stored.startswith(_SCHEME + "$"):
        try:
            _, it, salt, dk = stored.split("$")
            calc = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(it))
            return hmac.compare_digest(calc, base64.b64decode(dk))
        except Exception:
            return False
    return hmac.compare_digest(stored.encode(), password.encode())  # password lama (teks biasa)


def check_login(username, password):
    real = _users().get(username)
    return real is not None and _verify(real, password)


# ---------------------------- simpan ----------------------------
def _save_users(users):
    """Tulis ulang bagian [users] saja; bagian lain di secrets.toml tidak disentuh."""
    import tomllib
    block = "[users]\n" + "".join(f"{json.dumps(k)} = {json.dumps(v)}\n" for k, v in users.items())
    text = _SECRETS.read_text(encoding="utf-8") if _SECRETS.exists() else ""
    section = re.compile(r"^\[users\][ \t]*(?:#[^\n]*)?\r?\n.*?(?=^\[|\Z)", re.S | re.M)
    if section.search(text):
        new = section.sub(lambda m: block + "\n", text, count=1)
    else:
        new = (text.rstrip() + "\n\n" if text.strip() else "") + block
    try:  # pastikan hasilnya TOML valid dan isinya persis sama sebelum menimpa file
        ok = tomllib.loads(new).get("users") == users
    except Exception:
        ok = False
    if not ok:
        raise ValueError("Gagal menyimpan: format secrets.toml tidak dikenali.")
    _SECRETS.parent.mkdir(parents=True, exist_ok=True)
    tmp = _SECRETS.with_name(_SECRETS.name + ".tmp")
    tmp.write_text(new, encoding="utf-8")
    tmp.replace(_SECRETS)


def _check_name(name):
    if not _USERNAME_RE.match(name):
        raise ValueError("Username 3-32 karakter: huruf, angka, titik, garis bawah, atau strip.")


def _check_password(password):
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Password minimal {MIN_PASSWORD} karakter.")


# ---------------------------- kelola akun ----------------------------
def list_users():
    return list(_users())


def is_admin(username):
    return username in ADMIN_USERS


def add_user(username, password):
    username = username.strip()
    _check_name(username)
    _check_password(password)
    users = dict(_users())
    if username in users:
        raise ValueError("Username sudah dipakai.")
    users[username] = hash_password(password)
    _save_users(users)


def set_password(username, password):
    _check_password(password)
    users = dict(_users())
    if username not in users:
        raise ValueError("User tidak ditemukan.")
    users[username] = hash_password(password)
    _save_users(users)


def change_own_password(username, old_password, new_password):
    if not check_login(username, old_password):
        raise ValueError("Password lama salah.")
    set_password(username, new_password)


def rename_user(old, new):
    new = new.strip()
    _check_name(new)
    users = dict(_users())
    if old not in users:
        raise ValueError("User tidak ditemukan.")
    if is_admin(old):
        raise ValueError("Username akun admin tidak bisa diubah.")
    if new in users:
        raise ValueError("Username sudah dipakai.")
    _save_users({(new if k == old else k): v for k, v in users.items()})


def delete_user(username, current=None):
    users = dict(_users())
    if username not in users:
        raise ValueError("User tidak ditemukan.")
    if is_admin(username):
        raise ValueError("Akun admin tidak bisa dihapus.")
    if username == current:
        raise ValueError("Anda tidak bisa menghapus akun yang sedang dipakai.")
    users.pop(username)
    _save_users(users)
