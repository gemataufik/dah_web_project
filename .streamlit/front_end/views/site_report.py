"""Halaman Site Report: ringkasan per cell."""
import streamlit as st

import services
from ui.layout import site_picker

st.subheader("Site Report")
site, region, dates = site_picker()
data = services.load_data(region, "4G", "Hourly", site, *dates)
kpis = services.kpi_columns(data)
st.caption(f"{region} · Site {site} · {dates[0]} to {dates[1]}")

top = st.columns(4)
top[0].metric("Jumlah Cell", data["cell"].nunique())
top[1].metric("Jumlah Sector", data["sector"].nunique())
top[2].metric("Jumlah Baris", f"{len(data):,}")
top[3].metric("Jumlah KPI", len(kpis))

summary = data.groupby(["sector", "cell", "band"])[kpis[:6]].mean().round(2).reset_index()
st.caption("Rata-rata per cell")
st.dataframe(summary, width="stretch", hide_index=True)
