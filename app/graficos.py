"""Gráficos de estudo (matplotlib). Cada função devolve uma Figure pronta para a tela ou PNG."""
from __future__ import annotations

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from scipy import stats

from .calculos import CLASSES_IAC, MESES, cor_classe

FONTE = "DejaVu Sans"
COR_TEXTO = "#1f2933"
COR_GRADE = "#e4e7eb"
AZUL = "#2563eb"


def _fig(w=10, h=5.2):
    f = Figure(figsize=(w, h), dpi=100, layout="constrained")
    f.patch.set_facecolor("white")
    return f


def _estilo(ax, titulo, xl="", yl=""):
    ax.set_title(titulo, fontsize=13, fontweight="bold", color=COR_TEXTO, loc="left", pad=10)
    ax.set_xlabel(xl, color=COR_TEXTO)
    ax.set_ylabel(yl, color=COR_TEXTO)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#9aa5b1")
    ax.tick_params(colors="#52606d")
    ax.grid(axis="y", color=COR_GRADE, linewidth=0.8)
    ax.set_axisbelow(True)


def _legenda_classes(ax, presentes=None):
    itens = [Patch(color=c, label=f"{n}") for *_, n, c in CLASSES_IAC if presentes is None or n in presentes]
    ax.legend(handles=itens, loc="upper left", bbox_to_anchor=(1.0, 1.0), frameon=False, fontsize=9,
              title="Classe IAC", title_fontsize=9)


def grafico_iac(iac: pd.DataFrame, nome: str) -> Figure:
    v = iac.dropna(subset=["IAC"])
    f = _fig()
    ax = f.add_subplot()
    cores = [cor_classe(c) for c in v["Classe"]]
    ax.bar(v["Ano"], v["IAC"], color=cores, width=0.8, edgecolor="white", linewidth=0.5)
    ax.axhline(0, color="#52606d", linewidth=1)
    for lim in (2, 4, -2, -4):
        ax.axhline(lim, color="#9aa5b1", linewidth=0.7, linestyle=":")
    _estilo(ax, f"Índice de Anomalia de Chuva (IAC) — {nome}", "Ano", "IAC")
    ax.set_xlim(v["Ano"].min() - 1, v["Ano"].max() + 1)
    _legenda_classes(ax)
    return f


def grafico_precipitacao_anual(iac: pd.DataFrame, nome: str) -> Figure:
    v = iac.dropna(subset=["IAC"])
    f = _fig()
    ax = f.add_subplot()
    ax.bar(v["Ano"], v["Total"], color="#93c5fd", width=0.8, label="Total anual")
    media = v["Total"].mean()
    ax.axhline(media, color="#1e3a8a", linestyle="--", linewidth=1.3, label=f"Média = {media:.0f} mm")
    if len(v) >= 4:
        r = stats.theilslopes(v["Total"], v["Ano"])
        ax.plot(v["Ano"], r[1] + r[0] * v["Ano"], color="#dc2626", linewidth=1.8,
                label=f"Tendência de Sen = {r[0]:+.1f} mm/ano")
        mm = v["Total"].rolling(5, center=True).mean()
        ax.plot(v["Ano"], mm, color="#0f766e", linewidth=1.5, label="Média móvel 5 anos")
    _estilo(ax, f"Precipitação total anual — {nome}", "Ano", "Precipitação (mm)")
    ax.legend(frameon=False, fontsize=9, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    return f


def grafico_climatologia(tab: pd.DataFrame, nome: str) -> Figure:
    f = _fig()
    ax = f.add_subplot()
    med, dp = tab.mean(), tab.std()
    ax.bar(MESES, med, color=AZUL, alpha=0.85, yerr=dp, capsize=3, error_kw={"ecolor": "#9aa5b1", "lw": 1})
    ax.plot(MESES, tab.median(), "o-", color="#f59e0b", label="Mediana")
    for i, m in enumerate(med):
        ax.text(i, m / 2, f"{m:.0f}", ha="center", va="center", color="white", fontsize=8, fontweight="bold")
    _estilo(ax, f"Climatologia mensal (média ± desvio padrão) — {nome}", "", "Precipitação (mm)")
    ax.legend(frameon=False, fontsize=9)
    return f


def grafico_boxplot_mensal(tab: pd.DataFrame, nome: str) -> Figure:
    f = _fig()
    ax = f.add_subplot()
    dados = [tab[m].dropna().values for m in MESES]
    bp = ax.boxplot(dados, tick_labels=MESES, patch_artist=True, widths=0.6,
                    medianprops={"color": "#1e3a8a", "lw": 1.5},
                    flierprops={"marker": "o", "markersize": 3, "markerfacecolor": "#9aa5b1", "markeredgecolor": "none"})
    for b in bp["boxes"]:
        b.set(facecolor="#bfdbfe", edgecolor="#3b82f6")
    _estilo(ax, f"Distribuição da chuva mensal — {nome}", "", "Precipitação (mm)")
    return f


def grafico_mapa_calor(tab: pd.DataFrame, nome: str) -> Figure:
    t = tab.dropna(how="all")
    altura = max(4.5, min(12, 0.18 * len(t) + 1.8))
    f = _fig(10, altura)
    ax = f.add_subplot()
    im = ax.imshow(t.values, aspect="auto", cmap="YlGnBu", interpolation="nearest")
    ax.set_xticks(range(12), MESES)
    passo = max(1, len(t) // 25)
    ax.set_yticks(range(0, len(t), passo), [str(a) for a in t.index[::passo]])
    ax.set_title(f"Precipitação mensal por ano (mm) — {nome}", fontsize=13, fontweight="bold",
                 loc="left", color=COR_TEXTO)
    f.colorbar(im, ax=ax, label="mm", shrink=0.9)
    falhas = np.argwhere(np.isnan(t.values))
    if len(falhas):
        ax.scatter(falhas[:, 1], falhas[:, 0], marker="x", color="#dc2626", s=14, label="Falha (sem dado)")
        ax.legend(loc="upper left", bbox_to_anchor=(0, -0.06), frameon=False, fontsize=8)
    return f


def grafico_classes(iac: pd.DataFrame, nome: str) -> Figure:
    from .calculos import contagem_classes

    c = contagem_classes(iac)
    f = _fig(10, 4.8)
    ax = f.add_subplot(1, 2, 1)
    ax.barh(c["Classe"], c["Anos"], color=[cor_classe(n) for n in c["Classe"]])
    ax.invert_yaxis()
    for i, (a, p) in enumerate(zip(c["Anos"], c["%"])):
        ax.text(a + 0.2, i, f"{a} ({p:.0f}%)", va="center", fontsize=9, color=COR_TEXTO)
    _estilo(ax, "Anos por classe de IAC", "Nº de anos")
    ax.grid(axis="x", color=COR_GRADE)
    ax.grid(axis="y", visible=False)
    ax2 = f.add_subplot(1, 2, 2)
    nz = c[c["Anos"] > 0]
    ax2.pie(nz["Anos"], labels=nz["Classe"], colors=[cor_classe(n) for n in nz["Classe"]],
            autopct="%1.0f%%", startangle=90, wedgeprops={"edgecolor": "white"}, textprops={"fontsize": 8})
    ax2.set_title(f"Proporção — {nome}", fontsize=12, fontweight="bold", color=COR_TEXTO)
    return f


def grafico_iac_mensal(iac_m: pd.DataFrame, nome: str) -> Figure:
    t = iac_m.dropna(how="all")
    altura = max(4.5, min(12, 0.18 * len(t) + 1.8))
    f = _fig(10, altura)
    ax = f.add_subplot()
    import matplotlib
    cmap = matplotlib.colormaps["BrBG"].copy()
    cmap.set_bad("#cbd2d9")
    im = ax.imshow(np.ma.masked_invalid(t.values.astype(float)), aspect="auto", cmap=cmap, vmin=-6, vmax=6,
                   interpolation="nearest")
    ax.set_xticks(range(len(t.columns)), list(t.columns))
    passo = max(1, len(t) // 25)
    ax.set_yticks(range(0, len(t), passo), [str(a) for a in t.index[::passo]])
    ax.set_title(f"IAC mensal (cada mês comparado com ele mesmo) — {nome}", fontsize=13,
                 fontweight="bold", loc="left", color=COR_TEXTO)
    f.colorbar(im, ax=ax, label="IAC", shrink=0.9)
    return f


def grafico_comparacao(series: dict[str, pd.DataFrame]) -> Figure:
    """Compara o IAC de várias cidades/postos (linhas)."""
    f = _fig()
    ax = f.add_subplot()
    for nome, iac in series.items():
        v = iac.dropna(subset=["IAC"])
        ax.plot(v["Ano"], v["IAC"], marker="o", markersize=3, linewidth=1.4, label=nome)
    ax.axhline(0, color="#52606d", linewidth=1)
    _estilo(ax, "Comparação do IAC entre localidades", "Ano", "IAC")
    ax.legend(frameon=False, fontsize=9, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    return f


def grafico_comparacao_calor(series: dict[str, pd.DataFrame]) -> Figure:
    """Mapa de calor do IAC (localidades × anos) — legível mesmo com muitas cidades."""
    tab = None
    for nome, iac in series.items():
        s = iac.set_index("Ano")["IAC"].rename(nome)
        tab = s.to_frame() if tab is None else tab.join(s, how="outer")
    tab = tab.T
    f = _fig(11, max(3.2, 0.32 * len(tab) + 1.6))
    ax = f.add_subplot()
    import matplotlib
    cmap = matplotlib.colormaps["BrBG"].copy()
    cmap.set_bad("#cbd2d9")  # ano sem dado = cinza (não confundir com IAC perto de 0)
    im = ax.imshow(np.ma.masked_invalid(tab.values.astype(float)), aspect="auto", cmap=cmap, vmin=-6, vmax=6,
                   interpolation="nearest")
    ax.set_yticks(range(len(tab)), list(tab.index), fontsize=9)
    passo = max(1, -(-len(tab.columns) // 12))
    ax.set_xticks(range(0, len(tab.columns), passo), [str(a) for a in tab.columns[::passo]], fontsize=9)
    ax.set_title("IAC por localidade e ano (marrom = seco · verde-azulado = úmido · cinza = sem dado)", fontsize=13,
                 fontweight="bold", loc="left", color=COR_TEXTO)
    f.colorbar(im, ax=ax, label="IAC", shrink=0.9)
    return f


GRAFICOS = [
    ("IAC anual", "iac"),
    ("Precipitação anual + tendência", "anual"),
    ("Climatologia mensal", "clima"),
    ("Boxplot mensal", "box"),
    ("Mapa de calor (ano × mês)", "calor"),
    ("Classes do IAC", "classes"),
    ("IAC mensal", "iacm"),
]


def gerar(chave: str, r) -> Figure:
    """r = ResultadoAnalise (ver analise.py)."""
    return {
        "iac": lambda: grafico_iac(r.iac, r.nome),
        "anual": lambda: grafico_precipitacao_anual(r.iac, r.nome),
        "clima": lambda: grafico_climatologia(r.tabela, r.nome),
        "box": lambda: grafico_boxplot_mensal(r.tabela, r.nome),
        "calor": lambda: grafico_mapa_calor(r.tabela, r.nome),
        "classes": lambda: grafico_classes(r.iac, r.nome),
        "iacm": lambda: grafico_iac_mensal(r.iac_mensal, r.nome),
    }[chave]()
