"""Halaman Login."""
import streamlit as st

import services

slot = st.empty()  # tempat tetap form login: dikosongkan sebelum pindah ke dashboard
login_ok = None
with slot.container():
    with st.container(key="loginbox"):
        st.markdown(
            '<div style="display:flex;align-items:center;gap:6px;margin:-6px 0 6px">'
            '<img src="/app/static/logo_putih.png" style="width:64px">'
            '<h3 style="margin:0">DATA CENTER</h3></div>',
            unsafe_allow_html=True)
        # st.caption("Silakan login untuk melanjutkan.")
        with st.form("login"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Login", width="stretch")
        if submitted:
            try:
                ok = services.check_login(username, password)
            except ValueError as e:  # secrets.toml rusak
                st.error(str(e))
            else:
                if ok:
                    login_ok = username
                else:
                    st.error("Username atau password salah.")
        if services.is_demo():  # belum ada .streamlit/secrets.toml
            st.caption("Akun demo: admin / admin123")

if login_ok:
    services.login(login_ok)
    slot.empty()  # buang form login SEKARANG, supaya tidak tersisa saat dashboard dimuat
    st.rerun()