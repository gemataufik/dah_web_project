"""Penghubung front end -> backend (+ cache). Front end hanya memanggil fungsi di sini."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # agar `import backend` bisa dari folder front_end
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from backend import auth as _auth  # noqa: E402
from backend import bq as _bq  # noqa: E402
from backend import config  # noqa: E402,F401
from backend import data as _be  # noqa: E402

META = _be.META
check_login, is_demo = _auth.check_login, _auth.is_demo
list_users, is_admin, add_user = _auth.list_users, _auth.is_admin, _auth.add_user
set_password, change_own_password = _auth.set_password, _auth.change_own_password
rename_user, delete_user = _auth.rename_user, _auth.delete_user
users_file = _auth.secrets_path
kpi_catalog, get_filters = _be.kpi_catalog, _be.get_filters


def read_list(file, quiet=False):
    """Baca CSV list (format lama: cell, band, ...); None bila formatnya tidak cocok.

    quiet=True: jangan tampilkan pesan error (dipakai saat list hanya untuk Export BigQuery).
    """
    try:
        file.seek(0)
        return _be.read_list(file)
    except Exception as e:
        if not quiet:
            st.error(f"CSV tidak terbaca: {e}")
        return None


def read_join_keys(file):
    """Baca kolom EnodeBID & Cell ID dari Base On List untuk INNER JOIN di BigQuery; None bila gagal."""
    try:
        file.seek(0)
        return _bq.read_join_keys(file)
    except Exception as e:
        st.error(f"Base On List tidak terbaca: {e}")
        return None


def read_list_sites(file):
    """Site dari kolom site_id pada Base On List; None bila tidak ada / gagal dibaca."""
    try:
        file.seek(0)
        return _bq.read_list_sites(file)
    except Exception as e:
        st.error(f"Base On List tidak terbaca: {e}")
        return None


@st.cache_data(ttl=600, show_spinner="Mengambil data...")
def load_data(region, signal, period, site, start, end, cell_list=None, cluster=False, bands=(),
              cluster_name=None):
    return _be.load_data(region, signal, period, site, start, end, cell_list, cluster, bands,
                         cluster_name)


@st.cache_data(ttl=3600, show_spinner="Memuat daftar site...")
def _site_options(signal, region, period, keys=None):
    return _bq.list_sites(signal, region, period, keys)


def site_options(signal, region, period, keys=None):
    """Pilihan Site = SELECT DISTINCT site_id dari tabel Signal + Region + Period; [] bila gagal."""
    if signal not in config.BQ_DATASETS:
        return []
    try:
        return _site_options(signal, region, period, keys)
    except Exception as e:
        st.error(f"Gagal mengambil daftar site dari BigQuery: {e}")
        return []


def export_data(signal, region, period, start, end, fname, progress=None, timings=None, keys=None, sites=None,
                include_site_id=True, cluster_mode=False):
    """Export Data dari BigQuery (tanpa cache: hasilnya bisa besar)."""
    return _bq.export_data(signal, region, period, start, end, fname, progress, timings, keys, sites,
                           include_site_id, cluster_mode)


def kpi_columns(df):
    return [c for c in df.columns if c not in META]


def logged_in():
    return st.session_state.get("user") is not None


def login(user):
    st.session_state["user"] = user


def logout():
    st.session_state.pop("user", None)
