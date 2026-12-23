"""Halaman Data: tabel data mentah per jam."""
import streamlit as st

import services
from exports import data_download
from ui.layout import site_picker

st.subheader("Data")
site, region, dates = site_picker()
data = services.load_data(region, "4G", "Hourly", site, *dates)
with st.sidebar:
    sectors = st.multiselect("Sector", sorted(data["sector"].unique()),
                             default=sorted(data["sector"].unique()))
    cols = st.multiselect("KPI", services.kpi_columns(data), default=services.kpi_columns(data)[:4])

data = data[data["sector"].isin(sectors)][["time", "sector", "cell", "band", *cols]]
st.caption(f"{region} · Site {site} · {len(data):,} baris")
st.dataframe(data, width="stretch", hide_index=True, height=560)

payload, out_name, mime, label = data_download(data, f"data_{site}_{dates[0]}_{dates[1]}")
st.download_button(label, payload, out_name, mime)
