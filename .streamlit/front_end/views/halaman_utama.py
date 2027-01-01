from datetime import date
import streamlit as st
import services
from charts import make_chart, panels
from exports import build_ppt

cfg = services.config

with st.sidebar:
    signal = st.radio("Signal", cfg.SIGNALS, index=1, horizontal=True)
    region = st.radio("Region", cfg.REGIONS, horizontal=True)
    file = st.file_uploader("Base On List", type="csv")
    cell_list = services.read_list(file, quiet=True) if file else None  
    join_keys = services.read_join_keys(file) if file else None 
    if join_keys is not None:
        st.caption(f"{len(join_keys):,} cell terbaca (EnodeBID, Cell ID)")

    with st.container(key="mode_row"):  
        lbl, tgl = st.columns(2, vertical_alignment="center")
        lbl.markdown('<div class="side-label" style="margin:0">Mode</div>', unsafe_allow_html=True)
        mode_on = tgl.toggle("Mode", value=False, key="mode_on",  
                             label_visibility="collapsed")
    cluster = False
    filters = services.get_filters(region, signal, cell_list)
    site, cluster_name = (), ()  
    with st.container():  
        if mode_on:
            mode = st.radio("Tipe Mode", ["Site", "Cluster"], horizontal=True,
                            label_visibility="collapsed")
            cluster = mode == "Cluster"
            if cluster:  
                has_cluster = join_keys is not None and "cluster" in join_keys
                cluster_opts = sorted(set(join_keys["cluster"]) - {""}) if has_cluster else []
                cluster_name = tuple(st.multiselect("Cluster", cluster_opts, disabled=not cluster_opts,
                                                    placeholder="Kosong = semua cluster"))
                if not cluster_opts:
                    st.markdown('<div style="display:flex; justify-content:center; align-items:center; gap:8px; min-height:44px; '
                                'background:#edf5ff; color:#2455b0; border-radius:10px; padding:6px 12px; margin-bottom:8px; '
                                'font-size:.8rem; font-weight:400; text-align:center; line-height:1.2">'
                                '<span style="font-size:1.15rem">⚠️</span>Upload List Untuk Memilih Cluster</div>',
                                unsafe_allow_html=True)
            else:
                period_now = st.session_state.get("period", cfg.PERIODS[0])
                site_opts = services.site_options(signal, region, period_now)
                site_ctx = (signal, region)
                if st.session_state.get("site_ctx") != site_ctx:
                    st.session_state["site_ctx"] = site_ctx
                    st.session_state["site_pick"] = None
                    st.session_state.pop("site_applied", None)
                
                if "site_pick" not in st.session_state:  
                    st.session_state.pop("site_applied", None)
                one = st.selectbox("Site", site_opts, index=None, key="site_pick",
                                   accept_new_options=True, placeholder="Pilih / Ketik 1 site_id")
                pick = [one] if one else []
                
                pick = tuple(dict.fromkeys(s if s in site_opts else s.strip().upper() for s in pick))
                if not pick:  
                    st.session_state.pop("site_applied", None)
                applied = st.session_state.get("site_applied", ())
                done = bool(pick) and pick == applied
                st.button("Berhasil" if done else "Terapkan", width="stretch", key="site_apply",
                          icon=":material/check:" if done else None,
                          on_click=st.session_state.__setitem__, args=("site_applied", pick))
                site = applied  

    if not mode_on or cluster:  
        st.session_state.pop("site_applied", None)

    period = st.radio("Period", cfg.PERIODS, horizontal=True, key="period")

    catalog = {g: [k for k in ks if k != "Inter Freq HO SR (%)"] for g, ks in services.kpi_catalog(signal).items()}
    all_kpis = [k for group in catalog.values() for k in group]
    picked = st.selectbox("KPI Overview", all_kpis, index=None, placeholder="Pilih KPI")
    selected = [picked] if picked else []
    dates = st.date_input("Range date", (date(2026, 12, 10), date(2026, 12, 17)))
    export_box = st.container()  

export_keys = None if site else join_keys  
if cluster:  
    export_keys = None
    if join_keys is not None and "cluster" in join_keys:
        export_keys = join_keys[join_keys["cluster"].isin(cluster_name) if cluster_name
                                else join_keys["cluster"] != ""]
fname = (f"kpi_{region}_{period}_{dates[0]}_{dates[1]}" if len(dates) == 2 else "kpi") \
    + ("_cluster" if cluster else "_list" if export_keys is not None else "") + ("_site" if site else "")


with export_box:
    st.divider()
    st.markdown('<div class="side-label">Export</div>', unsafe_allow_html=True)
    list_ok = bool(site) or file is None or join_keys is not None  
    list_2g = signal == "2G" and (cluster or (file is not None and not site))
    can_export = signal in cfg.BQ_DATASETS and not list_2g and len(dates) == 2 and list_ok \
        and (not cluster or (export_keys is not None and len(export_keys) > 0))
    if st.button("Export Data", width="stretch", disabled=not can_export,
                 help="Syarat: Signal 4G, Range date lengkap, dan Base On List (jika ada) terbaca"):
        bar = st.progress(0.0, text="Menghitung jumlah baris...")

        def on_progress(done, total):
            bar.progress(min(done / total, 1.0), text=f"Mengambil data: {done:,} / {total:,} baris")

        timings = {}
        try:
            payload, out_name, mime, n_rows = services.export_data(signal, region, period, *dates,
                                                                   fname, on_progress, timings, export_keys,
                                                                   site, include_site_id=bool(site), cluster_mode=cluster)
        except ValueError as e: 
            bar.empty()
            st.error(str(e))
        except Exception as e:
            bar.empty()
            st.error(f"Gagal Mengambil Data Dari Database: {e}")
        else:
            bar.empty()
            if n_rows == 0:
                st.warning("Tidak ada data yang cocok dengan list / site pada rentang tanggal ini."
                           if export_keys is not None or site else "Tidak ada data pada rentang tanggal ini.")
            else:
                st.caption(f"{n_rows:,} baris")
                with st.expander("Rincian waktu"):  
                    for k, v in timings.items():
                        st.caption(f"{k}: " + (f"{v:,.1f} {'MB' if 'MB' in k else 'detik'}"
                                               if isinstance(v, float) else v))
                st.download_button(f"⬇ Unduh Data ({'ZIP' if out_name.endswith('.zip') else 'CSV'})",
                                   payload, out_name, mime, width="stretch",
                                   on_click="ignore", key="dl_data")

# ---------- Konten ----------
st.subheader("HIGLIGHT KPI")
if not catalog:
    st.info(f"Data {signal} belum tersedia.")
    st.stop()
if cluster and (export_keys is None or export_keys.empty):
    st.info("Mode Cluster membutuhkan list dengan kolom EnodeBID, Cell ID, dan Cluster.")
    st.stop()
if len(dates) != 2:
    st.info("Pilih tanggal akhir pada Range date.")
    st.stop()
if file is not None and not site and join_keys is None:
    st.stop()  
try:
    data = services.load_chart(region, period, *dates, tuple(site), export_keys, cluster)
except Exception as e:
    st.error(f"Gagal mengambil data grafik: {e}")
    st.stop()
if data.empty:
    st.warning("Tidak ada data untuk pilihan ini.")
    st.stop()

if cluster:
    scope = f"Cluster {', '.join(cluster_name)}" if cluster_name else f"Semua cluster · {data['cluster'].nunique()} cluster"
elif site:
    scope = f"Site {', '.join(site)} · {data['cell'].nunique()} cell"
elif export_keys is not None:
    scope = f"List · {len(export_keys):,} cell"
else:
    scope = f"Site {data['site'].iloc[0]} (Default Site Terendah) · {data['cell'].nunique()} cell"
caption = f"{region} · HUAWEI · {scope} · {dates[0]} to {dates[1]} · {period}"
st.caption(caption)

groups = panels(data)
if not selected:  
    st.info("Pilih KPI untuk menampilkan grafik.")
PER_PAGE = 1


@st.fragment  
def kpi_cards():
    pages = [selected[i:i + PER_PAGE] for i in range(0, len(selected), PER_PAGE)]
    if not pages:
        return
    page = 0
    if len(pages) > 1:
        page = st.radio("Halaman KPI", range(len(pages)), horizontal=True, key="kpi_page",
                        format_func=lambda i: f"Halaman {i + 1}")
    for kpi in pages[page]:
        with st.container(border=True, key=f"card_{kpi}"):
            left, right = st.columns([4, 1])
            left.markdown(f"**{kpi}**")
            mode = right.radio("Tipe", ["Area", "Line"], key=f"mode_{kpi}", horizontal=True,
                               index=0 if kpi == "4G Payload (GB)" else 1,
                               label_visibility="collapsed")
            for row in range(0, len(groups), 3):
                chunk = groups[row:row + 3]
                for (title, part, by), col in zip(chunk, st.columns(len(chunk))):
                    col.markdown(f"<center>{title}</center>", unsafe_allow_html=True)
                    col.plotly_chart(make_chart(part, kpi, mode, by), key=f"{kpi}_{title}",
                                     width="stretch", theme=None)


kpi_cards()

# ---------- Export PPT (di bawah tombol Export Data) ----------
with export_box:
    if st.button("Export PPT", width="stretch"):
        if not selected:
            st.warning("Pilih minimal satu KPI untuk Export PPT.")
        else:
            modes = {k: st.session_state.get(f"mode_{k}") or ("Area" if k == "4G Payload (GB)" else "Line")
                     for k in selected}
            with st.spinner("Membuat PPT..."):
                ppt_bytes = build_ppt(data, selected, modes, caption)
            st.download_button("⬇ Unduh PPT", ppt_bytes, f"{fname}.pptx",
                               "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                               width="stretch", on_click="ignore", key="dl_ppt")