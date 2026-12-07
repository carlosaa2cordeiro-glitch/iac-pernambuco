"""
IAC Pernambuco — chuva, secas e clima dos municípios e bacias de Pernambuco (dados da APAC).
Rodar localmente:  streamlit run streamlit_app.py
"""
from __future__ import annotations

import re
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from app import hidromet as hm
from app import visual as vz
from app.analise import ResultadoAnalise, analisar
from app.apac import chave_municipio, normalizar
from app.calculos import MESES, Composicao, OpcoesSerie, compor_serie
from app.planilha import gerar_planilha

RAIZ = Path(__file__).resolve().parent
DADOS = RAIZ / "dados"

st.set_page_config(page_title="IAC Pernambuco · chuva e secas", page_icon="🌧️", layout="wide",
                   initial_sidebar_state="expanded")

# =====================================================================================================
# estilo
# =====================================================================================================
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@112,600;112,800;125,800&family=IBM+Plex+Sans:wght@400;500;600&display=swap');
:root { --ink:#0F2A3A; --ink2:#4A6272; --nevoa:#F3F6F5; --linha:#DCE3E1; --agua:#1F6F80;
        --seco:#B8692B; --umido:#12566A; }
html, body, .stApp, .stMarkdown p, .stMarkdown li, label, input, textarea,
[data-testid="stWidgetLabel"] p, [data-baseweb="select"] div, .stButton button p, .stDownloadButton button p,
[data-testid="stCaptionContainer"], [data-testid="stExpander"] summary p { font-family: 'IBM Plex Sans', 'Segoe UI', sans-serif; }
h1, h2, h3, h4 { font-family: 'Archivo', 'IBM Plex Sans', sans-serif !important; font-stretch: 112%; color: var(--ink);
                 letter-spacing: -0.01em; }
h2 { font-size: 1.55rem !important; font-weight: 800 !important; margin-top: .6rem !important; }
h3 { font-size: 1.15rem !important; font-weight: 600 !important; }
.stApp { background: var(--nevoa); }
.block-container { padding-top: 4.2rem; max-width: 1320px; }
[data-testid="stAppDeployButton"], #MainMenu { display: none; }
[data-testid="stSidebar"] { background: #FFFFFF; border-right: 1px solid var(--linha); }
[data-testid="stSidebar"] h3 { font-size: 1rem !important; }
[data-testid="stMetric"] { background: #FFFFFF; border: 1px solid var(--linha); border-left: 4px solid var(--agua);
                           border-radius: 6px; padding: 12px 16px; }
[data-testid="stMetricValue"] { font-family: 'Archivo', sans-serif; font-stretch: 112%; font-weight: 800;
                                color: var(--ink); font-size: 1.6rem; font-variant-numeric: tabular-nums; }
[data-testid="stMetricLabel"] p { color: var(--ink2); font-size: .86rem; }
[data-testid="stPlotlyChart"] { background: #FFFFFF; border: 1px solid var(--linha); border-radius: 8px; padding: 6px; }
p, li { line-height: 1.55; }
.lede { color: var(--ink2); max-width: 72ch; font-size: 1.02rem; margin: -.3rem 0 1rem 0; }
.nota { color: var(--ink2); font-size: .88rem; max-width: 80ch; }

/* ---------- abertura: listras de chuva de Pernambuco ---------- */
.hero { background: var(--ink); color: #E9F1F0; border-radius: 10px; padding: 34px 36px 26px; margin-bottom: 26px; }
.hero h1 { color: #FFFFFF !important; font-weight: 800 !important; font-stretch: 125% !important;
           font-size: clamp(2rem, 4.2vw, 3.3rem) !important; line-height: 1.02 !important; margin: 0 0 10px 0 !important;
           padding: 0 !important; max-width: 22ch; }
.hero p { color: #C3D4D3; max-width: 62ch; margin: 0 0 22px 0; font-size: 1.04rem; }
.listras { display: flex; height: 150px; border-radius: 4px; overflow: hidden; gap: 1px; background: #0A1E2A; }
.listras div { flex: 1 1 0; transform-origin: bottom; animation: sobe .9s cubic-bezier(.2,.7,.2,1) both; }
.listras div:hover { outline: 2px solid #FFFFFF; outline-offset: -2px; }
@keyframes sobe { from { transform: scaleY(0); opacity: 0; } to { transform: scaleY(1); opacity: 1; } }
@media (prefers-reduced-motion: reduce) { .listras div { animation: none; } }
.eixo { display: flex; justify-content: space-between; color: #8FA9AC; font-size: .82rem; margin-top: 8px;
        font-variant-numeric: tabular-nums; }
.escala { display: flex; align-items: center; gap: 10px; color: #C3D4D3; font-size: .85rem; margin-top: 14px; }
.escala span.barra { width: 180px; height: 10px; border-radius: 2px;
     background: linear-gradient(90deg, #7A3E12, #B8692B, #E8CDA8, #EEF0EE, #BFDDE1, #3A8FA0, #12566A); }
.numeros { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0; margin: 4px 0 18px 0;
           border-top: 1px solid var(--linha); border-bottom: 1px solid var(--linha); }
.numeros div { padding: 14px 18px; border-right: 1px solid var(--linha); }
.numeros div:last-child { border-right: none; }
.numeros b { display: block; font-family: 'Archivo', sans-serif; font-stretch: 112%; font-size: 1.9rem; color: var(--ink);
             font-variant-numeric: tabular-nums; }
.numeros span { color: var(--ink2); font-size: .9rem; }
@media (max-width: 760px) { .numeros { grid-template-columns: repeat(2, 1fr); } .hero { padding: 24px 20px; } }
</style>
""", unsafe_allow_html=True)


# =====================================================================================================
# dados e cálculos (em cache)
# =====================================================================================================
@st.cache_data(show_spinner="Carregando a base da APAC…")
def carregar_base():
    postos = pd.read_csv(DADOS / "postos.csv", dtype=str).fillna("") if (DADOS / "postos.csv").exists() \
        else pd.DataFrame(columns=["codigo", "nome", "municipio", "mesorregiao", "primeiro_ano", "ultimo_ano",
                                   "anos_completos", "meses_com_dado"])
    for c in ("anos_completos", "meses_com_dado"):
        postos[c] = pd.to_numeric(postos[c], errors="coerce").fillna(0).astype(int)
    chuva = pd.read_csv(DADOS / "chuva_mensal.csv.gz", dtype={"posto": str}) \
        if (DADOS / "chuva_mensal.csv.gz").exists() else pd.DataFrame(columns=["posto", "ano", "mes", "valor"])
    bacias = pd.read_csv(DADOS / "bacias.csv", sep=";", dtype=str).fillna("")
    bacias["chave"] = bacias["municipio"].map(chave_municipio)
    atualizado = (DADOS / "atualizado.txt").read_text(encoding="utf-8").strip() \
        if (DADOS / "atualizado.txt").exists() else "—"
    oficiais = dict(zip(bacias["chave"], bacias["municipio"]))
    postos["chave"] = postos["municipio"].map(chave_municipio)
    nomes = {}
    for k, g in postos.groupby("chave"):
        if k in oficiais:
            nomes[k] = oficiais[k]
        else:
            cont = g["municipio"].map(lambda x: re.sub(r"\s+", " ", x).strip()).value_counts()
            nomes[k] = max(cont.index, key=lambda x: (cont[x], sum(ch > "~" for ch in x)))
    postos["cidade"] = postos["chave"].map(nomes)
    return postos, chuva, bacias, atualizado


postos_df, chuva_df, bacias_df, atualizado_em = carregar_base()
com_dado = postos_df[postos_df["meses_com_dado"] > 0]
CIDADES = {c: g for c, g in com_dado.groupby("cidade")}
CHUVA_POR_POSTO = {k: g[["ano", "mes", "valor"]] for k, g in chuva_df.groupby("posto")}
VAZIO = pd.DataFrame(columns=["ano", "mes", "valor"])


def serie_posto(codigo: str) -> pd.DataFrame:
    return CHUVA_POR_POSTO.get(codigo, VAZIO)


def ordenar_bacias(nomes):
    def up(b):
        m = re.search(r"UP\s*(\d+)", b)
        return (int(m.group(1)) if m else 999, b)
    return sorted(nomes, key=up)


def sem_up(nome: str) -> str:
    return re.sub(r"\s*\(UP\d+\)", "", nome)


def bacias_de(cidade: str) -> list[str]:
    k = chave_municipio(cidade)
    return ordenar_bacias(bacias_df[bacias_df["chave"] == k]["bacia"].unique())


@st.cache_data(show_spinner=False, max_entries=600)
def tabela_cidade(cidade: str, codigos: tuple, zeros: bool, modo: str = "media", preench: str = "mes",
                  ajuste: bool = False) -> pd.DataFrame:
    return compor_serie({c: serie_posto(c) for c in codigos}, Composicao(modo, preench, ajuste), zeros)[0]


@st.cache_data(show_spinner=False, max_entries=300)
def analisar_cidade(cidade: str, codigos: tuple, a0: int, a1: int, meses_min: int, preencher: bool, zeros: bool,
                    modo: str = "media", preench: str = "mes", ajuste: bool = False):
    nomes = dict(zip(postos_df["codigo"], postos_df["nome"]))
    series = {f"{nomes.get(c, c)}": serie_posto(c) for c in codigos}
    return analisar(cidade, series, OpcoesSerie(a0, a1, meses_min, preencher, zeros), Composicao(modo, preench, ajuste))


@st.cache_data(show_spinner="Calculando o IAC de todos os municípios…")
def iac_de_todas(a0: int, a1: int, zeros: bool) -> pd.DataFrame:
    """Tabela cidade × ano com o IAC (só cidades com ≥ 20 anos completos no período)."""
    linhas = {}
    for cid, g in CIDADES.items():
        tab = tabela_cidade(cid, tuple(g["codigo"]), zeros)
        s = hm.iac_rapido(tab, a0, a1)
        if s is not None:
            linhas[cid] = s
    return pd.DataFrame(linhas).T.sort_index(axis=1)


@st.cache_data(ttl=86400, show_spinner=False)
def carregar_enso() -> pd.DataFrame:
    arq = DADOS / "enso.csv"
    if arq.exists():
        try:
            return pd.read_csv(arq)
        except Exception:
            pass
    return hm.baixar_enso()


def fmt(v, d=1):
    try:
        return f"{float(v):,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"


def plot(fig):
    st.plotly_chart(fig, config=vz.CONFIG, width="stretch")


# =====================================================================================================
# barra lateral — seleção compartilhada por todas as páginas
# =====================================================================================================
with st.sidebar:
    st.markdown("### Onde e quando")
    if com_dado.empty:
        st.warning("A base ainda está vazia. Rode o ATUALIZAR_DADOS_WINDOWS.bat e envie os arquivos da pasta "
                   "dados para o GitHub (veja o LEIA-ME).")
    vertentes = sorted(v for v in bacias_df["vertente"].unique() if v)
    opcoes_bacia = ["Todo o estado"] + [f"▸ {v}" for v in vertentes] + ordenar_bacias(bacias_df["bacia"].unique())
    bacia_esc = st.selectbox("Bacia hidrográfica", opcoes_bacia, key="bacia")
    so_sede = st.toggle("Só municípios com sede na bacia", True, key="so_sede",
                        disabled=bacia_esc == "Todo o estado",
                        help="Os postos da APAC costumam ficar na sede. Município só parcialmente inserido tem a "
                             "sede (e o posto) fora da bacia.")
    if bacia_esc == "Todo o estado":
        filtro = None
    else:
        b = bacias_df[bacias_df["vertente"] == bacia_esc[2:]] if bacia_esc.startswith("▸ ") \
            else bacias_df[bacias_df["bacia"] == bacia_esc]
        if so_sede:
            b = b[~b["insercao"].str.lower().str.startswith("parcial")]
        filtro = set(b["chave"])
    cidades_lista = sorted([c for c in CIDADES if filtro is None or chave_municipio(c) in filtro], key=normalizar)
    anterior = st.session_state.get("cidade")
    cidade = st.selectbox(f"Município ({len(cidades_lista)})", cidades_lista,
                          index=cidades_lista.index(anterior) if anterior in cidades_lista else (0 if cidades_lista else None),
                          placeholder="Escolha um município")
    st.session_state["cidade"] = cidade
    codigos: tuple = ()
    comp_modo, comp_preench, comp_ajuste = "media", "mes", False
    if cidade:
        g = CIDADES[cidade].sort_values("meses_com_dado", ascending=False)
        rot = {r.codigo: f"{r.nome} · {r.primeiro_ano}–{r.ultimo_ano}" for r in g.itertuples()}
        with st.expander(f"Postos usados ({len(rot)})", expanded=False):
            juntar = st.radio("Como juntar os postos", ["Média dos postos", "Posto principal + complementares"],
                              key=f"juntar_{cidade}", disabled=len(rot) < 2,
                              help="Média: média mês a mês dos postos marcados. Principal + complementares: usa "
                                   "a série de um posto e completa só as falhas dele com os outros postos.")
            if juntar == "Média dos postos" or len(rot) < 2:
                sel = st.multiselect("Postos", list(rot), default=list(rot), format_func=rot.get,
                                     key=f"postos_{cidade}", label_visibility="collapsed")
                codigos = tuple(sel) or tuple(rot)
            else:
                comp_modo = "principal"
                princ = st.selectbox("Posto principal", list(rot), format_func=rot.get, key=f"princ_{cidade}")
                outros = [k for k in rot if k != princ]
                comp_sel = st.multiselect("Completar as falhas com (na ordem de prioridade)", outros,
                                          default=outros[:1], format_func=rot.get, key=f"compl_{cidade}_{princ}",
                                          help="O 1º posto da lista tem prioridade; o que ele não tiver vem do 2º, "
                                               "e assim por diante.")
                preench = st.radio("O que completar", ["Mês a mês", "Ano inteiro"], horizontal=True,
                                   key=f"preench_{cidade}",
                                   help="Mês a mês: só os meses em falha do posto principal. Ano inteiro: troca o "
                                        "ano todo quando o principal não o tem completo.")
                comp_preench = "ano" if preench == "Ano inteiro" else "mes"
                comp_ajuste = st.toggle("Ajustar pela razão das médias", False, key=f"ajuste_{cidade}",
                                        help="Multiplica o valor emprestado pela razão entre as médias anuais "
                                             "dos dois postos nos anos em que ambos estão completos (método da "
                                             "razão normal). Precisa de pelo menos 5 anos em comum.")
                codigos = (princ, *comp_sel)
    ano_max = int(chuva_df["ano"].max()) if not chuva_df.empty else date.today().year - 1
    ano_min = int(chuva_df["ano"].min()) if not chuva_df.empty else 1960
    ultimo = min(ano_max, date.today().year - 1)
    periodo = st.slider("Período", ano_min, max(ano_max, ano_min + 1), (max(ano_min, ultimo - 34), ultimo), key="periodo")
    with st.expander("Opções de cálculo"):
        meses_min = st.number_input("Meses mínimos para o ano entrar no IAC", 1, 12, 12, key="meses_min")
        preencher = st.toggle("Preencher falhas com a média do mês", False, key="preencher")
        zeros = st.toggle("“-” em mês chuvoso = falha de medição", True, key="zeros",
                          help="Na APAC, “-” = nenhum dia com chuva registrada. Nos meses em que o posto costuma "
                               "chover e o “-” é raro, ele é tratado como falha; nos meses secos, como 0 mm.")
    st.caption(f"Base da APAC atualizada em {atualizado_em}")


def resultado_atual() -> ResultadoAnalise | None:
    if not cidade or not codigos:
        return None
    try:
        return analisar_cidade(cidade, codigos, periodo[0], periodo[1], int(meses_min), preencher, zeros,
                               comp_modo, comp_preench, comp_ajuste)
    except Exception as e:
        st.warning(f"{cidade}: {e}")
        return None


def sem_cidade():
    st.info("Escolha um município na barra lateral.")


def _cor_div(x: float) -> str:
    """x em [-1, 1] -> cor da escala seco/úmido."""
    paradas = [(-1, (0x7A, 0x3E, 0x12)), (-0.6, (0xB8, 0x69, 0x2B)), (-0.2, (0xE8, 0xCD, 0xA8)), (0, (0xEE, 0xF0, 0xEE)),
               (0.2, (0xBF, 0xDD, 0xE1)), (0.6, (0x3A, 0x8F, 0xA0)), (1, (0x12, 0x56, 0x6A))]
    for (a, ca), (b_, cb) in zip(paradas, paradas[1:]):
        if a <= x <= b_:
            t = (x - a) / (b_ - a)
            return "#%02X%02X%02X" % tuple(int(ca[i] + (cb[i] - ca[i]) * t) for i in range(3))
    return "#EEF0EE"


# =====================================================================================================
# páginas
# =====================================================================================================
def pagina_inicio():
    tab_estado = iac_de_todas(periodo[0], periodo[1], zeros)
    estado = tab_estado.mean().where(tab_estado.notna().sum() >= 10) if len(tab_estado) else pd.Series(dtype=float)
    if estado.notna().sum():
        listras = []
        for i, (ano, v) in enumerate(estado.items()):
            if pd.isna(v):
                cor, dica = "#22394A", f"{ano}: poucos municípios com dado"
            else:
                cor = _cor_div(max(-1.0, min(1.0, v / 3.5)))
                dica = f"{ano}: IAC médio {v:+.2f} ({int(tab_estado[ano].notna().sum())} municípios)".replace(".", ",")
            listras.append(f'<div style="background:{cor};animation-delay:{i * 12}ms" title="{dica}"></div>')
        anos = list(estado.index)
        st.markdown(f"""
<div class="hero">
  <h1>Chuva em Pernambuco, ano a ano</h1>
  <p>Cada faixa é um ano. A cor mostra se choveu abaixo ou acima do normal na média dos municípios,
  pelo Índice de Anomalia de Chuva. O ano mais seco do período foi {estado.idxmin()} e o mais úmido, {estado.idxmax()}.
  Passe o mouse sobre uma faixa para ver o valor.</p>
  <div class="listras" role="img" aria-label="Anomalia de chuva de {anos[0]} a {anos[-1]}">{''.join(listras)}</div>
  <div class="eixo"><span>{anos[0]}</span><span>{anos[len(anos) // 2]}</span><span>{anos[-1]}</span></div>
  <div class="escala"><span>mais seco</span><span class="barra"></span><span>mais úmido</span></div>
</div>""", unsafe_allow_html=True)
    else:
        st.markdown("## Chuva em Pernambuco, ano a ano")

    n_30 = int((com_dado["anos_completos"] >= 30).sum())
    st.markdown(f"""<div class="numeros">
<div><b>{len(com_dado)}</b><span>postos da APAC com dados</span></div>
<div><b>{n_30}</b><span>postos com 30 anos ou mais</span></div>
<div><b>{len(CIDADES)}</b><span>municípios com posto</span></div>
<div><b>{bacias_df['bacia'].nunique()}</b><span>bacias hidrográficas</span></div>
</div>""", unsafe_allow_html=True)

    st.markdown("## Anomalia de chuva por bacia")
    st.markdown("<p class='lede'>Média do IAC dos municípios com sede em cada bacia. Faixas marrons em todas as "
                "linhas ao mesmo tempo indicam secas que atingiram o estado inteiro; cinza indica ano sem dado "
                "suficiente.</p>", unsafe_allow_html=True)
    linhas = {}
    for bac in ordenar_bacias(bacias_df["bacia"].unique()):
        ks = set(bacias_df[(bacias_df["bacia"] == bac) & ~bacias_df["insercao"].str.lower().str.startswith("parcial")]["chave"])
        sub = tab_estado[[chave_municipio(c) in ks for c in tab_estado.index]] if len(tab_estado) else tab_estado
        if len(sub):
            linhas[sem_up(bac)] = sub.mean().where(sub.notna().sum() >= 2)
    if linhas:
        plot(vz.calor_iac(pd.DataFrame(linhas).T))

    if estado.notna().sum():
        st.markdown("## Os extremos do período")
        enso = carregar_enso()
        e_ano = hm.enso_por_ano(enso, [2, 3, 4, 5]) if not enso.empty else pd.DataFrame(columns=["Ano", "Fase"])
        fases = dict(zip(e_ano["Ano"], e_ano["Fase"]))
        ext = pd.DataFrame({"Ano": estado.index, "IAC médio": estado.values}).dropna()
        ext["Municípios com dado"] = [int(tab_estado[a].notna().sum()) for a in ext["Ano"]]
        ext["ENSO em fev–mai"] = ext["Ano"].map(fases).fillna("—")
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("### Anos mais secos")
            st.dataframe(ext.nsmallest(6, "IAC médio").style.format({"IAC médio": "{:+.2f}"}, decimal=","),
                         hide_index=True, width="stretch")
        with c2:
            st.markdown("### Anos mais úmidos")
            st.dataframe(ext.nlargest(6, "IAC médio").style.format({"IAC médio": "{:+.2f}"}, decimal=","),
                         hide_index=True, width="stretch")
        if not enso.empty:
            st.markdown(f"<p class='nota'>ENSO em fev–mai: fase do Pacífico na principal época de chuva do Sertão "
                        f"(índice {enso['indice'].iloc[0]} da NOAA). A relação município a município está na página "
                        f"Clima e hidrologia.</p>", unsafe_allow_html=True)


def pagina_municipio():
    r = resultado_atual()
    if r is None:
        return sem_cidade()
    p = r.params
    v = r.iac.dropna(subset=["IAC"])
    bacs = [sem_up(b) for b in bacias_de(r.nome)]
    texto_bacia = ("Bacia " + " e ".join(bacs) + ". ") if bacs else ""
    st.markdown(f"## {r.nome}")
    st.markdown(f"<p class='lede'>{texto_bacia}{p['n_anos']} anos completos entre {p['ano_ini']} e {p['ano_fim']}, "
                f"{len(r.postos)} posto{'s' if len(r.postos) > 1 else ''} da APAC.</p>", unsafe_allow_html=True)
    seco, umido = v.loc[v.IAC.idxmin()], v.loc[v.IAC.idxmax()]
    sen = r.testes[(r.testes.Teste == "Sen") & r.testes["Parâmetro"].str.startswith("Declividade")]
    mk = r.testes[(r.testes.Teste == "Mann-Kendall") & (r.testes["Parâmetro"] == "Resultado")]
    qd = hm.quadra_chuvosa(r.tabela)
    m = st.columns(5)
    m[0].metric("Chuva média anual", f"{fmt(p['media'], 0)} mm")
    m[1].metric("Ano mais seco", f"{int(seco.Ano)}", help=f"IAC {fmt(seco.IAC, 2)} · {fmt(seco.Total, 0)} mm")
    m[2].metric("Ano mais úmido", f"{int(umido.Ano)}", help=f"IAC {fmt(umido.IAC, 2)} · {fmt(umido.Total, 0)} mm")
    m[3].metric("Quadra chuvosa", qd["rotulo"], help=f"{fmt(100 * qd['fracao'], 0)}% da chuva do ano")
    m[4].metric("Tendência", f"{fmt(sen.Valor.iloc[0], 1)} mm/ano" if not sen.empty else "—",
                help=("Mann-Kendall: " + mk.Valor.iloc[0]) if not mk.empty else None)
    if p["n_anos"] < 30:
        st.warning(f"A série tem {p['n_anos']} anos completos, menos que os 30 recomendados para o IAC.")

    st.markdown("### Índice de Anomalia de Chuva")
    plot(vz.iac_barras(r.iac))
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("### Chuva anual e tendência")
        plot(vz.chuva_anual(r.iac))
    with c2:
        st.markdown("### Chuva de cada mês")
        plot(vz.climatologia(r.tabela, qd["meses"]))
        st.markdown(f"<p class='nota'>Barras escuras: quadra chuvosa ({qd['rotulo']}), que concentra "
                    f"{fmt(100 * qd['fracao'], 0)}% da chuva anual.</p>", unsafe_allow_html=True)
    st.markdown("### Mês a mês, ano a ano")
    plot(vz.calor_mensal(r.tabela))
    with st.expander("Resumo em texto (para copiar)"):
        st.markdown("\n".join(f"- {linha}" for linha in r.resumo.splitlines()))


def pagina_bacia():
    if bacia_esc == "Todo o estado":
        st.markdown("## Bacia hidrográfica")
        st.info("Escolha uma bacia (ou uma vertente) na barra lateral para ver todos os municípios dela juntos.")
        return
    nome_b = sem_up(bacia_esc).replace("▸ ", "")
    st.markdown(f"## {nome_b}")
    tabs, res = {}, {}
    for c in cidades_lista:
        cods = tuple(CIDADES[c]["codigo"])
        tabs[c] = tabela_cidade(c, cods, zeros)
        try:
            res[c] = analisar_cidade(c, cods, periodo[0], periodo[1], int(meses_min), preencher, zeros)
        except Exception:
            pass
    if not res:
        st.info("Nenhum município desta seleção tem série suficiente no período.")
        return
    serie_b = {c: hm.tabela_para_longo(t) for c, t in tabs.items() if not t.empty}
    try:
        rb = analisar(nome_b, serie_b, OpcoesSerie(periodo[0], periodo[1], int(meses_min), preencher, False))
    except Exception as e:
        rb = None
        st.warning(str(e))
    st.markdown(f"<p class='lede'>{len(res)} municípios com série no período {periodo[0]}–{periodo[1]}. "
                f"A série da bacia é a média mês a mês dos municípios.</p>", unsafe_allow_html=True)
    if rb is not None:
        vb = rb.iac.dropna(subset=["IAC"])
        m = st.columns(4)
        m[0].metric("Chuva média da bacia", f"{fmt(rb.params['media'], 0)} mm")
        m[1].metric("Ano mais seco", int(vb.loc[vb.IAC.idxmin(), "Ano"]))
        m[2].metric("Ano mais úmido", int(vb.loc[vb.IAC.idxmax(), "Ano"]))
        m[3].metric("Anos secos", f"{int((vb.IAC < 0).sum())} de {len(vb)}")
        st.markdown("### IAC da bacia")
        plot(vz.iac_barras(rb.iac, altura=380))
    st.markdown("### Cada município, ano a ano")
    tab_iac = pd.DataFrame({c: rr.iac.set_index("Ano")["IAC"] for c, rr in res.items()}).T
    plot(vz.calor_iac(tab_iac))

    resumo = []
    for c, rr in res.items():
        vv = rr.iac.dropna(subset=["IAC"])
        t_ = rr.testes.set_index(["Teste", "Parâmetro"])["Valor"]
        resumo.append({"Município": c, "Anos": rr.params["n_anos"], "Chuva média (mm)": rr.params["media"],
                       "% anos secos": 100 * (vv.IAC < 0).mean(), "Anos muito ou extremamente secos": int((vv.IAC <= -2).sum()),
                       "Sen (mm/ano)": t_.get(("Sen", "Declividade de Sen (mm/ano)")),
                       "Tendência (Mann-Kendall)": str(t_.get(("Mann-Kendall", "Resultado"), "—")).split(" (")[0]})
    df = pd.DataFrame(resumo).set_index("Município")
    c1, c2 = st.columns(2)
    with c1:
        plot(vz.ranking_barras(df, "Chuva média (mm)", "Chuva média anual", " mm"))
    with c2:
        plot(vz.ranking_barras(df, "Anos muito ou extremamente secos", "Anos muito ou extremamente secos", " anos",
                               cor=vz.SECO_2))
    st.dataframe(df.style.format({"Chuva média (mm)": "{:.0f}", "% anos secos": "{:.0f}%", "Sen (mm/ano)": "{:+.2f}"},
                                 decimal=","), width="stretch")
    st.download_button("Baixar a tabela da bacia (CSV)", df.to_csv(sep=";", decimal=",").encode("utf-8-sig"),
                       file_name=f"bacia_{normalizar(nome_b).replace(' ', '_')}.csv", mime="text/csv")


def pagina_clima():
    r = resultado_atual()
    if r is None:
        return sem_cidade()
    st.markdown(f"## Clima e hidrologia em {r.nome}")
    st.markdown("<p class='lede'>A chuva do município vista como seca agrícola e hidrológica, como ela se concentra "
                "no ano e como responde ao El Niño e à La Niña.</p>", unsafe_allow_html=True)
    tab_toda = tabela_cidade(r.nome, codigos, zeros, comp_modo, comp_preench, comp_ajuste)
    mensal = hm.serie_continua(tab_toda)

    st.markdown("### Índice de Precipitação Padronizada (SPI)")
    escala = st.segmented_control("Escala do SPI", [1, 3, 6, 12], default=12, format_func=lambda e: "1 mês" if e == 1 else f"{e} meses",
                                  key="spi_escala", help="1 a 3 meses: seca meteorológica e agrícola. 6 a 12 meses: "
                                  "seca hidrológica (rios, açudes, recarga).") or 12
    s = hm.spi(mensal, int(escala))
    s = s[(s.index.year >= periodo[0]) & (s.index.year <= periodo[1])]
    if s.dropna().empty:
        st.info("A série é curta demais para o SPI nesta escala.")
    else:
        plot(vz.spi_area(s, int(escala)))
        ev = hm.eventos_seca(s)
        c1, c2 = st.columns([1, 2])
        with c1:
            ultimo_v = s.dropna()
            st.metric(f"SPI-{escala} mais recente", f"{ultimo_v.iloc[-1]:+.2f}".replace(".", ","),
                      help=f"{ultimo_v.index[-1]:%m/%Y} · {hm.classe_spi(ultimo_v.iloc[-1])}")
            st.metric("Eventos de seca (SPI < −1)", len(ev))
            if len(ev):
                st.metric("Seca mais longa", f"{int(ev['Duração (meses)'].max())} meses")
        with c2:
            if len(ev):
                st.markdown("Eventos de seca mais severos")
                st.dataframe(ev.nlargest(8, "Severidade").style.format(
                    {"Severidade": "{:.1f}", "Pico do SPI": "{:+.2f}", "Intensidade média": "{:.2f}"}, decimal=","),
                    hide_index=True, width="stretch")

    st.markdown("### El Niño, La Niña e a chuva")
    enso = carregar_enso()
    qd = hm.quadra_chuvosa(r.tabela)
    if enso.empty:
        st.info("O índice ENSO da NOAA não está disponível agora. Rode o coletor para guardar uma cópia em "
                "dados/enso.csv.")
    else:
        nome_ind = enso["indice"].iloc[0]
        d, rel = hm.relacao_enso(r.iac, hm.enso_por_ano(enso, qd["numeros"]))
        if rel:
            c1, c2 = st.columns([3, 2])
            with c1:
                plot(vz.enso_dispersao(d, nome_ind))
            with c2:
                plot(vz.enso_composicao(rel["composicao"]))
                forca = "forte" if abs(rel["rho"]) >= 0.5 else "moderada" if abs(rel["rho"]) >= 0.3 else "fraca"
                sentido = "menos chuva com El Niño" if rel["rho"] < 0 else "mais chuva com El Niño"
                signif = "significativa" if rel["p"] < 0.05 else "não significativa"
                st.markdown(f"Correlação de Spearman **{fmt(rel['rho'], 2)}**: {forca}, {sentido}, {signif} a 5% "
                            f"(p = {fmt(rel['p'], 3)}; {rel['n']} anos). {rel['secos_em_el_nino']} dos "
                            f"{rel['secos']} anos muito ou extremamente secos tiveram El Niño na quadra chuvosa.")
            st.markdown(f"<p class='nota'>Índice {nome_ind} da NOAA/CPC, médio na quadra chuvosa do município "
                        f"({qd['rotulo']}). El Niño a partir de +0,5 °C; La Niña a partir de −0,5 °C. A faixa cinza "
                        f"marca a fase neutra.</p>", unsafe_allow_html=True)
        else:
            st.info("Há poucos anos em comum entre o IAC e o índice ENSO.")

    st.markdown("### Concentração da chuva no ano")
    pci = hm.pci_anual(r.tabela)
    if len(pci):
        c1, c2 = st.columns([2, 1])
        with c1:
            plot(vz.pci_linha(pci))
        with c2:
            st.metric("PCI médio", fmt(pci["PCI"].mean(), 1), help=pci["Classe"].mode().iloc[0])
            st.markdown("<p class='nota'>Índice de Concentração da Precipitação (Oliver, 1980): até 10, chuva "
                        "uniforme; 11 a 15, moderadamente sazonal; 16 a 20, sazonal; acima de 20, fortemente "
                        "sazonal. Chuva concentrada em poucos meses aumenta o escoamento e a erosão e reduz a "
                        "recarga.</p>", unsafe_allow_html=True)


def pagina_dados():
    r = resultado_atual()
    if r is None:
        return sem_cidade()
    st.markdown(f"## Dados e planilha de {r.nome}")
    t = r.tabela.copy()
    an = r.anual.set_index("Ano")
    t["Total"] = an["Total"].where(an["Valido"])
    t["Meses"] = an["Meses_validos"]
    orig = r.tabela_original
    origem = r.origem if r.origem is not None else pd.DataFrame("", index=t.index, columns=MESES)
    info = r.info_composicao or {}
    compl = [k for k in info.get("preenchidos", {})]
    cores_compl = dict(zip(compl, ["#D6ECEF", "#E6E0F3", "#F3EBC8", "#DCEBD9", "#F2DDE6"]))

    def cores(df):
        out = pd.DataFrame("", index=df.index, columns=df.columns)
        for ano in df.index:
            if pd.isna(df.loc[ano, "Total"]):
                out.loc[ano, :] = "background-color:#EEF1F0;color:#7B8794"
            for m_ in MESES:
                o = origem.loc[ano, m_] if ano in origem.index else ""
                if isinstance(o, str) and o in cores_compl:
                    out.loc[ano, m_] = f"background-color:{cores_compl[o]};font-style:italic"
                elif ano in orig.index and pd.isna(orig.loc[ano, m_]):
                    out.loc[ano, m_] = "background-color:#FDE7D3" if pd.notna(df.loc[ano, m_]) else "background-color:#F6D5D5"
        return out

    chave_xlsx = f"xlsx_{r.nome}_{codigos}_{comp_modo}{comp_preench}{comp_ajuste}_{periodo}_{meses_min}{preencher}{zeros}"
    c1, c2, _ = st.columns([1.2, 1, 2])
    with c1:
        if st.button("Gerar planilha Excel", type="primary"):
            with st.spinner("Montando a planilha…"):
                with tempfile.TemporaryDirectory() as tmp:
                    arq = Path(tmp) / "iac.xlsx"
                    gerar_planilha(r, arq)
                    st.session_state[chave_xlsx] = arq.read_bytes()
        if chave_xlsx in st.session_state:
            st.download_button("Baixar planilha", st.session_state[chave_xlsx],
                               file_name=f"IAC_{normalizar(r.nome).replace(' ', '_')}_{r.params['ano_ini']}-{r.params['ano_fim']}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    with c2:
        st.download_button("Baixar dados mensais (CSV)", r.tabela.to_csv(sep=";", decimal=",").encode("utf-8-sig"),
                           file_name=f"{normalizar(r.nome).replace(' ', '_')}_mensal.csv", mime="text/csv")
    if info.get("modo") == "principal" and compl:
        partes = []
        for k in compl:
            f, n = info["fatores"].get(k, (1.0, 0))
            aj = f" × {fmt(f, 3)} (razão das médias, {n} anos em comum)" if r.composicao.ajuste_razao and n >= 5 else ""
            partes.append(f"<span style='background:{cores_compl[k]};padding:1px 6px;border-radius:3px'>{k}</span> "
                          f"{info['preenchidos'][k]} meses{aj}")
        st.markdown(f"<p class='nota'>Série do posto principal <b>{info.get('principal')}</b>, completada por: "
                    + "; ".join(partes) + ". Os valores emprestados aparecem em itálico e na cor do posto.</p>",
                    unsafe_allow_html=True)
    st.markdown("<p class='nota'>Vermelho: mês sem dado. Laranja: falha preenchida com a média do mês. Linha cinza: "
                "ano sem meses suficientes, fora do IAC. A planilha Excel traz as fórmulas, os resultados e os "
                "gráficos.</p>", unsafe_allow_html=True)
    estilos = cores(t)
    t_txt = t.astype(float).map(lambda v: "—" if pd.isna(v) else fmt(v, 1))
    t_txt["Meses"] = t["Meses"].map(lambda v: "—" if pd.isna(v) else str(int(v)))
    st.dataframe(t_txt.style.apply(lambda _: estilos, axis=None), width="stretch", height=520)

    st.markdown("### IAC por ano")
    ti = r.iac[["Ano", "Total", "Anomalia_mm", "IAC", "Classe"]].copy()
    ti["Ano"] = ti["Ano"].astype(int).astype(str)
    ti["Total"] = ti["Total"].where(r.iac["Valido"]).map(lambda v: "—" if pd.isna(v) else fmt(v, 1))
    ti["Anomalia_mm"] = ti["Anomalia_mm"].map(lambda v: "—" if pd.isna(v) else ("+" if v >= 0 else "") + fmt(v, 1))
    ti["IAC"] = ti["IAC"].map(lambda v: "—" if pd.isna(v) else ("+" if v >= 0 else "") + fmt(v, 2))
    st.dataframe(ti.rename(columns={"Total": "Chuva (mm)", "Anomalia_mm": "Anomalia (mm)"}),
                 hide_index=True, width="stretch", height=360)
    c1, c2 = st.columns([1, 2])
    with c1:
        st.markdown("### Estatística da chuva anual")
        st.dataframe(r.estat.assign(Valor=r.estat["Valor"].map(lambda x: fmt(x, 0 if float(x).is_integer() else 2))),
                     hide_index=True, width="stretch")
    with c2:
        st.markdown("### Testes de tendência e de mudança (5%)")

        def fv(x):
            if isinstance(x, str):
                return x
            x = float(x)
            return fmt(x, 0) if x.is_integer() else fmt(x, 4 if abs(x) < 1 else 2)
        st.dataframe(r.testes.assign(Valor=r.testes["Valor"].map(fv)), hide_index=True, width="stretch")


def pagina_postos():
    st.markdown("## Postos pluviométricos da APAC")
    st.markdown("<p class='lede'>Todos os postos da base, com o período coberto. Escolha um para ver a série "
                "completa e baixar os dados brutos.</p>", unsafe_allow_html=True)
    busca = st.text_input("Buscar posto ou município", placeholder="Ex.: Serra Talhada")
    cat = postos_df.copy()
    cat["Bacia(s)"] = cat["chave"].map(lambda k: "; ".join(sem_up(b) for b in
                                                           ordenar_bacias(bacias_df[bacias_df["chave"] == k]["bacia"].unique())))
    if busca:
        n = normalizar(busca)
        cat = cat[cat["nome"].map(normalizar).str.contains(n, regex=False) | cat["cidade"].map(normalizar).str.contains(n, regex=False)]
    st.dataframe(cat[["codigo", "nome", "cidade", "Bacia(s)", "primeiro_ano", "ultimo_ano", "anos_completos"]].rename(
        columns={"codigo": "Código", "nome": "Posto", "cidade": "Município", "primeiro_ano": "Primeiro ano",
                 "ultimo_ano": "Último ano", "anos_completos": "Anos completos"}),
        hide_index=True, width="stretch", height=340,
        column_config={"Anos completos": st.column_config.ProgressColumn("Anos completos", min_value=0, max_value=67,
                                                                         format="%d")})
    rot = {r_.codigo: f"{r_.nome} — {r_.cidade}" for r_ in cat.itertuples() if r_.meses_com_dado > 0}
    if rot:
        cod = st.selectbox("Ver a série de um posto", list(rot), format_func=rot.get)
        s = serie_posto(cod)
        tabp = s.pivot_table(index="ano", columns="mes", values="valor").reindex(columns=range(1, 13))
        tabp.columns = MESES
        tabp.index.name = "Ano"
        plot(vz.calor_mensal(tabp, rot[cod]))
        st.download_button("Baixar dados deste posto (CSV)", tabp.to_csv(sep=";", decimal=",").encode("utf-8-sig"),
                           file_name=f"posto_{cod}.csv", mime="text/csv")
    st.download_button("Baixar a base completa (CSV)", chuva_df.to_csv(sep=";", decimal=",", index=False).encode("utf-8-sig"),
                       file_name="apac_chuva_mensal_todos_postos.csv", mime="text/csv")


def pagina_metodo():
    st.markdown("## Método e fontes")
    st.markdown(f"""
**Dados de chuva.** Histórico pluviométrico dos postos da APAC (Agência Pernambucana de Águas e Clima),
visualização mensal, desde 1960. Base atualizada em {atualizado_em}. Na APAC, “-” num mês significa nenhum dia com
chuva registrada: pode ser seca real ou falta de medição. Por padrão, nos meses em que o posto costuma chover
(mediana ≥ 30 mm) e o “-” é raro (< 25% dos anos), ele é tratado como falha; nos meses secos, como 0 mm.
Anos com os 12 meses em “-” ficam sem dado. Município com mais de um posto: média mês a mês dos postos marcados.

**Índice de Anomalia de Chuva (IAC).** Rooy (1965), adaptado por Freitas (2005): anomalia positiva
IAC = 3·(N − N̄)/(M̄ − N̄); negativa IAC = −3·(N − N̄)/(X̄ − N̄). Como na planilha do projeto, N é a média dos meses
com dado no ano (num ano completo, equivale ao total anual), N̄ a média total e M̄, X̄ as médias dos 10 maiores e dos
10 menores. Classes (Araújo et al., 2009): > 4 extremamente úmido; 2 a 4 muito úmido; 0 a 2 úmido; 0 a −2 seco;
−2 a −4 muito seco; < −4 extremamente seco. Só entram anos com o mínimo de meses escolhido.

**SPI.** Índice de Precipitação Padronizada (McKee et al., 1993): a chuva acumulada em 1, 3, 6 ou 12 meses é ajustada
a uma distribuição gama (com probabilidade de zero) para cada mês do ano e convertida em desvios padronizados.
Eventos de seca: meses seguidos com SPI < −1 (teoria das corridas); severidade = soma de |SPI| no evento.

**ENSO.** Índice Relativo do Niño Oceânico (RONI) da NOAA/CPC, padrão oficial desde fevereiro de 2026, ou, na
falta dele, o ONI. Usa-se a média do índice na quadra chuvosa de cada município; El Niño a partir de +0,5 °C,
La Niña a partir de −0,5 °C. Correlação de Spearman entre o índice e o IAC.

**Sazonalidade.** Quadra chuvosa: os quatro meses consecutivos mais chuvosos na média. PCI: Índice de Concentração da
Precipitação (Oliver, 1980), 100·Σp²/(Σp)².

**Tendência.** Mann-Kendall, declividade de Sen e teste de Pettitt, a 5%, sobre a chuva anual.

**Bacias.** 13 bacias principais (UP1 a UP13) com os municípios listados pela APAC, separados em totalmente
inseridos, com sede na bacia e parcialmente inseridos. A série de uma bacia é a média mês a mês dos seus municípios.

**Como citar.** Dados: APAC (Agência Pernambucana de Águas e Clima) e NOAA/CPC (índice ENSO). Processamento:
IAC Pernambuco (acesso em {date.today():%d/%m/%Y}).
""")


paginas = [
    st.Page(pagina_inicio, title="Visão geral", icon=":material/water_drop:", url_path="inicio", default=True),
    st.Page(pagina_municipio, title="Município", icon=":material/location_city:", url_path="municipio"),
    st.Page(pagina_bacia, title="Bacia", icon=":material/waves:", url_path="bacia"),
    st.Page(pagina_clima, title="Clima e hidrologia", icon=":material/thunderstorm:", url_path="clima"),
    st.Page(pagina_dados, title="Dados e planilha", icon=":material/table_chart:", url_path="dados"),
    st.Page(pagina_postos, title="Postos", icon=":material/sensors:", url_path="postos"),
    st.Page(pagina_metodo, title="Método", icon=":material/menu_book:", url_path="metodo"),
]
st.navigation(paginas, position="top").run()
