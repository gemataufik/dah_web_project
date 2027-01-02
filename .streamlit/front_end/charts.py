import re
import plotly.graph_objects as go

COLORS = ["#6d6afc", "#22d3ee", "#34d399", "#fbbf24", "#fb7185", "#c084fc",
          "#60a5fa", "#f97316", "#a3e635"]


def short_name(name):
    m = re.search(r"[A-Z]{2}\d{2}(?=_)", name)  
    return m.group() if m else name


def panels(data):
    if "cluster" in data.columns:
        return [(c, g, "cluster") for c, g in data.groupby("cluster")]
    return [(f"Sector {s}", g, "cell") for s, g in data.groupby("sector")]


def make_chart(df, kpi, mode, by="cell"):
    if df[by].nunique() > 30:  
        how = "sum" if kpi in ("4G Payload (GB)", "Avg User Number", "2G Payload (GB)", "TCH Traffic",
                               "SDCCH Traffic", "Total TCH Drop", "TCH Block", "SDCCH Block") else "mean"
        label = "Total" if how == "sum" else "Rata-rata"
        df = df.groupby("time", as_index=False)[kpi].agg(how).assign(**{by: label})
    fig = go.Figure()
    for name, d in df.groupby(by):
        fig.add_trace(go.Scatter(
            x=d["time"], y=d[kpi], name=short_name(name), mode="lines",
            line=dict(width=1.4), hovertemplate=f"%{{x}}<br>%{{y:.2f}}<extra>{name}</extra>",
            stackgroup="one" if mode == "Area" else None))
    fig.update_layout(
        height=380, margin=dict(l=34, r=4, t=10, b=4), hovermode="closest", colorway=COLORS,
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#737a8f", size=11), showlegend=True,
        hoverlabel=dict(bgcolor="#171b28", bordercolor="#2b3145", font_color="#eef0f6"),
        legend=dict(orientation="h", y=-0.15, font=dict(size=10, color="#9aa1b4"),
                    maxheight=0.3, traceorder="normal"))
    fig.update_xaxes(showgrid=False, showline=False, showspikes=True, spikethickness=1,
                     spikecolor="#4b5268", spikedash="dot")
    fig.update_yaxes(gridcolor="rgba(255,255,255,0.05)", zeroline=False)
    return fig