import re
from pathlib import Path
import time
from backend import config
import tempfile
import time
import pandas as pd
from google.cloud import bigquery
from datetime import datetime
from datetime import timedelta
import queue
import threading
import zipfile
import pyarrow as pa
import pyarrow.csv as pacsv

_client = None
_creds = None
_KEY_SEP = "|"  
_MAX_LIST_KEYS = 200_000 
_CLUSTER_EXCLUDE = { 
    "Hourly": ("start_hour", "cellname", "enodeb_id", "local_cell_id", "site_id"),
    "Daily": ("cellname", "enodeb_id", "local_cell_id", "site_id"),
    "BH": ("cellname", "enodeb_id", "local_cell_id", "site_id", "bh_hour"),
}
_EXCLUDE_COLUMNS = ("site_id",)  
_DATE_HINTS = ("date", "time", "tanggal", "waktu", "hour", "datetime")


def table_name(signal, region, period):
    if signal not in config.BQ_DATASETS:
        raise ValueError(f"Signal {signal} belum tersedia di BigQuery.")
    if region not in config.BQ_REGION_SERVER:
        raise ValueError(f"Region {region} belum ada di BQ_REGION_SERVER (backend/config.py).")
    if period not in config.BQ_PERIOD_PREFIX:
        raise ValueError(f"Period {period} belum ada di BQ_PERIOD_PREFIX (backend/config.py).")
    return config.BQ_TABLE_TEMPLATE.format(prefix=config.BQ_PERIOD_PREFIX[period], signal=signal,
                                           server=config.BQ_REGION_SERVER[region])


def full_table_id(signal, region, period):
    return f"{config.BQ_PROJECT_ID}.{config.BQ_DATASETS[signal]}.{table_name(signal, region, period)}"

def client():
    global _client, _creds
    if _client is None:
        try:
            from google.cloud import bigquery
            from google.oauth2 import service_account
        except ImportError as e:
            raise RuntimeError("Library BigQuery belum terpasang. Jalankan: "
                               "pip install google-cloud-bigquery db-dtypes pyarrow") from e
        key = Path(config.BQ_KEY_PATH)
        if not key.exists():
            raise FileNotFoundError(f"File key BigQuery tidak ditemukan: {key}")
        creds = service_account.Credentials.from_service_account_file(str(key))
        _creds = creds
        _client = bigquery.Client(project=config.BQ_PROJECT_ID, credentials=creds)
    return _client


def find_date_column(table):
    schema = {f.name: f.field_type.upper() for f in table.schema}
    if config.BQ_DATE_COLUMN:
        if config.BQ_DATE_COLUMN not in schema:
            raise ValueError(f"BQ_DATE_COLUMN '{config.BQ_DATE_COLUMN}' tidak ada di tabel {table.table_id}. "
                             f"Kolom yang ada: {', '.join(schema)}")
        return config.BQ_DATE_COLUMN, schema[config.BQ_DATE_COLUMN]
    tp = getattr(table, "time_partitioning", None)
    if tp is not None and getattr(tp, "field", None) in schema:
        return tp.field, schema[tp.field]
    temporal = [n for n, t in schema.items() if t in ("DATE", "DATETIME", "TIMESTAMP")]
    hinted = [n for n in temporal if any(h in n.lower() for h in _DATE_HINTS)]
    pick = (hinted or temporal or [None])[0]
    if pick is None:  
        pick = next((n for n, t in schema.items() if t == "STRING" and any(h in n.lower() for h in _DATE_HINTS)), None)
    if pick is None:
        raise ValueError(f"Kolom tanggal tidak terdeteksi di tabel {table.table_id}. Isi BQ_DATE_COLUMN di "
                         f"backend/config.py. Kolom yang ada: {', '.join(schema)}")
    return pick, schema[pick]


def date_filter(col, ftype):
    c = f"`{col}`"
    if ftype == "DATE":
        return f"{c} BETWEEN @start AND @end"
    if ftype == "DATETIME":
        return f"{c} >= DATETIME(@start) AND {c} < DATETIME(DATE_ADD(@end, INTERVAL 1 DAY))"
    if ftype == "TIMESTAMP":
        return f"{c} >= TIMESTAMP(@start) AND {c} < TIMESTAMP(DATE_ADD(@end, INTERVAL 1 DAY))"
    if ftype == "STRING":
        return (f"COALESCE(SAFE_CAST({c} AS DATE), DATE(SAFE_CAST({c} AS DATETIME))) "
                f"BETWEEN @start AND @end")
    raise ValueError(f"Tipe kolom tanggal {ftype} ({col}) belum didukung.")


def _norm_header(h):
    return re.sub(r"[\s_\-]+", "", str(h).strip().lower())


def _norm_value(v):
    v = str(v).strip()
    return v[:-2] if re.fullmatch(r"\d+\.0", v) else v  


def read_join_keys(file):
    
    df = pd.read_csv(file, sep=None, engine="python", encoding="utf-8-sig", dtype=str)
    cols = {_norm_header(c): c for c in df.columns}
    missing = [name for name, key in (("EnodeBID", "enodebid"), ("Cell ID", "cellid")) if key not in cols]
    if missing:
        raise ValueError(f"CSV harus punya kolom {' dan '.join(missing)}. "
                         f"Kolom yang terbaca: {', '.join(map(str, df.columns))}")
    has_cluster = "cluster" in cols  
    pick = [cols["enodebid"], cols["cellid"]] + ([cols["cluster"]] if has_cluster else [])
    out = df[pick].dropna(subset=pick[:2]).copy()
    out.columns = ["enodeb_id", "local_cell_id"] + (["cluster"] if has_cluster else [])
    for k in ("enodeb_id", "local_cell_id"):
        out[k] = out[k].map(_norm_value)
    if has_cluster:
        out["cluster"] = out["cluster"].fillna("").astype(str).str.strip()
    out = out[(out[["enodeb_id", "local_cell_id"]] != "").all(axis=1)]
    out = out.drop_duplicates(["enodeb_id", "local_cell_id"]).reset_index(drop=True)
    if out.empty:
        raise ValueError("Tidak ada baris valid pada kolom EnodeBID dan Cell ID.")
    if len(out) > _MAX_LIST_KEYS:
        raise ValueError(f"List terlalu besar: {len(out):,} cell (batas {_MAX_LIST_KEYS:,}).")
    return out


def read_list_sites(file):
    df = pd.read_csv(file, sep=None, engine="python", encoding="utf-8-sig", dtype=str)
    cols = {_norm_header(c): c for c in df.columns}
    if "siteid" not in cols:
        return None
    values = df[cols["siteid"]].dropna().str.strip()
    return sorted(values[values != ""].unique())


def _key_strings(keys):
    """DataFrame (enodeb_id, local_cell_id) -> list 'enodeb_id|local_cell_id'; None jika tanpa list."""
    if keys is None:
        return None
    return (keys["enodeb_id"] + _KEY_SEP + keys["local_cell_id"]).tolist()


def _cluster_values(keys, period):
    """Daftar cluster searah dengan _key_strings(keys). Hanya period Hourly & bila list punya kolom Cluster."""
    if keys is None or period != "Hourly" or "cluster" not in keys.columns:
        return None
    return keys["cluster"].tolist()


def _select_list(table, with_cluster):
    """Daftar kolom SELECT sesuai urutan tabel. Bila with_cluster, kolom Cluster disisipkan SETELAH local_cell_id."""
    names = [f.name for f in table.schema if f.name not in _EXCLUDE_COLUMNS]
    label = "Cluster_list" if any(n.lower() == "cluster" for n in names) else "Cluster"  
    parts = []
    for n in names:
        parts.append(f"t.`{n}`")
        if with_cluster and n == "local_cell_id":
            parts.append(f"@clusters[OFFSET(i)] AS `{label}`")
    if with_cluster and not any(p.startswith("@clusters") for p in parts):
        parts.append(f"@clusters[OFFSET(i)] AS `{label}`")  
    return ", ".join(parts)


def _from_where(table_id, where, with_list, with_offset=False, with_sites=False):
    """FROM ... [INNER JOIN list] WHERE tanggal. Join pada (enodeb_id, local_cell_id) = (EnodeBID, Cell ID)."""
    offset = " WITH OFFSET AS i" if with_offset else ""  # posisi baris list -> cluster yang sama
    join = (f" JOIN UNNEST(@keys) AS k{offset} ON CONCAT(TRIM(t.enodeb_id), '{_KEY_SEP}', TRIM(t.local_cell_id)) = k"
            if with_list else "")
    if with_sites:  # hanya site yang dipilih user
        where = f"{where} AND t.`site_id` IN UNNEST(@sites)"
    return f"FROM `{table_id}` AS t{join} WHERE {where}"


def _job_config(start, end, key_strings=None, clusters=None, sites=None):
    params = [bigquery.ScalarQueryParameter("start", "DATE", start),
              bigquery.ScalarQueryParameter("end", "DATE", end)]
    if key_strings is not None:
        params.append(bigquery.ArrayQueryParameter("keys", "STRING", key_strings))
    if clusters is not None:
        params.append(bigquery.ArrayQueryParameter("clusters", "STRING", clusters))
    if sites:
        params.append(bigquery.ArrayQueryParameter("sites", "STRING", list(sites)))
    return bigquery.QueryJobConfig(query_parameters=params,
                                   maximum_bytes_billed=config.BQ_MAX_BYTES_BILLED)


def _target(signal, region, period):
    """(client, table_id, klausa WHERE tanggal, tabel) untuk satu tabel."""
    c = client()
    table_id = full_table_id(signal, region, period)
    table = c.get_table(table_id)
    col, ftype = find_date_column(table)
    return c, table_id, date_filter(col, ftype), table


def count_rows(signal, region, period, start, end, keys=None, sites=None):
    """Jumlah baris pada rentang tanggal (cadangan; jumlah baris biasanya diambil dari hasil query utama)."""
    c, table_id, where, _ = _target(signal, region, period)
    ks = _key_strings(keys)
    sql = f"SELECT COUNT(*) AS n {_from_where(table_id, where, ks is not None, with_sites=bool(sites))}"
    return int(next(iter(c.query(sql, job_config=_job_config(start, end, ks, sites=sites)).result()))[0])


def partition_range(signal, region, period):
    proj, ds, name = full_table_id(signal, region, period).split(".")
    sql = (f"SELECT MIN(partition_id), MAX(partition_id) "
           f"FROM `{proj}.{ds}.INFORMATION_SCHEMA.PARTITIONS` "
           f"WHERE table_name = @n AND partition_id NOT IN ('__NULL__', '__UNPARTITIONED__')")
    cfg = bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter("n", "STRING", name)])
    first, last = next(iter(client().query(sql, job_config=cfg).result()))
    if not first:
        return None, None
    to_date = lambda x: datetime.strptime(x, "%Y%m%d").date()
    return to_date(first), to_date(last)


def list_sites(signal, region, period, keys=None):
    c, table_id, where, _ = _target(signal, region, period)
    start, end = partition_range(signal, region, period)  
    if start is None:
        return []
    start = max(start, end - timedelta(days=6))  
    ks = _key_strings(keys)  
    sql = (f"SELECT DISTINCT t.`site_id` {_from_where(table_id, where, ks is not None)} "
           f"AND t.`site_id` IS NOT NULL AND t.`site_id` != '' ORDER BY 1")
    return [r[0] for r in c.query(sql, job_config=_job_config(start, end, ks)).result()]


def _storage_client():
    try:
        from google.cloud import bigquery_storage
    except ImportError:
        return None
    client()  
    return bigquery_storage.BigQueryReadClient(credentials=_creds)


class _ZipSink:

    def __init__(self, zip_path, member):
        self._q = queue.Queue(maxsize=16)
        self._err = None
        self._pos = 0
        self.closed = False
        self.bytes_in = 0
        self._thread = threading.Thread(target=self._run, args=(zip_path, member), daemon=True)
        self._thread.start()

    def _run(self, zip_path, member):
        try:
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
                while member is not None:
                    name, member = member, None
                    with z.open(name, "w", force_zip64=True) as out:
                        while True:
                            chunk = self._q.get()
                            if chunk is None:
                                return
                            if isinstance(chunk, str):  
                                member = chunk
                                break
                            out.write(chunk)
        except Exception as e:
            self._err = e
            while self._q.get() is not None:  
                pass

    def next_file(self, name):
        self._q.put(name)

    def write(self, data):
        if self._err:
            raise self._err
        data = bytes(data)
        self._q.put(data)
        self._pos += len(data)
        self.bytes_in += len(data)
        return len(data)

    def writable(self):
        return True

    def tell(self):
        return self._pos

    def flush(self):
        pass

    def close(self):
        if not self.closed:
            self.closed = True
            self._q.put(None)
            self._thread.join()
        if self._err:
            raise self._err


def _write_csv(rows, f, total, progress, storage, per_file=None, new_file=None):
    try:
        opts = pacsv.WriteOptions(quoting_style="needed")
    except TypeError:  # pyarrow lama
        opts = pacsv.WriteOptions()
    done, writer, time_cols = 0, None, None
    in_file, part = 0, 1
    for batch in rows.to_arrow_iterable(bqstorage_client=storage):
        if time_cols is None:
            
            time_cols = set()
            for i, fld in enumerate(batch.schema):
                if pa.types.is_time64(fld.type):
                    try:
                        batch.column(i).cast(pa.time32("s"))
                        time_cols.add(i)
                    except pa.ArrowInvalid:
                        pass
        if time_cols:
            batch = pa.record_batch([c.cast(pa.time32("s"), safe=False) if i in time_cols else c
                                     for i, c in enumerate(batch.columns)], names=batch.schema.names)
        while batch.num_rows:
            if per_file and in_file >= per_file:  
                writer.close()
                writer, in_file, part = None, 0, part + 1
                new_file(part)
            if writer is None:
                writer = pacsv.CSVWriter(f, batch.schema, write_options=opts)
            take = min(batch.num_rows, per_file - in_file) if per_file else batch.num_rows
            writer.write_batch(batch.slice(0, take))
            batch = batch.slice(take)
            in_file += take
            done += take
            if progress:
                progress(done, total)
    if writer is None:
        raise ValueError("Query tidak mengembalikan data.")
    writer.close()


def _export_once(rows, out_path, as_zip, n, progress, storage, tm):
    """Tulis satu kali ke out_path (CSV biasa, atau ZIP yang dikompres sambil menulis)."""
    if as_zip:
        per_file = config.BQ_CSV_ROWS_PER_FILE
        split = n > per_file
        name = lambda part: f"{out_path.stem}_part{part}.csv" if split else f"{out_path.stem}.csv"
        sink = _ZipSink(out_path, name(1))
        try:
            _write_csv(rows, sink, n, progress, storage, per_file, lambda p: sink.next_file(name(p)))
        except BaseException:
            try:
                sink.close()
            except Exception:
                pass
            raise
        sink.close()
        tm["ukuran CSV (MB)"] = sink.bytes_in / 1024 ** 2
        tm["ukuran ZIP (MB)"] = out_path.stat().st_size / 1024 ** 2
    else:
        with open(out_path, "wb") as f:
            _write_csv(rows, f, n, progress, storage)
        tm["ukuran CSV (MB)"] = out_path.stat().st_size / 1024 ** 2


def export_data(signal, region, period, start, end, fname, progress=None, timings=None, keys=None, sites=None,
                include_site_id=True, cluster_mode=False):


    tm = timings if timings is not None else {}
    c, table_id, where, table = _target(signal, region, period)
    t0 = time.perf_counter()
    ks = _key_strings(keys)
    clusters = _cluster_values(keys, period)  
    exclude = f" EXCEPT ({', '.join(_EXCLUDE_COLUMNS)})" if _EXCLUDE_COLUMNS else ""
    select = _select_list(table, True) if clusters is not None else f"t.*{exclude}"
    from_where = _from_where(table_id, where, ks is not None, clusters is not None, bool(sites))
    if include_site_id:
        select = f"t.`site_id`, {select}"
    if cluster_mode:  
        hidden = _CLUSTER_EXCLUDE[period] + ("cluster",) 
        skip = ", ".join(f"`{f.name}`" for f in table.schema if f.name.lower() in hidden)
        select = "@clusters[OFFSET(i)] AS `Cluster`, t.*" + (f" EXCEPT ({skip})" if skip else "")
        from_where = _from_where(table_id, where, True, True)
        clusters = keys["cluster"].tolist()
    job = c.query(f"SELECT {select} {from_where}",
                  job_config=_job_config(start, end, ks, clusters, sites))
    rows = job.result(page_size=100_000)  
    tm["query BigQuery"] = time.perf_counter() - t0
    n = rows.total_rows  
    if n is None:  
        n = count_rows(signal, region, period, start, end, keys, sites)
    if n == 0:
        return None, None, None, 0
    if n > config.BQ_MAX_EXPORT_ROWS:
        raise ValueError(f"Data terlalu besar: {n:,} baris (batas {config.BQ_MAX_EXPORT_ROWS:,}). "
                         f"Persempit Range date.")
    as_zip = n > config.BQ_ZIP_ABOVE_ROWS
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / f"{fname}.{'zip' if as_zip else 'csv'}"
        storage = _storage_client()
        tm["jalur unduh"] = "Storage API" if storage is not None else "REST (lambat)"
        t0 = time.perf_counter()
        try:
            _export_once(rows, out_path, as_zip, n, progress, storage, tm)
        except Exception as e:
            if storage is None or not _is_permission_error(e):
                raise

            tm["jalur unduh"] = "REST (izin Storage API ditolak)"
            _export_once(job.result(page_size=100_000), out_path, as_zip, n, progress, None, tm)
        tm["unduh + tulis" + (" + ZIP" if as_zip else " CSV")] = time.perf_counter() - t0
        mime = "application/zip" if as_zip else "text/csv"
        return out_path.read_bytes(), out_path.name, mime, n


def _is_permission_error(e):
    try:
        from google.api_core import exceptions as gex
        return isinstance(e, (gex.PermissionDenied, gex.Forbidden))
    except ImportError:
        return False

def _weighted(value, weight):
    """Rata-rata berbobot: SUM(nilai x den) / SUM(den)."""
    return (f"SAFE_DIVIDE(SUM(t.{value} * t.{weight}), "
            f"SUM(IF(t.{value} IS NULL, NULL, t.{weight})))")


CHART_KPIS = {
    "4G Payload (GB)": "SUM(t.total_payload_gb)",
    "Avg User Number": "SUM(t.avg_user_num)",
    "RRC Setup SR (%)": _weighted("rrc_setup_sr", "rrc_setup_sr_den"),
    "ERAB Setup SR (%)": _weighted("erab_setup_sr", "lte_erab_setup_den"),
    "Service Drop Rate (%)": _weighted("service_drop_rate", "service_drop_rate_den"),
    "Intra Freq HO SR (%)": _weighted("intra_fho_sr_pct", "intra_fho_sr_den"),
    "Availability 4G (%)": "AVG(t.radio_network_availability_rate)",
    "DL PRB Utilization (%)": _weighted("dl_prb_util_rate", "lte_prb_dl_den"),
    "UL PRB Utilization (%)": _weighted("ul_prb_util_rate", "lte_prb_ul_den"),
    "User DL Throughput (Mbps)": _weighted("user_dl_avg_thr_mbps", "lte_mean_user_dl_thr_den"),
    "User UL Throughput (Mbps)": _weighted("user_ul_avg_thr_mbps", "lte_mean_user_ul_thr_den"),
    "Rank2 Rate (%)": _weighted("Rank2_Rate_percent", "Rank2_Rate_DENUM"),
    "Rank4 Rate (%)": _weighted("Rank4_Rate_percent", "Rank4_Rate_DENUM"),
}


def chart_payload(region, period, start, end, sites=None, keys=None, cluster_mode=False, top_n=1):
    c, table_id, where, _ = _target("4G", region, period)
    ks = _key_strings(keys)
    time_col = "DATETIME(t.`day`, t.start_hour)" if period == "Hourly" else "DATETIME(t.`day`)"
    payload = ", ".join(f"{expr} AS k{i}" for i, expr in enumerate(CHART_KPIS.values()))
    clusters = None
    if cluster_mode:
        clusters = keys["cluster"].tolist()
        sql = (f"SELECT {time_col} AS time, @clusters[OFFSET(i)] AS `cluster`, {payload} "
               f"{_from_where(table_id, where, True, True)} GROUP BY 1, 2 ORDER BY 1, 2")
    else:
        code = "REGEXP_EXTRACT(t.cellname, r'[A-Z]{2}([0-9]{2})(?:_|$)')"
        sector = f"IFNULL(IF(STARTS_WITH({code}, '0'), SUBSTR({code}, 2, 1), SUBSTR({code}, 1, 1)), '?')"
        sector = (f"CASE WHEN {sector} IN ('1','4','7') THEN '1' "
                  f"WHEN {sector} IN ('2','5','8') THEN '2' "
                  f"WHEN {sector} IN ('3','6','9') THEN '3' ELSE '?' END")
        base = _from_where(table_id, where, ks is not None, with_sites=bool(sites))
        if sites or ks is not None:  
            head, series, extra, total = "", "t.cellname", "", "CAST(NULL AS INT64)"
        else:
            daily = base.replace(table_id, full_table_id("4G", region, "Daily"))  
            head = (f"WITH top_site AS (SELECT t.site_id AS site, COUNT(*) OVER() AS total_site {daily} "
                    f"AND REGEXP_CONTAINS(t.site_id, r'^[A-Z]{{3}}[0-9]{{3}}') GROUP BY site "
                    f"HAVING SUM(t.total_payload_gb) > 0 "
                    f"ORDER BY SUM(t.total_payload_gb) ASC LIMIT {int(top_n)}) ")
            series, extra = "t.cellname", " AND t.site_id IN (SELECT site FROM top_site)"
            total = "(SELECT MAX(total_site) FROM top_site)"
        site_col, group = "t.site_id", "1, 2, 3, 4"
        if not sites and ks is not None and len(ks) > 90:  
            site_col, series, group = "'-'", "'Semua cell'", "1, 3"
        sql = (f"{head}SELECT {time_col} AS time, {site_col} AS site, {sector} AS sector, {series} AS cell, "
               f"{payload}, {total} AS total_site {base}{extra} GROUP BY {group} ORDER BY {group}")
   
    t0 = time.perf_counter()
    job = c.query(sql, job_config=_job_config(start, end, ks, clusters, sites))
    rows = job.result()
    t1 = time.perf_counter()
    df = rows.to_dataframe(bqstorage_client=None, create_bqstorage_client=False)

    if "sector" in df.columns:  # tampilan selalu 3 sector: 4/7 -> 1, 5/8 -> 2, 6/9 -> 3
        df["sector"] = df["sector"].replace({"4": "1", "5": "2", "6": "3", "7": "1", "8": "2", "9": "3"})
        df = df[df["sector"].isin(["1", "2", "3"])]
    return df.rename(columns={f"k{i}": name for i, name in enumerate(CHART_KPIS)})