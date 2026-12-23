"""Dash MIMO. Jalankan dari folder dash_web:  streamlit run front_end/app.py"""
from pathlib import Path
import streamlit as st
import services
from ui.layout import load_css, topnav

LOGO = Path(__file__).parent / "static" / "logo_ijo.png"
st.set_page_config(page_title="Mr D",
                   page_icon=str(LOGO) if LOGO.exists() else "📡",
                   layout="wide")
load_css()

if not services.logged_in():
    pg = st.navigation([st.Page("views/login.py", title="Login", url_path="login")],
                       position="hidden")
else:
    pages = [
        st.Page("views/halaman_utama.py", title="Home", icon=":material/monitoring:",
                url_path="monitoring", default=True),
        st.Page("views/summary_dashboard.py", title="Summary Dashboard",
                icon=":material/dashboard:", url_path="summary"),
        st.Page("views/site_report.py", title="Site Report", icon=":material/cell_tower:",
                url_path="site-report"),
    ]
    if services.is_admin(st.session_state.get("user")):  # menu Admin hanya untuk user admin
        pages.append(st.Page("views/admin.py", title="Admin",
                             icon=":material/admin_panel_settings:", url_path="admin"))
    pg = st.navigation(pages, position="hidden")
    topnav(pages)
pg.run()