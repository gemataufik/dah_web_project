"""Cek koneksi & skema BigQuery (hanya metadata, tidak menjalankan query berbayar).

Jalankan dari folder yang berisi backend/ dan front_end/ (yaitu folder .streamlit):
    python -m backend.bq_check
"""
from backend import bq, config


def main():
    c = bq.client()
    print(f"Project: {config.BQ_PROJECT_ID}")
    for signal, dataset in config.BQ_DATASETS.items():
        ds = f"{config.BQ_PROJECT_ID}.{dataset}"
        exist = {t.table_id for t in c.list_tables(ds)}
        print(f"\nDataset {ds}: {len(exist)} tabel -> {sorted(exist)}")
        for period in config.BQ_PERIOD_PREFIX:
            for region in config.BQ_REGION_SERVER:
                name = bq.table_name(signal, region, period)
                print(f"\n[{region} / {period}] {name}  {'ADA' if name in exist else 'TIDAK ADA'}")
                if name not in exist:
                    continue
                t = c.get_table(f"{ds}.{name}")
                try:
                    col, ftype = bq.find_date_column(t)
                    print(f"  kolom tanggal terdeteksi: {col} ({ftype})")
                except ValueError as e:
                    print(f"  ! {e}")
                print(f"  baris: {t.num_rows:,} | kolom ({len(t.schema)}): " +
                      ", ".join(f"{f.name}:{f.field_type}" for f in t.schema[:15]) +
                      (" ..." if len(t.schema) > 15 else ""))


if __name__ == "__main__":
    main()
