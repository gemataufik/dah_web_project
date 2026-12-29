"""Halaman Utama: HIGLIGHT KPI."""
from datetime import date

import streamlit as st

import services
from charts import make_chart, panels
from exports import build_ppt

cfg = services.config

# ---------- Sidebar (urutan: Signal, Region, Base On List, Mode, Site/Cluster, Period, Band, KPI, Tanggal) ----------
with st.sidebar:
    signal = st.radio("Signal", cfg.SIGNALS, index=1, horizontal=True)
    region = st.radio("Region", cfg.REGIONS, horizontal=True)
    file = st.file_uploader("Base On List", type="csv")
    cell_list = services.read_list(file, quiet=True) if file else None  # format lama (grafik data contoh)
    join_keys = services.read_join_keys(file) if file else None  # EnodeBID & Cell ID untuk Export BigQuery
    if join_keys is not None:
        st.caption(f"{len(join_keys):,} cell terbaca (EnodeBID, Cell ID)")

    with st.container(key="mode_row"):  # lebar kolom diatur CSS (style.css) agar toggle dekat label
        lbl, tgl = st.columns(2, vertical_alignment="center")
        lbl.markdown('<div class="side-label" style="margin:0">Mode</div>', unsafe_allow_html=True)
        mode_on = tgl.toggle("Mode", value=False, key="mode_on",  # OFF (bawaan): tanpa Site/Cluster; ON: Site/Cluster + select box
                             label_visibility="collapsed")
    cluster = False
    filters = services.get_filters(region, signal, cell_list)
    site, cluster_name = (), ()  # kosong = None = semua
    with st.container():  # tempat tetap: isi berubah saat toggle, posisi elemen di bawahnya tidak bergeser
        if mode_on:
            mode = st.radio("Tipe Mode", ["Site", "Cluster"], horizontal=True,
                            label_visibility="collapsed")
            cluster = mode == "Cluster"
            if cluster:  # mode Cluster wajib upload list dulu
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
                # semua site 7 hari terakhir dari BigQuery, tidak terpengaruh Base On List
                site_opts = services.site_options(signal, region, period_now)
                # pilihan lama dibuang hanya saat Signal / Region diganti; site ketikan tetap dipertahankan
                site_ctx = (signal, region)
                if st.session_state.get("site_ctx") != site_ctx:
                    st.session_state["site_ctx"] = site_ctx
                    st.session_state["site_pick"] = []
                    st.session_state.pop("site_applied", None)
                # tanpa form: setiap perubahan pilihan memuat ulang halaman, jadi label tombol ikut menyesuaikan
                if "site_pick" not in st.session_state:  # kotak Site baru muncul lagi
                    st.session_state.pop("site_applied", None)
                pick = st.multiselect("Site", site_opts, key="site_pick", accept_new_options=True,
                                      placeholder="Pilih / Ketik site_id")
                # rapikan ketikan manual (spasi, huruf kecil) dan buang yang dobel
                pick = tuple(dict.fromkeys(s if s in site_opts else s.strip().upper() for s in pick))
                if not pick:  # semua site dihapus
                    st.session_state.pop("site_applied", None)
                applied = st.session_state.get("site_applied", ())
                done = bool(pick) and pick == applied
                st.button("Berhasil" if done else "Terapkan", width="stretch", key="site_apply",
                          icon=":material/check:" if done else None,
                          on_click=st.session_state.__setitem__, args=("site_applied", pick))
                site = applied  # yang dipakai hanya site yang sudah diterapkan

    if not mode_on or cluster:  # keluar dari pilihan Site: status penerapan direset
        st.session_state.pop("site_applied", None)

    period = st.radio("Period", cfg.PERIODS, horizontal=True, key="period")
    st.markdown('<div class="side-label">Band</div>', unsafe_allow_html=True)
    bands = []
    with st.popover("Pilih band", width="stretch", disabled=cluster):
        if cell_list is None:
            st.info("(Kosong) Silakan upload CSV di Base On List.")
        else:
            options = services.get_filters(region, signal, cell_list, site)["bands"]
            bands = [b for b in options if st.checkbox(b, value=True, key=f"band_{b}")]

    catalog = services.kpi_catalog(signal)
    all_kpis = [k for group in catalog.values() for k in group]
    default_kpis = list(next(iter(catalog.values()), []))
    selected = st.multiselect("KPI Overview", all_kpis, default=default_kpis)
    dates = st.date_input("Range date", (date(2026, 12, 10), date(2026, 12, 17)))
    export_box = st.container()  # tempat tetap tombol Export (diisi di bagian bawah file)

export_keys = None if site else join_keys  # site dipilih: Base On List diabaikan saat export
if cluster:  # mode Cluster: hanya cell pada cluster yang dipilih (kosong = semua cluster)
    export_keys = None
    if join_keys is not None and "cluster" in join_keys:
        export_keys = join_keys[join_keys["cluster"].isin(cluster_name) if cluster_name
                                else join_keys["cluster"] != ""]
fname = (f"kpi_{region}_{period}_{dates[0]}_{dates[1]}" if len(dates) == 2 else "kpi") \
    + ("_cluster" if cluster else "_list" if export_keys is not None else "") + ("_site" if site else "")

# ---------- Export Data (BigQuery; Signal, Region, Period, Range date, Base On List, Site) ----------
with export_box:
    st.divider()
    st.markdown('<div class="side-label">Export</div>', unsafe_allow_html=True)
    list_ok = bool(site) or file is None or join_keys is not None  # list yang gagal dibaca tidak boleh diabaikan diam-diam
    can_export = signal == "4G" and len(dates) == 2 and list_ok \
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
        except ValueError as e:  # mis. data terlalu besar / konfigurasi
            bar.empty()
            st.error(str(e))
        except Exception as e:
            bar.empty()
            st.error(f"Gagal mengambil data BigQuery: {e}")
        else:
            bar.empty()
            if n_rows == 0:
                st.warning("Tidak ada data yang cocok dengan list / site pada rentang tanggal ini."
                           if export_keys is not None or site else "Tidak ada data pada rentang tanggal ini.")
            else:
                st.caption(f"{n_rows:,} baris")
                with st.expander("Rincian waktu"):  # untuk mencari tahap yang paling lambat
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
if cluster and cell_list is None:
    st.info("Mode Cluster membutuhkan list. Upload CSV di Base On List terlebih dahulu.")
    st.stop()
if len(dates) != 2:
    st.info("Pilih tanggal akhir pada Range date.")
    st.stop()
data = services.load_data(region, signal, period, site or None, *dates, cell_list, cluster, tuple(bands),
                          cluster_name or None)
if data.empty:
    st.warning("Tidak ada data untuk pilihan ini.")
    st.stop()

if cluster:
    scope = f"Cluster {', '.join(cluster_name)}" if cluster_name else f"Semua cluster · {data['cluster'].nunique()} cluster"
elif site:
    scope = f"Site {', '.join(site)} · {data['cell'].nunique()} cell"
else:
    scope = f"Semua site · {data['site'].nunique()} site · {data['cell'].nunique()} cell"
caption = f"{region} · HUAWEI · {scope} · {dates[0]} to {dates[1]} · {period}"
st.caption(caption)
st.caption("Catatan: grafik masih memakai data contoh. Export Data sudah memakai data BigQuery.")

groups = panels(data)
if not selected:  # grafik kosong, tapi menu Export tetap tersedia
    st.info("Pilih minimal satu KPI untuk menampilkan grafik.")
for kpi in selected:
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

# ---------- Export PPT (di bawah tombol Export Data) ----------
with export_box:
    if st.button("Export PPT", width="stretch"):
        if not selected:
            st.warning("Pilih minimal satu KPI untuk Export PPT.")
        else:
            modes = {k: st.session_state.get(f"mode_{k}") for k in selected}
            with st.spinner("Membuat PPT..."):
                ppt_bytes = build_ppt(data, selected, modes, caption)
            st.download_button("⬇ Unduh PPT", ppt_bytes, f"{fname}.pptx",
                               "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                               width="stretch", on_click="ignore", key="dl_ppt")
