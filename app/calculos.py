"""
Cálculos: série anual, IAC (Rooy, 1965), classificação, estatísticas descritivas
e testes de tendência (Mann-Kendall, declividade de Sen, Pettitt).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

# Classes do IAC (Freitas, 2005; Araújo et al., 2009)
CLASSES_IAC = [
    (4.0, math.inf, "Extremamente úmido", "#08519c"),
    (2.0, 4.0, "Muito úmido", "#3182bd"),
    (0.0, 2.0, "Úmido", "#9ecae1"),
    (-2.0, 0.0, "Seco", "#fdae6b"),
    (-4.0, -2.0, "Muito seco", "#e6550d"),
    (-math.inf, -4.0, "Extremamente seco", "#a63603"),
]


def classificar_iac(v: float) -> str:
    if v is None or pd.isna(v):
        return "Sem dado"
    # mesmos limites da planilha do projeto
    if v > 4:
        return "Extremamente úmido"
    if v >= 2:
        return "Muito úmido"
    if v >= 0:
        return "Úmido"
    if v >= -2:
        return "Seco"
    if v >= -4:
        return "Muito seco"
    return "Extremamente seco"


def cor_classe(nome: str) -> str:
    for *_, n, c in CLASSES_IAC:
        if n == nome:
            return c
    return "#bdbdbd"


# ----------------------------------------------------------------------------------------
def tabela_mensal(df_longo: pd.DataFrame) -> pd.DataFrame:
    """[ano, mes, valor] -> tabela Ano x (Jan..Dez)."""
    if df_longo.empty:
        return pd.DataFrame(columns=MESES)
    t = df_longo.pivot_table(index="ano", columns="mes", values="valor", aggfunc="mean")
    t = t.reindex(columns=range(1, 13))
    t.columns = MESES
    t.index.name = "Ano"
    return t


def zeros_suspeitos_para_falha(tab: pd.DataFrame, mediana_min: float = 30.0, freq_max: float = 0.25) -> pd.DataFrame:
    """
    Na APAC, "-" (gravado como 0 mm) significa "nenhum dia com chuva > 0 registrado": pode ser seca real ou
    falta de medição. Num mês em que o posto normalmente chove bastante (mediana ≥ 30 mm) e em que o zero é
    raro (< 25% dos anos), o zero é tratado como FALHA. Nos meses secos (zero comum) continua valendo 0 mm.
    """
    t = tab.copy()
    for m in t.columns:
        s = t[m].dropna()
        pos = s[s > 0]
        if len(pos) < 5:
            continue
        if pos.median() >= mediana_min and (s == 0).mean() < freq_max:
            t.loc[t[m] == 0, m] = np.nan
    return t


def combinar_postos(series: dict[str, pd.DataFrame], zeros_chuvosos_falha: bool = True) -> pd.DataFrame:
    """Média mês a mês de vários postos (ex.: todos os postos do município)."""
    tabs = [tabela_mensal(df) for df in series.values() if not df.empty]
    if zeros_chuvosos_falha:
        tabs = [zeros_suspeitos_para_falha(t) for t in tabs]
    if not tabs:
        return pd.DataFrame(columns=MESES)
    if len(tabs) == 1:
        return tabs[0]
    empilhado = pd.concat(tabs, keys=range(len(tabs)))
    return empilhado.groupby(level=1).mean()


# ----------------------------------------------------------------------------------------
# posto principal completado por outros postos (preenchimento de falhas por posto vizinho)
# ----------------------------------------------------------------------------------------
@dataclass
class Composicao:
    """Como juntar os postos de um município.

    modo = "media": média mês a mês de todos os postos (padrão antigo).
    modo = "principal": a série é a do 1º posto; as falhas são completadas pelos outros postos,
        na ordem em que aparecem (o 2º tem prioridade sobre o 3º etc.).
    preenchimento = "mes": completa cada mês em falha; "ano": troca o ano inteiro quando o
        posto principal não tem o ano completo e o posto complementar tem mais meses nele.
    ajuste_razao: multiplica o valor emprestado pela razão entre as médias anuais dos dois postos
        nos anos em que ambos estão completos (método da razão normal).
    """
    modo: str = "media"
    preenchimento: str = "mes"
    ajuste_razao: bool = False


def _fator_razao(principal: pd.DataFrame, outro: pd.DataFrame, minimo_anos: int = 5) -> tuple[float, int]:
    a = principal[principal.notna().sum(axis=1) == 12].sum(axis=1)
    b = outro[outro.notna().sum(axis=1) == 12].sum(axis=1)
    comuns = a.index.intersection(b.index)
    if len(comuns) < minimo_anos or b.loc[comuns].mean() <= 0:
        return 1.0, len(comuns)
    return float(a.loc[comuns].mean() / b.loc[comuns].mean()), len(comuns)


def compor_serie(series: dict[str, pd.DataFrame], comp: Composicao | None = None,
                 zeros_chuvosos_falha: bool = True) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Retorna (tabela Ano×mês, origem Ano×mês com o nome do posto de cada valor, informações).

    Na origem, "" = valor do posto principal (ou média, no modo média) e NaN = falha.
    """
    comp = comp or Composicao()
    tabs = {}
    for nome, df in series.items():
        if df is None or df.empty:
            continue
        t = tabela_mensal(df)
        tabs[nome] = zeros_suspeitos_para_falha(t) if zeros_chuvosos_falha else t
    info = {"modo": comp.modo, "postos": list(tabs), "fatores": {}, "preenchidos": {}}
    if not tabs:
        vazio = pd.DataFrame(columns=MESES)
        return vazio, vazio.copy(), info
    if comp.modo != "principal" or len(tabs) == 1:
        tab = combinar_postos(series, zeros_chuvosos_falha)
        origem = pd.DataFrame("", index=tab.index, columns=MESES).where(tab.notna())
        if comp.modo == "principal":
            info["principal"] = next(iter(tabs))
        return tab, origem, info

    nomes = list(tabs)
    principal = nomes[0]
    anos = sorted(set().union(*[set(t.index) for t in tabs.values()]))
    tab = tabs[principal].reindex(anos).astype(float)
    origem = pd.DataFrame("", index=tab.index, columns=MESES).where(tab.notna())
    base = tabs[principal]
    info["principal"] = principal
    for nome in nomes[1:]:
        outro = tabs[nome].reindex(anos).astype(float)
        fator, n_comuns = _fator_razao(base, tabs[nome]) if comp.ajuste_razao else (1.0, 0)
        info["fatores"][nome] = (fator, n_comuns)
        if comp.preenchimento == "ano":
            n_tab, n_outro = tab.notna().sum(axis=1), outro.notna().sum(axis=1)
            trocar = (n_tab < 12) & (n_outro > n_tab)
            for ano in tab.index[trocar]:
                tab.loc[ano] = outro.loc[ano] * fator
                origem.loc[ano] = pd.Series(nome, index=MESES).where(outro.loc[ano].notna())
            info["preenchidos"][nome] = int(outro.loc[trocar].notna().sum().sum())
        else:
            mask = tab.isna() & outro.notna()
            tab = tab.mask(mask, outro * fator)
            origem = origem.mask(mask, nome)
            info["preenchidos"][nome] = int(mask.sum().sum())
    tab.index.name = "Ano"
    return tab, origem, info


@dataclass
class OpcoesSerie:
    ano_ini: int | None = None
    ano_fim: int | None = None
    meses_minimos: int = 12
    preencher_falhas: bool = False  # preenche meses vazios com a média do mês
    zeros_chuvosos_falha: bool = True  # "-" (0 mm) em mês normalmente chuvoso = falha de medição


def preparar_serie(tab: pd.DataFrame, op: OpcoesSerie) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Retorna (tabela_mensal_final, anual) onde anual tem colunas:
    Ano, Total, Meses_validos, Falhas_preenchidas, Valido
    """
    t = tab.copy()
    if op.ano_ini:
        t = t[t.index >= op.ano_ini]
    if op.ano_fim:
        t = t[t.index <= op.ano_fim]
    if not t.empty:
        t = t.reindex(range(int(t.index.min()), int(t.index.max()) + 1))
        t.index.name = "Ano"
    validos = t.notna().sum(axis=1)
    preenchidos = pd.Series(0, index=t.index)
    if op.preencher_falhas and not t.empty:
        medias = t.mean()
        mask = t.isna()
        preenchidos = mask.sum(axis=1)
        t = t.fillna(medias)
    total = t.sum(axis=1, min_count=1)
    usados = t.notna().sum(axis=1)
    ok = (usados >= op.meses_minimos) & (usados > 0)
    anual = pd.DataFrame({
        "Ano": t.index, "Total": total.values, "Meses_validos": validos.values,
        "Falhas_preenchidas": preenchidos.values, "Valido": ok.values,
        # média dos meses com dado (coluna "Média - de jan a dez" da planilha); o IAC usa esta média
        "Media_mensal": (total / usados.where(usados > 0)).values,
    })
    return t, anual


def calcular_iac(anual: pd.DataFrame, n_extremos: int = 10) -> tuple[pd.DataFrame, dict]:
    """
    IAC de Rooy (1965):
        anomalia positiva: IAC =  3 (N - Nmed) / (M - Nmed)
        anomalia negativa: IAC = -3 (N - Nmed) / (X - Nmed)
    N = precipitação do ano; Nmed = média da série; M = média dos 10 maiores; X = média dos 10 menores.

    Como na planilha do projeto, N é a MÉDIA dos meses com dado no ano ("Média - de jan a dez"). Aqui ela
    é expressa em mm/ano (× 12): num ano com os 12 meses é exatamente o total anual, e o IAC é o mesmo da
    planilha (o índice não muda com a escala).
    """
    v = anual[anual["Valido"]].copy()
    if len(v) < 3:
        raise ValueError("Série muito curta para o IAC (são necessários anos completos).")
    n = min(n_extremos, len(v) // 2) or 1
    base = (v["Media_mensal"] * 12) if "Media_mensal" in v else v["Total"]
    ordenado = base.sort_values()
    media = base.mean()
    M = ordenado.tail(n).mean()
    X = ordenado.head(n).mean()

    def f(N):
        if N >= media:
            return 3 * (N - media) / (M - media) if M != media else 0.0
        return -3 * (N - media) / (X - media) if X != media else 0.0

    v["Anomalia_mm"] = base - media
    v["IAC"] = base.apply(f)
    v["Classe"] = v["IAC"].apply(classificar_iac)
    params = {"media": media, "M_10_maiores": M, "X_10_menores": X, "n_extremos": n,
              "n_anos": len(v), "ano_ini": int(v["Ano"].min()), "ano_fim": int(v["Ano"].max())}
    out = anual.merge(v[["Ano", "Anomalia_mm", "IAC", "Classe"]], on="Ano", how="left")
    out["Classe"] = out["Classe"].fillna("Sem dado (ano incompleto)")
    return out, params


def iac_mensal(tab: pd.DataFrame, n_extremos: int = 10) -> pd.DataFrame:
    """IAC calculado separadamente para cada mês (útil para ver a quadra chuvosa)."""
    res = {}
    for m in tab.columns:
        s = tab[m].dropna()
        if len(s) < 6:
            continue
        n = min(n_extremos, len(s) // 2)
        media, o = s.mean(), s.sort_values()
        M, X = o.tail(n).mean(), o.head(n).mean()
        res[m] = s.apply(lambda N: (3 * (N - media) / (M - media) if M != media else 0.0) if N >= media
                         else (-3 * (N - media) / (X - media) if X != media else 0.0))
    return pd.DataFrame(res).reindex(tab.index)


def contagem_classes(iac: pd.DataFrame) -> pd.DataFrame:
    nomes = [c[2] for c in CLASSES_IAC]
    cont = iac["Classe"].value_counts()
    total = int(iac["IAC"].notna().sum())
    linhas = [(n, int(cont.get(n, 0)), (100 * cont.get(n, 0) / total) if total else 0) for n in nomes]
    return pd.DataFrame(linhas, columns=["Classe", "Anos", "%"])


# ----------------------------------------------------------------------------------------
def estatisticas(serie: pd.Series) -> pd.DataFrame:
    s = serie.dropna()
    if s.empty:
        return pd.DataFrame(columns=["Estatística", "Valor"])
    d = [
        ("Nº de anos", len(s)),
        ("Média (mm)", s.mean()),
        ("Mediana (mm)", s.median()),
        ("Desvio padrão (mm)", s.std(ddof=1)),
        ("Coeficiente de variação (%)", 100 * s.std(ddof=1) / s.mean() if s.mean() else np.nan),
        ("Mínimo (mm)", s.min()),
        ("Máximo (mm)", s.max()),
        ("Amplitude (mm)", s.max() - s.min()),
        ("1º quartil (mm)", s.quantile(0.25)),
        ("3º quartil (mm)", s.quantile(0.75)),
        ("Assimetria", stats.skew(s, bias=False) if len(s) > 2 else np.nan),
        ("Curtose", stats.kurtosis(s, bias=False) if len(s) > 3 else np.nan),
    ]
    return pd.DataFrame(d, columns=["Estatística", "Valor"])


def climatologia(tab: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "Mês": tab.columns,
        "Média (mm)": tab.mean().values,
        "Mediana (mm)": tab.median().values,
        "Desvio (mm)": tab.std().values,
        "Mínimo (mm)": tab.min().values,
        "Máximo (mm)": tab.max().values,
        "% do total anual": (100 * tab.mean() / tab.mean().sum()).values if tab.mean().sum() else np.nan,
    })


def mann_kendall(x) -> dict:
    x = np.asarray(pd.Series(x).dropna(), dtype=float)
    n = len(x)
    if n < 4:
        return {}
    s = 0
    for k in range(n - 1):
        s += np.sign(x[k + 1:] - x[k]).sum()
    _, contagens = np.unique(x, return_counts=True)
    var = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in contagens)) / 18
    z = (s - 1) / math.sqrt(var) if s > 0 else (s + 1) / math.sqrt(var) if s < 0 else 0.0
    p = 2 * (1 - stats.norm.cdf(abs(z)))
    tau = s / (0.5 * n * (n - 1))
    if p < 0.05:
        tend = "Crescente (significativa a 5%)" if z > 0 else "Decrescente (significativa a 5%)"
    else:
        tend = "Sem tendência significativa (5%)"
    return {"n": n, "S": float(s), "Var(S)": var, "Z": z, "p-valor": p, "Tau de Kendall": tau, "Resultado": tend}


def sen_slope(anos, valores) -> dict:
    d = pd.DataFrame({"a": anos, "v": valores}).dropna()
    if len(d) < 4:
        return {}
    r = stats.theilslopes(d["v"], d["a"])
    return {"Declividade de Sen (mm/ano)": r[0], "Intercepto": r[1],
            "IC 95% inferior": r[2], "IC 95% superior": r[3],
            "Variação na década (mm)": r[0] * 10}


def pettitt(anos, valores) -> dict:
    d = pd.DataFrame({"a": anos, "v": valores}).dropna().reset_index(drop=True)
    x = d["v"].values
    n = len(x)
    if n < 6:
        return {}
    U = np.zeros(n)
    for t in range(n):
        U[t] = np.sign(x[:t + 1, None] - x[None, t + 1:]).sum() if t < n - 1 else 0
    K = np.max(np.abs(U))
    t = int(np.argmax(np.abs(U)))
    p = min(1.0, 2 * math.exp(-6 * K ** 2 / (n ** 3 + n ** 2)))
    antes, depois = x[: t + 1].mean(), x[t + 1:].mean() if t + 1 < n else float("nan")
    return {"Ano de mudança": int(d["a"].iloc[t]), "K": float(K), "p-valor": p,
            "Média antes (mm)": antes, "Média depois (mm)": depois,
            "Resultado": "Mudança significativa (5%)" if p < 0.05 else "Sem ponto de mudança significativo (5%)"}


def testes_tendencia(iac: pd.DataFrame) -> pd.DataFrame:
    v = iac.dropna(subset=["IAC"])
    linhas = []
    for nome, col in (("Precipitação anual", "Total"),):
        mk = mann_kendall(v[col])
        sn = sen_slope(v["Ano"], v[col])
        pt = pettitt(v["Ano"], v[col])
        for k, val in mk.items():
            linhas.append(("Mann-Kendall", nome, k, val))
        for k, val in sn.items():
            linhas.append(("Sen", nome, k, val))
        for k, val in pt.items():
            linhas.append(("Pettitt", nome, k, val))
    return pd.DataFrame(linhas, columns=["Teste", "Variável", "Parâmetro", "Valor"])


def resumo_texto(nome: str, iac: pd.DataFrame, params: dict, testes: pd.DataFrame) -> str:
    v = iac.dropna(subset=["IAC"])
    cont = contagem_classes(iac)
    umidos = int(v["IAC"].gt(0).sum())
    secos = int(v["IAC"].lt(0).sum())
    mais_seco = v.loc[v["IAC"].idxmin()]
    mais_umido = v.loc[v["IAC"].idxmax()]
    mk = testes[(testes["Teste"] == "Mann-Kendall") & (testes["Variável"] == "Precipitação anual")]
    res_mk = mk[mk["Parâmetro"] == "Resultado"]["Valor"].iloc[0] if not mk.empty else "—"
    p_mk = mk[mk["Parâmetro"] == "p-valor"]["Valor"].iloc[0] if not mk.empty else float("nan")
    sen = testes[(testes["Teste"] == "Sen") & (testes["Variável"] == "Precipitação anual")]
    sen_v = sen["Valor"].iloc[0] if not sen.empty else float("nan")
    linhas = [
        f"{nome} — período {params['ano_ini']}–{params['ano_fim']} ({params['n_anos']} anos completos).",
        f"Precipitação média anual: {params['media']:.1f} mm. Média dos {params['n_extremos']} anos mais chuvosos: "
        f"{params['M_10_maiores']:.1f} mm; dos {params['n_extremos']} mais secos: {params['X_10_menores']:.1f} mm.",
        f"Anos com IAC positivo (úmidos): {umidos}; negativos (secos): {secos}.",
        f"Ano mais seco: {int(mais_seco['Ano'])} (IAC {mais_seco['IAC']:.2f}, {mais_seco['Total']:.1f} mm — {mais_seco['Classe']}).",
        f"Ano mais úmido: {int(mais_umido['Ano'])} (IAC {mais_umido['IAC']:.2f}, {mais_umido['Total']:.1f} mm — {mais_umido['Classe']}).",
        "Distribuição por classe: " + "; ".join(f"{c}: {a} ({p:.0f}%)" for c, a, p in cont.itertuples(index=False, name=None)),
        f"Tendência (Mann-Kendall): {res_mk} (p = {p_mk:.3f}); declividade de Sen = {sen_v:.2f} mm/ano.",
    ]
    if params["n_anos"] < 30:
        linhas.append(f"⚠ Atenção: a série tem menos de 30 anos completos ({params['n_anos']}).")
    return "\n".join(linhas)
