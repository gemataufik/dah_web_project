import sys
from pathlib import Path
from datetime import date, timedelta

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  
    sys.path.insert(0, str(ROOT))

import streamlit as st  
from backend import auth as _auth  
from backend import bq as _bq  
from backend import config  
from backend import data as _be  

META = _be.META
check_login, is_demo = _auth.check_login, _auth.is_demo
list_users, is_admin, add_user = _auth.list_users, _auth.is_admin, _auth.add_user
set_password, change_own_password = _auth.set_password, _auth.change_own_password
rename_user, delete_user = _auth.rename_user, _auth.delete_user
users_file = _auth.secrets_path
kpi_catalog, get_filters = _be.kpi_catalog, _be.get_filters


def read_join_keys(file, system):
    try:
        file.seek(0)
        return _bq.read_join_keys(file, system)
    except Exception as e:
        st.error(f"Base On List tidak terbaca: {e}")
        return None


@st.cache_data(ttl=600, show_spinner="Mengambil data...")
def load_data(region, signal, period, site, start, end, cell_list=None, cluster=False, bands=(),
              cluster_name=None):
    return _be.load_data(region, signal, period, site, start, end, cell_list, cluster, bands,
                         cluster_name)


@st.cache_data(ttl=1000, show_spinner="Mengambil data grafik dari Database...")
def load_chart(region, period, start, end, sites=(), keys=None, cluster=False):
    return _bq.chart_payload(region, period, start, end, list(sites), keys, cluster)


@st.cache_data(ttl=3600, show_spinner="Memuat daftar site...")
def _site_options(signal, region, period, keys=None):
    return _bq.list_sites(signal, region, period, keys)


def site_options(signal, region, period, keys=None):
    if signal not in config.BQ_DATASETS:
        return []
    try:
        return _site_options(signal, region, "Daily", keys)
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

@st.cache_data(ttl=3600, show_spinner=False)
def _partition_range(signal, region, period):
    return _bq.partition_range(signal, region, period)


def default_dates(signal, region, period):
    try:
        first, last = _partition_range(signal, region, period)
    except Exception:
        first, last = None, None
    if last is None:  
        last = date.today() - timedelta(days=1)
    start = last 
    if first:
        start = max(start, first)
    return start, last

@st.cache_data(ttl=3600, show_spinner="Mengambil data grafik 2G dari BigQuery...")
def load_chart_2g(region, period, start, end, sites=(), keys=None, cluster=False):
    from backend import bq_2g
    return bq_2g.chart_2g(region, period, start, end, list(sites), keys, cluster)