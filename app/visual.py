"""Gráficos interativos (Plotly) com a identidade visual do site."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import stats

from .calculos import MESES

# ---------------------------------------------------------------- identidade
INK = "#0F2A3A"        # ardósia de rio — texto
INK_2 = "#4A6272"      # texto secundário
GRADE = "#DCE3E1"
SUPERFICIE = "#FFFFFF"
NEUTRO = "#EEF0EE"
SECO_3, SECO_2, SECO_1 = "#7A3E12", "#B8692B", "#E2B783"
UMIDO_1, UMIDO_2, UMIDO_3 = "#9CCBD1", "#3A8FA0", "#12566A"
AGUA = "#1F6F80"
COR_CLASSE = {
    "Extremamente seco": SECO_3, "Muito seco": SECO_2, "Seco": SECO_1,
    "Úmido": UMIDO_1, "Muito úmido": UMIDO_2, "Extremamente úmido": UMIDO_3,
}
ORDEM_CLASSES = ["Extremamente seco", "Muito seco", "Seco", "Úmido", "Muito úmido", "Extremamente úmido"]
ESCALA_DIV = [[0, SECO_3], [0.2, SECO_2], [0.4, "#E8CDA8"], [0.5, NEUTRO], [0.6, "#BFDDE1"], [0.8, UMIDO_2], [1, UMIDO_3]]
ESCALA_SEQ = [[0, "#F1F6F6"], [0.35, "#A9CFD5"], [0.7, "#3A8FA0"], [1, "#0D4252"]]
COR_ENSO = {"El Niño": "#D9622B", "La Niña": "#2667B8", "Neutro": "#9AA5B1"}
FONTE = "IBM Plex Sans, Segoe UI, sans-serif"


def _layout(fig: go.Figure, titulo: str = "", altura: int = 420, legenda: bool = True) -> go.Figure:
    fig.update_layout(
        title=dict(text=titulo, x=0, xanchor="left", font=dict(family="Archivo, " + FONTE, size=17, color=INK)),
        font=dict(family=FONTE, size=13, color=INK),
        paper_bgcolor=SUPERFICIE, plot_bgcolor=SUPERFICIE, height=altura,
        margin=dict(l=8, r=8, t=56 if titulo else 16, b=8),
        hoverlabel=dict(bgcolor=INK, font=dict(family=FONTE, color="#FFFFFF", size=13), bordercolor=INK),
        showlegend=legenda,
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0, font=dict(size=12),
                    bgcolor="rgba(0,0,0,0)"),
        modebar=dict(bgcolor="rgba(0,0,0,0)", color="#9AA5B1", activecolor=INK),
        separators=",.", hovermode="closest",
    )
    fig.update_xaxes(showgrid=False, linecolor=GRADE, tickcolor=GRADE, ticks="outside", zeroline=False,
                     tickfont=dict(color=INK_2))
    fig.update_yaxes(gridcolor=GRADE, gridwidth=1, zeroline=False, linecolor="rgba(0,0,0,0)",
                     tickfont=dict(color=INK_2))
    return fig


CONFIG = {"displaylogo": False, "locale": "pt-BR",
          "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
          "toImageButtonOptions": {"format": "png", "scale": 2}}


# ---------------------------------------------------------------- IAC
def iac_barras(iac: pd.DataFrame, nome: str = "", altura: int = 420) -> go.Figure:
    v = iac.dropna(subset=["IAC"])
    fig = go.Figure()
    for classe in ORDEM_CLASSES:
        d = v[v["Classe"] == classe]
        if d.empty:
            continue
        fig.add_bar(x=d["Ano"], y=d["IAC"], name=classe, width=0.8, marker=dict(color=COR_CLASSE[classe], cornerradius=3),
                    customdata=np.stack([d["Total"], d["Classe"]], axis=-1),
                    hovertemplate="<b>%{x}</b><br>IAC %{y:+.2f}<br>%{customdata[0]:,.0f} mm<br>%{customdata[1]}<extra></extra>")
    for lim in (-4, -2, 2, 4):
        fig.add_hline(y=lim, line=dict(color=GRADE, width=1, dash="dot"))
    fig.add_hline(y=0, line=dict(color=INK_2, width=1))
    fig.update_layout(barmode="overlay")
    fig.update_yaxes(title="IAC")
    fig.update_xaxes(range=[v["Ano"].min() - 0.8, v["Ano"].max() + 0.8])
    return _layout(fig, nome, altura)


def chuva_anual(iac: pd.DataFrame, nome: str = "", altura: int = 400) -> go.Figure:
    v = iac.dropna(subset=["IAC"])
    media = v["Total"].mean()
    fig = go.Figure()
    fig.add_bar(x=v["Ano"], y=v["Total"], name="Total anual", width=0.8, marker=dict(color="#A9CFD5", cornerradius=3),
                hovertemplate="<b>%{x}</b><br>%{y:,.0f} mm<extra></extra>")
    fig.add_scatter(x=v["Ano"], y=v["Total"].rolling(5, center=True).mean(), name="Média móvel de 5 anos",
                    mode="lines", line=dict(color=UMIDO_3, width=2.5),
                    hovertemplate="%{x}: %{y:,.0f} mm (média de 5 anos)<extra></extra>")
    if len(v) >= 4:
        r = stats.theilslopes(v["Total"], v["Ano"])
        fig.add_scatter(x=v["Ano"], y=r[1] + r[0] * v["Ano"], name=f"Tendência de Sen ({r[0]:+.1f} mm/ano)",
                        mode="lines", line=dict(color=SECO_2, width=2, dash="dash"), hoverinfo="skip")
    fig.add_hline(y=media, line=dict(color=INK_2, width=1, dash="dot"),
                  annotation_text=f"média {media:,.0f} mm".replace(",", "."), annotation_position="top left",
                  annotation_font=dict(color=INK_2, size=12))
    fig.update_yaxes(title="mm")
    fig.update_xaxes(range=[v["Ano"].min() - 0.8, v["Ano"].max() + 0.8])
    return _layout(fig, nome, altura)


def climatologia(tab: pd.DataFrame, quadra: list[str] | None = None, nome: str = "", altura: int = 380) -> go.Figure:
    med, q1, q3 = tab[MESES].mean(), tab[MESES].quantile(0.25), tab[MESES].quantile(0.75)
    cores = [UMIDO_2 if quadra and m in quadra else "#A9CFD5" for m in MESES]
    fig = go.Figure()
    fig.add_bar(x=MESES, y=med, name="Média", marker=dict(color=cores, cornerradius=4),
                customdata=np.stack([q1, q3], axis=-1),
                hovertemplate="<b>%{x}</b><br>média %{y:,.0f} mm<br>metade dos anos entre %{customdata[0]:,.0f} e %{customdata[1]:,.0f} mm<extra></extra>")
    fig.add_scatter(x=MESES, y=tab[MESES].median(), name="Mediana", mode="markers",
                    marker=dict(color=INK, size=9, symbol="line-ew-open", line=dict(width=2.5)),
                    hovertemplate="%{x}: mediana %{y:,.0f} mm<extra></extra>")
    fig.update_yaxes(title="mm")
    return _layout(fig, nome, altura)


def calor_mensal(tab: pd.DataFrame, nome: str = "", altura: int | None = None) -> go.Figure:
    t = tab[MESES].dropna(how="all")
    alt = altura or max(360, min(900, 16 * len(t) + 120))
    fig = go.Figure(go.Heatmap(
        z=t.values, x=MESES, y=t.index.astype(str), colorscale=ESCALA_SEQ, xgap=2, ygap=2,
        colorbar=dict(title=dict(text="mm", side="top"), thickness=12, outlinewidth=0),
        hovertemplate="<b>%{x} de %{y}</b><br>%{z:,.1f} mm<extra></extra>", hoverongaps=False))
    fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
    return _layout(fig, nome, alt, legenda=False)


# ---------------------------------------------------------------- SPI
def spi_area(serie: pd.Series, escala: int, nome: str = "", altura: int = 360) -> go.Figure:
    s = serie.dropna()
    pos, neg = s.clip(lower=0), s.clip(upper=0)
    fig = go.Figure()
    fig.add_scatter(x=s.index, y=pos, fill="tozeroy", mode="none", name="Acima do normal",
                    fillcolor="rgba(58,143,160,0.75)", hoverinfo="skip")
    fig.add_scatter(x=s.index, y=neg, fill="tozeroy", mode="none", name="Abaixo do normal",
                    fillcolor="rgba(184,105,43,0.8)", hoverinfo="skip")
    fig.add_scatter(x=s.index, y=s, mode="lines", line=dict(color="rgba(15,42,58,0.35)", width=0.8),
                    name=f"SPI-{escala}", showlegend=False,
                    hovertemplate="%{x|%m/%Y}<br>SPI-" + str(escala) + " %{y:+.2f}<extra></extra>")
    for lim, txt in ((-1, "seca moderada"), (-1.5, "severa"), (-2, "extrema")):
        fig.add_hline(y=lim, line=dict(color=SECO_3, width=1, dash="dot"), annotation_text=txt,
                      annotation_position="bottom left", annotation_font=dict(size=11, color=SECO_3))
    fig.update_yaxes(title=f"SPI-{escala}", range=[-3.5, 3.5])
    fig.update_layout(hovermode="x unified")
    return _layout(fig, nome, altura)


# ---------------------------------------------------------------- ENSO
def enso_dispersao(d: pd.DataFrame, nome_indice: str, altura: int = 400) -> go.Figure:
    fig = go.Figure()
    for fase in ("El Niño", "Neutro", "La Niña"):
        x = d[d["Fase"] == fase]
        if x.empty:
            continue
        fig.add_scatter(x=x["ENSO"], y=x["IAC"], mode="markers+text", name=fase, text=x["Ano"].astype(str),
                        textposition="top center", textfont=dict(size=10, color=INK_2),
                        marker=dict(color=COR_ENSO[fase], size=11, line=dict(color="#FFFFFF", width=2)),
                        hovertemplate="<b>%{text}</b><br>" + nome_indice + " %{x:+.2f} °C<br>IAC %{y:+.2f}<extra>" + fase + "</extra>")
    if len(d) >= 4:
        r = stats.theilslopes(d["IAC"], d["ENSO"])
        xs = np.linspace(d["ENSO"].min(), d["ENSO"].max(), 20)
        fig.add_scatter(x=xs, y=r[1] + r[0] * xs, mode="lines", name="Tendência", hoverinfo="skip",
                        line=dict(color=INK_2, width=1.5, dash="dash"))
    fig.add_vrect(x0=-0.5, x1=0.5, fillcolor=NEUTRO, opacity=0.6, line_width=0, layer="below")
    fig.add_hline(y=0, line=dict(color=GRADE, width=1))
    fig.update_xaxes(title=f"{nome_indice} na quadra chuvosa (°C)", showgrid=True, gridcolor=GRADE)
    fig.update_yaxes(title="IAC")
    return _layout(fig, "", altura)


def enso_composicao(comp: pd.DataFrame, altura: int = 300) -> go.Figure:
    ordem = [f for f in ("El Niño", "Neutro", "La Niña") if f in set(comp["Fase"])]
    c = comp.set_index("Fase").loc[ordem].reset_index()
    fig = go.Figure(go.Bar(
        x=c["IAC_medio"], y=c["Fase"], orientation="h",
        marker=dict(color=[COR_ENSO[f] for f in c["Fase"]], cornerradius=4),
        text=[f"{v:+.2f}  ({n} anos)" for v, n in zip(c["IAC_medio"], c["Anos"])], textposition="outside",
        cliponaxis=False, hovertemplate="%{y}: IAC médio %{x:+.2f}<extra></extra>"))
    fig.add_vline(x=0, line=dict(color=INK_2, width=1))
    fig.update_xaxes(title="IAC médio", showgrid=True, gridcolor=GRADE)
    fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
    return _layout(fig, "", altura, legenda=False)


# ---------------------------------------------------------------- comparações
def calor_iac(tab: pd.DataFrame, titulo: str = "", altura: int | None = None) -> go.Figure:
    """Linhas = localidades/bacias, colunas = anos, cor = IAC (cinza = sem dado)."""
    alt = altura or max(300, min(1100, 26 * len(tab) + 140))
    fig = go.Figure(go.Heatmap(
        z=tab.values, x=[str(c) for c in tab.columns], y=list(tab.index), colorscale=ESCALA_DIV,
        zmin=-6, zmax=6, zmid=0, xgap=1.5, ygap=2, hoverongaps=False,
        colorbar=dict(title=dict(text="IAC", side="top"), thickness=12, outlinewidth=0,
                      tickvals=[-6, -4, -2, 0, 2, 4, 6]),
        hovertemplate="<b>%{y}</b> · %{x}<br>IAC %{z:+.2f}<extra></extra>"))
    fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)", tickfont=dict(size=12, color=INK))
    fig.update_xaxes(nticks=14)
    _layout(fig, titulo, alt, legenda=False)
    fig.update_layout(plot_bgcolor="#D5DCDA")  # cinza onde não há dado
    return fig


def pci_linha(pci: pd.DataFrame, altura: int = 320) -> go.Figure:
    fig = go.Figure()
    for y0, y1, cor in ((0, 10, "#F4F7F6"), (10, 15, "#EAF0EF"), (15, 20, "#E0E8E6"), (20, 100, "#D5DFDC")):
        fig.add_hrect(y0=y0, y1=y1, fillcolor=cor, line_width=0, layer="below")
    fig.add_scatter(x=pci["Ano"], y=pci["PCI"], mode="lines+markers", line=dict(color=UMIDO_3, width=2),
                    marker=dict(size=6, color=UMIDO_3, line=dict(color="#FFFFFF", width=1.5)), name="PCI",
                    customdata=pci["Classe"], hovertemplate="<b>%{x}</b><br>PCI %{y:.1f}<br>%{customdata}<extra></extra>")
    fig.update_yaxes(title="PCI", range=[max(0, pci["PCI"].min() - 3), pci["PCI"].max() + 3])
    return _layout(fig, "", altura, legenda=False)


def ranking_barras(df: pd.DataFrame, col: str, titulo: str, sufixo: str = "", altura: int | None = None,
                   cor: str = AGUA) -> go.Figure:
    d = df.sort_values(col)
    alt = altura or max(280, 24 * len(d) + 90)
    fig = go.Figure(go.Bar(x=d[col], y=d.index, orientation="h", marker=dict(color=cor, cornerradius=3),
                           hovertemplate="%{y}: %{x:,.1f}" + sufixo + "<extra></extra>"))
    fig.update_xaxes(showgrid=True, gridcolor=GRADE)
    fig.update_yaxes(gridcolor="rgba(0,0,0,0)")
    return _layout(fig, titulo, alt, legenda=False)
