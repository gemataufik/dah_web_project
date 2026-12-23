"""Halaman Summary Dashboard: ringkasan KPI per site dalam satu region."""
from datetime import date

import pandas as pd
import streamlit as st

import services
from charts import make_chart

cfg = services.config

with st.sidebar:
    region = st.radio("Region", cfg.REGIONS, horizontal=True)
    dates = st.date_input("Range date", (date(2026, 12, 10), date(2026, 12, 17)))

st.subheader("Summary Dashboard")
if len(dates) != 2:
    st.info("Pilih tanggal akhir pada Range date.")
    st.stop()

sites = services.get_filters(region, "4G")["sites"]
if not sites:
    st.info("Belum ada site di region ini.")
    st.stop()

data = pd.concat([services.load_data(region, "4G", "Daily", s, *dates) for s in sites],
                 ignore_index=True)
kpis = services.kpi_columns(data)
st.caption(f"{region} · HUAWEI · {len(sites)} site · {dates[0]} to {dates[1]} · Daily")

top = st.columns(4)
top[0].metric("Jumlah Site", data["site"].nunique())
top[1].metric("Jumlah Cell", data["cell"].nunique())
top[2].metric("Total Payload (GB)", f"{data['4G Payload (GB)'].sum():,.0f}")
top[3].metric("Rata-rata RRC Setup SR (%)", f"{data['RRC Setup SR (%)'].mean():.2f}")

with st.container(border=True, key="card_summary_payload"):
    st.markdown("**4G Payload (GB) per Site**")
    daily = data.groupby(["site", "time"], as_index=False)["4G Payload (GB)"].sum()
    st.plotly_chart(make_chart(daily, "4G Payload (GB)", "Line", by="site"),
                    key="summary_payload", width="stretch", theme=None)

st.caption("Rata-rata KPI per site")
summary = data.groupby("site")[kpis[:6]].mean().round(2).reset_index()
st.dataframe(summary, width="stretch", hide_index=True)