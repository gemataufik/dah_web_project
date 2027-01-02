from backend.bq import _from_where, _job_config, _key_strings, _target, _weighted, full_table_id

CHART_KPIS_2G = {
    # dijumlahkan
    "SDCCH Traffic": "SUM(t.SDCCH_Traffic)",
    "TCH Traffic": "SUM(t.TCH_Traffic)",
    "2G Payload (GB)": "SUM(t.Total_Payload_GB)",
    "Total TCH Drop": "SUM(t.Total_TCH_Drop)",
    "TCH Block": "SUM(t.TCH_Block)",
    "SDCCH Block": "SUM(t.SDCCH_Block)",
    # persentase, dibobot dengan den
    "TBF Completion SR (%)": _weighted("TBF_Completion_SR", "TBF_Completion_SR_Den"),
    "TCH Availability (%)": _weighted("TCH_Availability", "TCH_Availability_Den"),
    "SDSR (%)": _weighted("SDSR_percent", "SDSR_Den"),
    "DL TBF Establish SR (%)": _weighted("Downlink_TBF_establisth_Success_rate",
                                         "Downlink_TBF_establisth_Success_rate_Den"),
    "UL TBF Establish SR (%)": _weighted("Uplink_TBF_establisth_Success_rate",
                                         "Uplink_TBF_establisth_Success_rate_Den"),
    "HOSR (%)": _weighted("HOSR_percent", "HOSR_Den"),
}


def chart_2g(region, period, start, end, sites=None, keys=None, cluster_mode=False):
    c, table_id, where, _ = _target("2G", region, period)
    time_col = "DATETIME(t.`day`, t.`hour`)" if period == "Hourly" else "DATETIME(t.`day`)"

    ks = _key_strings(keys)
    values = ", ".join(f"{expr} AS k{i}" for i, expr in enumerate(CHART_KPIS_2G.values()))
    names = {f"k{i}": name for i, name in enumerate(CHART_KPIS_2G)}
    if cluster_mode:
        sql = (f"SELECT {time_col} AS time, @clusters[OFFSET(i)] AS `cluster`, {values} "
               f"{_from_where(table_id, where, True, True)} GROUP BY 1, 2 ORDER BY 1, 2")
        job = c.query(sql, job_config=_job_config(start, end, ks, keys["cluster"].tolist()))
        df = job.result().to_dataframe(bqstorage_client=None, create_bqstorage_client=False)
        return df.rename(columns=names)

    # 2 angka di ujung cellname, mis. _MD01 / _MD04 = sector 1, _MD02 = 2, _MD03 = 3
    code = "REGEXP_EXTRACT(t.cellname, r'[A-Z]{2}([0-9]{2})(?:_|$)')"
    raw = f"IF(STARTS_WITH({code}, '0'), SUBSTR({code}, 2, 1), SUBSTR({code}, 1, 1))"
    sector = (f"CASE WHEN {raw} IN ('1','4','7') THEN '1' "
              f"WHEN {raw} IN ('2','5','8') THEN '2' "
              f"WHEN {raw} IN ('3','6','9') THEN '3' ELSE '?' END")

    base = _from_where(table_id, where, ks is not None, with_sites=bool(sites))
    head, extra = "", ""
    if not sites and ks is None:
        daily = base.replace(table_id, full_table_id("2G", region, "Daily"))  # cari site dari Daily
        head = (f"WITH pick AS (SELECT t.site_id AS site {daily} "
                f"AND REGEXP_CONTAINS(t.site_id, r'^[A-Z]{{3}}[0-9]{{3}}') GROUP BY site "
                f"HAVING SUM(t.Total_Payload_GB) > 0 ORDER BY SUM(t.Total_Payload_GB) LIMIT 1) ")
        extra = " AND t.site_id IN (SELECT site FROM pick)"

    site_col, cell_col, group = "t.site_id", "t.cellname", "1, 2, 3, 4"
    if not sites and ks is not None and len(ks) > 90:  # list besar: ringkas per sector di BigQuery
        site_col, cell_col, group = "'-'", "'Semua cell'", "1, 3"
    sql = (f"{head}SELECT {time_col} AS time, {site_col} AS site, {sector} AS sector, {cell_col} AS cell, "
           f"{values} {base}{extra} GROUP BY {group} ORDER BY {group}")
    job = c.query(sql, job_config=_job_config(start, end, ks, sites=sites))
    df = job.result().to_dataframe(bqstorage_client=None, create_bqstorage_client=False)
    df = df[df["sector"] != "?"]
    return df.rename(columns=names)