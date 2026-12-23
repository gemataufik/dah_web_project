"""Komponen tampilan bersama: CSS, navbar atas, pemilih site."""
from datetime import date
from pathlib import Path

import streamlit as st

import services


def load_css():
    css = (Path(__file__).parent / "style.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def topnav(pages):
    """Navbar atas: brand di kiri, menu halaman di tengah, Logout di pojok kanan."""
    with st.container(key="topnav"):
        left, mid, right = st.columns([7, 4, 1], vertical_alignment="center")
        left.markdown(
        '<span class="brand"><img src="/app/static/logo_ijo.png" alt="logo"> DATA Center </span>',
        unsafe_allow_html=True)
        with mid:
            with st.container(key="navmenu"):
                cols = st.columns(len(pages), vertical_alignment="center")
                for col, page in zip(cols, pages):
                    col.page_link(page)
        with right:
            if st.button("Logout", key="logout", icon=":material/logout:"):
                services.logout()
                st.rerun()


def site_picker():
    """Region + Site + Range date di sidebar (dipakai Site Report & Data)."""
    with st.sidebar:
        region = st.radio("Region", services.config.REGIONS, horizontal=True)
        site = st.selectbox("Site", services.get_filters(region, "4G")["sites"])
        dates = st.date_input("Range date", (date(2026, 12, 10), date(2026, 12, 17)))
    if not site:
        st.info("Belum ada site di region ini.")
        st.stop()
    if len(dates) != 2:
        st.info("Pilih tanggal akhir pada Range date.")
        st.stop()
    return site, region, dates
