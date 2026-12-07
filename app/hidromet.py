"""
Análises hidrometeorológicas: SPI, eventos de seca, sazonalidade (quadra chuvosa, PCI),
relação com o ENSO (El Niño / La Niña) e agregação por bacia.
"""
from __future__ import annotations

import math
import re

import numpy as np
import pandas as pd
from scipy import stats

from .calculos import MESES

# ----------------------------------------------------------------------------------------
# SPI — Índice de Precipitação Padronizada (McKee et al., 1993)
# ----------------------------------------------------------------------------------------
CLASSES_SPI = [
    (2.0, math.inf, "Extremamente úmido"),
    (1.5, 2.0, "Muito úmido"),
    (1.0, 1.5, "Moderadamente úmido"),
    (-1.0, 1.0, "Normal"),
    (-1.5, -1.0, "Moderadamente seco"),
    (-2.0, -1.5, "Severamente seco"),
    (-math.inf, -2.0, "Extremamente seco"),
]


def classe_spi(v: float) -> str:
    if v is None or pd.isna(v):
        return "Sem dado"
    for lo, hi, nome in CLASSES_SPI:
        if lo <= v < hi:
            return nome
    return "Normal"


def serie_continua(tab: pd.DataFrame) -> pd.Series:
    """Tabela Ano × Jan..Dez -> série mensal contínua (índice = primeiro dia do mês)."""
    s = tab[MESES].stack(future_stack=True)
    idx = pd.to_datetime([f"{int(a)}-{MESES.index(m) + 1:02d}-01" for a, m in s.index])
    return pd.Series(s.values.astype(float), index=idx).sort_index()


def spi(mensal: pd.Series, escala: int = 3, minimo_anos: int = 10) -> pd.Series:
    """SPI na escala de `escala` meses. Ajusta uma gama (com probabilidade de zero) para cada mês do ano."""
    acum = mensal.rolling(escala, min_periods=escala).sum()
    out = pd.Series(np.nan, index=acum.index)
    for m in range(1, 13):
        sel = acum.index.month == m
        x = acum[sel].dropna()
        if len(x) < minimo_anos:
            continue
        q = float((x <= 0).mean())
        pos = x[x > 0]
        if len(pos) < 5:
            continue
        try:
            a, _, escala_g = stats.gamma.fit(pos.values, floc=0)
        except Exception:
            continue
        h = q + (1 - q) * stats.gamma.cdf(x.values, a, loc=0, scale=escala_g)
        h = np.clip(h, 1e-6, 1 - 1e-6)
        out.loc[x.index] = stats.norm.ppf(h)
    return out


def eventos_seca(spi_s: pd.Series, limiar: float = -1.0) -> pd.DataFrame:
    """Teoria das corridas: sequências de meses com SPI abaixo do limiar."""
    eventos, atual = [], []
    for data, v in spi_s.items():
        if pd.notna(v) and v < limiar:
            atual.append((data, v))
        elif atual:
            eventos.append(atual)
            atual = []
    if atual:
        eventos.append(atual)
    linhas = []
    for ev in eventos:
        vals = [v for _, v in ev]
        linhas.append({
            "Início": ev[0][0].strftime("%m/%Y"), "Fim": ev[-1][0].strftime("%m/%Y"),
            "Duração (meses)": len(ev), "Severidade": float(-sum(vals)), "Pico do SPI": float(min(vals)),
            "Intensidade média": float(-np.mean(vals)),
        })
    return pd.DataFrame(linhas)


# ----------------------------------------------------------------------------------------
# Sazonalidade
# ----------------------------------------------------------------------------------------
def quadra_chuvosa(tab: pd.DataFrame) -> dict:
    """Os 4 meses consecutivos mais chuvosos (circular) e sua fração do total anual."""
    med = tab[MESES].mean()
    melhor, ini = -1.0, 0
    for i in range(12):
        soma = sum(med.iloc[(i + k) % 12] for k in range(4))
        if soma > melhor:
            melhor, ini = soma, i
    meses = [MESES[(ini + k) % 12] for k in range(4)]
    total = float(med.sum())
    return {"meses": meses, "numeros": [(ini + k) % 12 + 1 for k in range(4)],
            "rotulo": f"{meses[0]}–{meses[-1]}", "media_mm": melhor,
            "fracao": melhor / total if total else float("nan")}


def pci_anual(tab: pd.DataFrame) -> pd.DataFrame:
    """Índice de Concentração da Precipitação (Oliver, 1980) para anos completos."""
    t = tab[MESES].dropna()
    soma = t.sum(axis=1)
    pci = 100 * (t ** 2).sum(axis=1) / soma.pow(2)
    df = pd.DataFrame({"Ano": t.index.astype(int), "PCI": pci.values})
    df["Classe"] = pd.cut(df["PCI"], [0, 10, 15, 20, 1e9], right=True,
                          labels=["Uniforme", "Moderadamente sazonal", "Sazonal", "Fortemente sazonal"]).astype(str)
    return df[soma.values > 0]


# ----------------------------------------------------------------------------------------
# ENSO — El Niño / La Niña (NOAA/CPC)
# ----------------------------------------------------------------------------------------
URLS_ENSO = [
    ("RONI", "https://www.cpc.ncep.noaa.gov/data/indices/RONI.ascii.txt"),
    ("ONI", "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"),
]
_SAZONAIS = ["DJF", "JFM", "FMA", "MAM", "AMJ", "MJJ", "JJA", "JAS", "ASO", "SON", "OND", "NDJ"]


def ler_enso_texto(texto: str, nome: str) -> pd.DataFrame:
    """Lê os arquivos ASCII da CPC (colunas: estação, ano, [total], anomalia)."""
    linhas = []
    for ln in texto.splitlines():
        p = ln.split()
        if len(p) >= 3 and p[0].upper() in _SAZONAIS and re.fullmatch(r"\d{4}", p[1]):
            try:
                linhas.append((int(p[1]), _SAZONAIS.index(p[0].upper()) + 1, float(p[-1])))
            except ValueError:
                continue
    df = pd.DataFrame(linhas, columns=["ano", "mes", "valor"])
    df["indice"] = nome
    return df


def baixar_enso(timeout: int = 20) -> pd.DataFrame:
    import requests

    for nome, url in URLS_ENSO:
        try:
            r = requests.get(url, timeout=timeout, headers={"User-Agent": "IAC-Pernambuco/2.0"})
            r.raise_for_status()
            df = ler_enso_texto(r.text, nome)
            if len(df) > 100:
                return df
        except Exception:
            continue
    return pd.DataFrame(columns=["ano", "mes", "valor", "indice"])


def fase_enso(v: float) -> str:
    if pd.isna(v):
        return "Sem dado"
    return "El Niño" if v >= 0.5 else "La Niña" if v <= -0.5 else "Neutro"


def enso_por_ano(enso: pd.DataFrame, meses: list[int]) -> pd.DataFrame:
    """Média do índice nos meses indicados (ex.: a quadra chuvosa da cidade) para cada ano."""
    if enso.empty:
        return pd.DataFrame(columns=["Ano", "ENSO", "Fase"])
    e = enso[enso["mes"].isin(meses)].groupby("ano")["valor"].mean()
    df = pd.DataFrame({"Ano": e.index.astype(int), "ENSO": e.values})
    df["Fase"] = df["ENSO"].map(fase_enso)
    return df


def relacao_enso(iac: pd.DataFrame, enso_ano: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    d = iac.dropna(subset=["IAC"]).merge(enso_ano, on="Ano", how="inner")
    if len(d) < 5:
        return d, {}
    rho, p = stats.spearmanr(d["ENSO"], d["IAC"])
    comp = d.groupby("Fase").agg(Anos=("IAC", "size"), IAC_medio=("IAC", "mean"),
                                 Chuva_media=("Total", "mean")).reset_index()
    secos = d[d["IAC"] < -2]
    return d, {"rho": float(rho), "p": float(p), "n": len(d), "composicao": comp,
               "secos_em_el_nino": int((secos["Fase"] == "El Niño").sum()), "secos": len(secos)}


# ----------------------------------------------------------------------------------------
# Agregação por bacia / estado
# ----------------------------------------------------------------------------------------
def tabela_para_longo(tab: pd.DataFrame) -> pd.DataFrame:
    s = tab[MESES].stack(future_stack=True).reset_index()
    s.columns = ["ano", "mes", "valor"]
    s["mes"] = s["mes"].map(lambda m: MESES.index(m) + 1)
    return s.dropna(subset=["valor"])


def iac_rapido(tab: pd.DataFrame, ano_ini: int, ano_fim: int, minimo_anos: int = 20) -> pd.Series | None:
    """IAC (Rooy) dos anos completos de uma tabela mensal; None se a série for curta."""
    t = tab[(tab.index >= ano_ini) & (tab.index <= ano_fim)][MESES]
    tot = t.dropna().sum(axis=1)
    if len(tot) < minimo_anos:
        return None
    media = tot.mean()
    o = tot.sort_values()
    n = min(10, len(o) // 2)
    M, X = o.tail(n).mean(), o.head(n).mean()
    return tot.apply(lambda N: 3 * (N - media) / (M - media) if N >= media else -3 * (N - media) / (X - media))
