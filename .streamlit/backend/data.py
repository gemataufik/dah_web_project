"""
BACKEND DATA. Front end hanya memanggil fungsi publik di bawah; ganti isinya dengan
query BigQuery tanpa mengubah nama fungsi atau bentuk hasilnya.

FUNGSI PUBLIK (kontrak dengan front end)
  read_list(file)                -> DataFrame[cell, band, site, cluster]   (ValueError jika salah format)
  kpi_catalog(signal)            -> {kelompok: [nama KPI]}
  get_filters(region, signal, cell_list=None, site=None) -> {"sites": [...], "bands": [...], "clusters": [...]}
        (site boleh None, satu nama, atau list/tuple nama)
  load_data(region, signal, period, site, start, end, cell_list=None, cluster=False, bands=(), cluster_name=None)
        (site & cluster_name: None = semua, atau satu nama, atau list/tuple nama)
        -> DataFrame. cluster=False: kolom time, site, sector, cell, band + kolom KPI
                      cluster=True : kolom time, cluster + kolom KPI

ATURAN (sesuai rancangan)
  tanpa list            : semua cell milik `site` (tabel cell_<period>)
  list, cluster Off     : tabel cell_<period> di-join/filter ke list; site & band dari list
  list, cluster On      : tabel cell_<period>_Cluster, hanya cluster `cluster_name` (site/band diabaikan)
"""
import re
import zlib
from datetime import timedelta

import numpy as np
import pandas as pd

from backend import config

META = {"time", "site", "sector", "cell", "band", "cluster"}


# ======================= FUNGSI PUBLIK =======================
def read_list(file):
    df = pd.read_csv(file, sep=None, engine="python", encoding="utf-8-sig", dtype=str)
    df.columns = df.columns.str.strip().str.lower()
    if not {"cell", "band"} <= set(df.columns):
        raise ValueError("CSV harus punya kolom: cell, band")
    if "site" not in df:
        df["site"] = df["cell"].str.extract(r"^([A-Z]{3}\d{3})", expand=False).fillna("-")
    if "cluster" not in df:
        df["cluster"] = "CLUSTER"
    df = df[["cell", "band", "site", "cluster"]].dropna().apply(lambda c: c.str.strip())
    df["band"] = df["band"].str.upper()
    return df.drop_duplicates("cell").reset_index(drop=True)


def kpi_catalog(signal):
    return config.KPI_CATALOG.get(signal, {})


def _as_list(x):
    """None/kosong -> [] (artinya semua); string -> [string]; list/tuple -> list."""
    if x is None or x == "":
        return []
    return [x] if isinstance(x, str) else list(x)


def get_filters(region, signal, cell_list=None, site=None):
    if cell_list is None:
        return {"sites": config.SITES_BY_REGION.get(region, []), "bands": [], "clusters": []}
    picked = _as_list(site)
    rows = cell_list[cell_list["site"].isin(picked)] if picked else cell_list
    return {"sites": sorted(cell_list["site"].unique()), "bands": sorted(rows["band"].unique()),
            "clusters": sorted(cell_list["cluster"].unique())}


def load_data(region, signal, period, site, start, end, cell_list=None, cluster=False, bands=(),
              cluster_name=None):
    if signal != "4G":
        raise NotImplementedError("Data 2G belum tersedia")
    if cluster and cell_list is None:
        raise ValueError("Mode cluster membutuhkan list")
    # --- GANTI BAGIAN INI dengan query BigQuery (pilih tabel dari config.TABLES) ---
    picked_sites = _as_list(site)
    if cluster:
        sites = list(cell_list["site"].unique())
    elif picked_sites:
        sites = picked_sites
    else:  # tanpa pilihan site (None) -> semua site di list, atau semua site di region
        sites = (list(cell_list["site"].unique()) if cell_list is not None
                 else config.SITES_BY_REGION.get(region, []))
    if not sites:
        return pd.DataFrame()
    df = pd.concat([_sample_hourly(s, start, end) for s in sites], ignore_index=True)
    if cell_list is not None:
        df = df[df["cell"].isin(cell_list["cell"])]
        df = df.assign(band=df["cell"].map(cell_list.set_index("cell")["band"]))
    if bands and not cluster:
        df = df[df["band"].isin(bands)]
    df = _sample_period(df, period)
    if cluster:
        df = _sample_cluster(df, cell_list)
        picked_clusters = _as_list(cluster_name)
        if picked_clusters:  # BigQuery: WHERE cluster IN UNNEST(@cluster_name)
            df = df[df["cluster"].isin(picked_clusters)]
    return df
    # ------------------------------------------------------------------------------


# ======================= DATA CONTOH (hapus saat pakai BigQuery) =======================
_BAND_OF = {"E": "LTE2300", "F": "LTE1800", "L": "LTE2100", "R": "LTE900", "T": "LTE1800", "V": "LTE2300"}
_CELLS = {1: ["ME01", "MF01", "ML01", "MR01", "MT01", "MV01"],
          2: ["MT02", "VE02", "VL21", "VL22", "VL23", "VL24", "VR21", "VR22", "VR23"],
          3: ["ML03", "MR03", "MT03", "VE03"]}
# nama KPI: (nilai dasar, mengikuti trafik?)
_BASE = {"4G Payload (GB)": (4, True), "Avg User Number": (1.5, True),
         "RRC Setup SR (%)": (99.5, False), "ERAB Setup SR (%)": (99.3, False),
         "Service Drop Rate (%)": (0.3, False), "Intra Freq HO SR (%)": (98.5, False),
         "Inter Freq HO SR (%)": (97.5, False), "Availability 4G (%)": (99.8, False),
         "DL PRB Utilization (%)": (35, True), "UL PRB Utilization (%)": (20, True),
         "User DL Throughput (Mbps)": (18, False), "User UL Throughput (Mbps)": (4, False),
         "Rank2 Rate (%)": (30, False), "Rank4 Rate (%)": (8, False)}
_PAYLOAD, _SUM = "4G Payload (GB)", {"4G Payload (GB)", "Avg User Number"}


def _sample_hourly(site, start, end):
    rng = np.random.default_rng(zlib.crc32(site.encode()))
    times = pd.date_range(start, end + timedelta(days=1), freq="h", inclusive="left")
    hour = times.hour.to_numpy()
    load = 0.15 + np.exp(-((hour - 12) ** 2) / 18) + 0.8 * np.exp(-((hour - 20) ** 2) / 8)
    frames = []
    for sector, codes in _CELLS.items():
        for code in codes:
            df = pd.DataFrame({"time": times, "site": site, "sector": sector,
                               "cell": f"{site}{code}_CIPULUSKLN-TBG", "band": _BAND_OF[code[1]]})
            weight = rng.uniform(0.2, 1.2)
            for name, (base, traffic) in _BASE.items():
                noise = rng.normal(1, 0.2 if traffic else 0.004, len(times))
                df[name] = np.clip(base * noise * (load * weight if traffic else 1),
                                   0, 100 if "%" in name else None)
            frames.append(df)
    return pd.concat(frames, ignore_index=True)


def _sample_period(df, period):
    if period == "Hourly":
        return df
    keys = ["site", "sector", "cell", "band"]
    df = df.assign(day=df["time"].dt.normalize())
    if period == "BH":  # jam tersibuk per cell per hari
        idx = df.groupby(keys + ["day"])[_PAYLOAD].idxmax()
        return df.loc[idx].assign(time=lambda d: d["day"]).drop(columns="day")
    how = {k: ("sum" if k == _PAYLOAD else "mean") for k in _BASE}
    return df.groupby(keys + ["day"], as_index=False).agg(how).rename(columns={"day": "time"})


def _sample_cluster(df, cell_list):
    df = df.assign(cluster=df["cell"].map(cell_list.set_index("cell")["cluster"]))
    how = {k: ("sum" if k in _SUM else "mean") for k in _BASE}
    return df.groupby(["cluster", "time"], as_index=False).agg(how)