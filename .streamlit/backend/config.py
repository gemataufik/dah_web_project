SIGNALS = ["2G", "4G"]
PERIODS = ["Hourly", "Daily", "BH"]
REGIONS = ["JABO_1", "JABO_2", "JABO_3"]


SITES_BY_REGION = {
    "JABO_1": ["BDB001"],
    "JABO_2": ["CONTOH002"],
    "JABO_3": ["CONTOH003"],
}


KPI_CATALOG = {
    "4G": {
        "Productivity": ["4G Payload (GB)", "Avg User Number"],
        "Accessibility": ["RRC Setup SR (%)", "ERAB Setup SR (%)"],
        "Retainability": ["Service Drop Rate (%)"],
        "Mobility": ["Intra Freq HO SR (%)", "Inter Freq HO SR (%)"],
        "Availability": ["Availability 4G (%)"],
        "Utilization": ["DL PRB Utilization (%)", "UL PRB Utilization (%)"],
        "Throughput": ["User DL Throughput (Mbps)", "User UL Throughput (Mbps)"],
        "MIMO": ["Rank2 Rate (%)", "Rank4 Rate (%)"],
    },
    "2G": {
        "Traffic": ["2G Payload (GB)", "SDCCH Traffic", "TCH Traffic"],
        "Accessibility": ["TCH Block", "SDCCH Block", "TBF Completion SR (%)", "SDSR (%)",
        "DL TBF Establish SR (%)", "UL TBF Establish SR (%)"],
        "Retainability": ["Total TCH Drop"],
        "Mobility": ["HOSR (%)"],
        "Availability": ["TCH Availability (%)"],
    },
}

# ===================== BigQuery  =====================
BQ_KEY_PATH = r"C:\gema\dash_web\.streamlit\backend\my-web-517310-dea1f653dce9.json" 
BQ_PROJECT_ID = "my-web-517310"
BQ_DATASETS = {"4G": "jabo_4G", "2G": "jabo_2G"}  # 2G menyusul


BQ_PERIOD_PREFIX = {"Hourly": "hourly", "Daily": "daily", "BH": "bh"}
BQ_REGION_SERVER = {"JABO_1": 1, "JABO_2": 2, "JABO_3": 3}  
BQ_TABLE_TEMPLATE = "{prefix}_{signal}_server_{server}_FIX"

BQ_DATE_COLUMN = "day"  # kolom tanggal di semua tabel (None = deteksi otomatis)
BQ_MAX_BYTES_BILLED = 10 * 1024 ** 3  # batas keamanan: query yang memproses > 20 GB akan ditolak BigQuery
BQ_MAX_EXPORT_ROWS = 2_000_000  # tabel Hourly sangat besar: range tanggal yang menghasilkan lebih dari ini ditolak
BQ_ZIP_ABOVE_ROWS = 200_000  # export dengan baris lebih dari ini dikirim sebagai ZIP (satu CSV di dalamnya)
BQ_CSV_ROWS_PER_FILE = 6_00_000  # CSV di dalam ZIP dipecah per sekian baris (batas Excel 1.048.576)
