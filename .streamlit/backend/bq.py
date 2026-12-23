"""Akses BigQuery. Tahap 1: ambil data mentah satu tabel (signal + region + period) per rentang tanggal.

Library Google di-import saat dipakai (bukan saat aplikasi start), jadi aplikasi tetap jalan
walau library belum terpasang: pip install google-cloud-bigquery db-dtypes pyarrow
"""
from pathlib import Path

from backend import config

_client = None
_creds = None
_DATE_HINTS = ("date", "time", "tanggal", "waktu", "hour", "datetime")


def table_name(signal, region, period):
    """Nama tabel (tanpa project/dataset), mis. hourly_4G_server_1_FIX."""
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
    """Satu koneksi BigQuery untuk seluruh aplikasi (service account dari file JSON)."""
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
    """Kembalikan (nama_kolom, tipe) kolom tanggal/waktu. Urutan: BQ_DATE_COLUMN -> kolom partisi -> tebak dari skema."""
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
    if pick is None:  # tidak ada kolom bertipe tanggal -> coba kolom STRING bernama mirip tanggal
        pick = next((n for n, t in schema.items() if t == "STRING" and any(h in n.lower() for h in _DATE_HINTS)), None)
    if pick is None:
        raise ValueError(f"Kolom tanggal tidak terdeteksi di tabel {table.table_id}. Isi BQ_DATE_COLUMN di "
                         f"backend/config.py. Kolom yang ada: {', '.join(schema)}")
    return pick, schema[pick]


def date_filter(col, ftype):
    """Klausa WHERE untuk rentang @start..@end (inklusif), dibuat agar partisi tabel bisa dihemat."""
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


def _job_config(start, end):
    from google.cloud import bigquery
    return bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("start", "DATE", start),
                          bigquery.ScalarQueryParameter("end", "DATE", end)],
        maximum_bytes_billed=config.BQ_MAX_BYTES_BILLED)


def _target(signal, region, period):
    """(client, table_id, klausa WHERE tanggal) untuk satu tabel."""
    c = client()
    table_id = full_table_id(signal, region, period)
    col, ftype = find_date_column(c.get_table(table_id))
    return c, table_id, date_filter(col, ftype)


def count_rows(signal, region, period, start, end):
    """Jumlah baris pada rentang tanggal (query ringan: hanya membaca kolom tanggal)."""
    c, table_id, where = _target(signal, region, period)
    sql = f"SELECT COUNT(*) AS n FROM `{table_id}` WHERE {where}"
    return int(next(iter(c.query(sql, job_config=_job_config(start, end)).result()))[0])


def _storage_client():
    """Klien BigQuery Storage Read API (jauh lebih cepat dari REST). None jika library belum terpasang."""
    try:
        from google.cloud import bigquery_storage
    except ImportError:
        return None
    client()  # pastikan kredensial sudah dimuat
    return bigquery_storage.BigQueryReadClient(credentials=_creds)


class _ZipSink:
    """File-like untuk pyarrow: byte CSV masuk antrian, thread terpisah mengompres ke dalam ZIP.

    Kompresi (zlib) berjalan paralel dengan pengunduhan/penulisan CSV, hasilnya tetap satu
    file ZIP berisi satu file CSV.
    """

    def __init__(self, zip_path, member):
        import queue
        import threading
        self._q = queue.Queue(maxsize=16)
        self._err = None
        self._pos = 0
        self.closed = False
        self.bytes_in = 0
        self._thread = threading.Thread(target=self._run, args=(zip_path, member), daemon=True)
        self._thread.start()

    def _run(self, zip_path, member):
        import zipfile
        try:
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
                with z.open(member, "w", force_zip64=True) as out:
                    while True:
                        chunk = self._q.get()
                        if chunk is None:
                            return
                        out.write(chunk)
        except Exception as e:
            self._err = e
            while self._q.get() is not None:  # kosongkan antrian agar penulis tidak macet
                pass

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


def _write_csv(rows, f, total, progress, storage):
    """Tulis hasil query ke file biner f sebagai CSV, per batch (Arrow -> CSV, tanpa pandas)."""
    import pyarrow as pa
    import pyarrow.csv as pacsv
    try:
        opts = pacsv.WriteOptions(quoting_style="needed")
    except TypeError:  # pyarrow lama
        opts = pacsv.WriteOptions()
    done, writer, time_cols = 0, None, set()
    for batch in rows.to_arrow_iterable(bqstorage_client=storage):
        if writer is None:
            # kolom TIME (start_hour, bh_time): tulis HH:MM:SS bila datanya bulat per detik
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
        if writer is None:
            writer = pacsv.CSVWriter(f, batch.schema, write_options=opts)
        writer.write_batch(batch)
        done += batch.num_rows
        if progress:
            progress(done, total)
    if writer is None:
        raise ValueError("Query tidak mengembalikan data.")
    writer.close()


def _export_once(rows, out_path, as_zip, n, progress, storage, tm):
    """Tulis satu kali ke out_path (CSV biasa, atau ZIP yang dikompres sambil menulis)."""
    if as_zip:
        sink = _ZipSink(out_path, out_path.with_suffix(".csv").name)
        try:
            _write_csv(rows, sink, n, progress, storage)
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


def export_data(signal, region, period, start, end, fname, progress=None, timings=None):
    """Ambil semua kolom pada rentang tanggal, ditulis bertahap ke file sementara (hemat memori).

    Jika baris > BQ_ZIP_ABOVE_ROWS hasilnya ZIP (satu CSV di dalamnya) yang dikompres sambil diunduh.
    progress(baris_selesai, total_baris) dipanggil tiap batch bila diberikan.
    timings (dict, opsional) diisi lama tiap tahap dalam detik + ukuran file dalam MB.
    Kembalikan (isi_file_bytes, nama_file, mime, jumlah_baris); jumlah_baris 0 jika kosong.
    ValueError jika baris melebihi BQ_MAX_EXPORT_ROWS.
    """
    import tempfile
    import time

    tm = timings if timings is not None else {}
    t0 = time.perf_counter()
    n = count_rows(signal, region, period, start, end)
    tm["hitung baris"] = time.perf_counter() - t0
    if n == 0:
        return None, None, None, 0
    if n > config.BQ_MAX_EXPORT_ROWS:
        raise ValueError(f"Data terlalu besar: {n:,} baris (batas {config.BQ_MAX_EXPORT_ROWS:,}). "
                         f"Persempit Range date.")
    c, table_id, where = _target(signal, region, period)
    t0 = time.perf_counter()
    job = c.query(f"SELECT * FROM `{table_id}` WHERE {where}", job_config=_job_config(start, end))
    rows = job.result(page_size=100_000)  # menunggu query selesai di server BigQuery
    tm["query BigQuery"] = time.perf_counter() - t0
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
            # service account belum punya izin Storage API -> ulangi lewat jalur REST (lebih lambat)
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
