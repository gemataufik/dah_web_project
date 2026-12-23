"""Export data (CSV/ZIP) dan PPT."""
import io
import zipfile

import pandas as pd

from charts import COLORS, panels, short_name

MAX_CSV_MB = 300  # di atas ini, data dikirim sebagai ZIP


def data_download(data, fname):
    """Kembalikan (payload, nama_file, mime, label) untuk st.download_button."""
    csv_bytes = data.to_csv(index=False).encode("utf-8")
    if len(csv_bytes) > MAX_CSV_MB * 1024 * 1024:
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(f"{fname}.csv", csv_bytes)
        return zbuf.getvalue(), f"{fname}.zip", "application/zip", "⬇ Unduh Data (ZIP)"
    return csv_bytes, f"{fname}.csv", "text/csv", "⬇ Unduh Data (CSV)"


def build_ppt(data, selected, modes, caption):
    """PPT 16:9: slide judul + slide per KPI (maks. 3 grafik per slide, bisa diedit)."""
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_MARKER_STYLE
    from pptx.util import Inches, Pt

    rgb = lambda h: RGBColor.from_string(h.lstrip("#").upper())
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    def text(slide, s, x, y, w, h, size, bold=False, color="#222222"):
        tf = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
        tf.text = s
        run = tf.paragraphs[0].runs[0]
        run.font.size, run.font.bold, run.font.color.rgb = Pt(size), bold, rgb(color)

    cover = prs.slides.add_slide(blank)
    text(cover, "Dash MIMO", 0.8, 2.6, 11.5, 1, 40, True)
    text(cover, "KPI 4G Cell Level", 0.8, 3.5, 11.5, 0.6, 22)
    text(cover, caption, 0.8, 4.3, 11.5, 0.6, 12, color="#666666")

    groups = panels(data)
    for kpi in selected:
        area = modes.get(kpi) == "Area"
        for start in range(0, len(groups), 3):
            slide = prs.slides.add_slide(blank)
            text(slide, kpi, 0.5, 0.3, 12, 0.6, 24, True)
            text(slide, caption, 0.5, 0.9, 12, 0.4, 10, color="#666666")
            for n, (title, part, by) in enumerate(groups[start:start + 3]):
                pv = part.pivot_table(index="time", columns=by, values=kpi)
                fmt = "%d %b" if pv.index.hour.nunique() == 1 else "%d %b %H:00"
                cd = CategoryChartData()
                cd.categories = [t.strftime(fmt) for t in pv.index]
                for c in pv.columns:
                    vals = pv[c].fillna(0) if area else pv[c]
                    cd.add_series(short_name(c), [None if pd.isna(v) else float(v) for v in vals])
                kind = XL_CHART_TYPE.AREA_STACKED if area else XL_CHART_TYPE.LINE
                ch = slide.shapes.add_chart(kind, Inches(0.4 + n * 4.2), Inches(1.5),
                                            Inches(4.1), Inches(5.6), cd).chart
                ch.has_title = True
                ch.chart_title.text_frame.text = str(title)
                ch.chart_title.text_frame.paragraphs[0].runs[0].font.size = Pt(12)
                ch.has_legend = True
                ch.legend.position, ch.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
                ch.legend.font.size = Pt(8)
                ch.category_axis.tick_labels.font.size = Pt(8)
                ch.value_axis.tick_labels.font.size = Pt(8)
                ch.value_axis.major_gridlines.format.line.color.rgb = rgb("#DDDDDD")
                step = max(1, len(pv) // 6)
                cat = ch.category_axis._element
                ns = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
                anchor = cat.find(ns + "noMultiLvlLbl")  # urutan elemen harus sesuai skema
                for tag in ("tickLblSkip", "tickMarkSkip"):
                    el = cat.makeelement(ns + tag, {"val": str(step)})
                    if anchor is not None:
                        anchor.addprevious(el)
                    else:
                        cat.append(el)
                for i, s in enumerate(ch.plots[0].series):
                    color = rgb(COLORS[i % len(COLORS)])
                    if area:
                        s.format.fill.solid()
                        s.format.fill.fore_color.rgb = color
                    else:
                        s.format.line.color.rgb, s.format.line.width = color, Pt(1)
                        s.marker.style, s.smooth = XL_MARKER_STYLE.NONE, False
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
