"""
Site IAC — Índice de Anomalia de Chuva dos municípios de Pernambuco (dados da APAC).
Rodar localmente:  streamlit run streamlit_app.py
"""
from __future__ import annotations

import io
import re
import tempfile
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from app import graficos
from app.analise import ResultadoAnalise, analisar
from app.apac import chave_municipio, normalizar
from app.calculos import CLASSES_IAC, MESES, OpcoesSerie, cor_classe
from app.planilha import gerar_planilha

RAIZ = Path(__file__).resolve().parent
DADOS = RAIZ / "dados"

st.set_page_config(page_title="IAC Pernambuco · dados APAC", page_icon="🌧️", layout="wide",
                   initial_sidebar_state="expanded")

st.markdown("""
<style>
  .block-container {padding-top: 1.6rem; padding-bottom: 2rem;}
  [data-testid="stMetricValue"] {font-size: 1.55rem; color: #1e3a8a;}
  [data-testid="stMetricLabel"] {color: #52606d;}
  div[data-testid="stMetric"] {background: #fff; border: 1px solid #e1e5ec; border-radius: 10px; padding: 10px 14px;}
  .subtitulo {color:#52606d; margin-top:-0.6rem; margin-bottom:0.8rem;}
  .legenda {display:inline-block; padding:2px 8px; border-radius:6px; margin:2px 4px 2px 0; font-size:0.82rem;}
</style>
""", unsafe_allow_html=True)


# ======================================================================================
# dados
# ======================================================================================
@st.cache_data(show_spinner="Carregando a base de dados da APAC…")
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
    return postos, chuva, bacias, atualizado


postos_df, chuva_df, bacias_df, atualizado_em = carregar_base()
postos_com_dado = postos_df[postos_df["meses_com_dado"] > 0].copy()
postos_com_dado["chave"] = postos_com_dado["municipio"].map(chave_municipio)


def serie_posto(codigo: str) -> pd.DataFrame:
    return chuva_df[chuva_df["posto"] == codigo][["ano", "mes", "valor"]]


@st.cache_data(show_spinner=False, max_entries=300)
def analisar_cidade(nome: str, codigos: tuple, ano_ini: int, ano_fim: int, meses_min: int, preencher: bool):
    nomes = dict(zip(postos_df["codigo"], postos_df["nome"]))
    series = {f"{nomes.get(c, c)} [{c}]": serie_posto(c) for c in codigos}
    return analisar(nome, series, OpcoesSerie(ano_ini, ano_fim, meses_min, preencher))


def fmt(v, d=1):
    try:
        return f"{float(v):,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"


def fig_png(fig, dpi=180) -> bytes:
    b = io.BytesIO()
    fig.savefig(b, format="png", dpi=dpi)
    return b.getvalue()


def ordenar_bacias(nomes):
    def up(b):
        m = re.search(r"UP\s*(\d+)", b)
        return (int(m.group(1)) if m else 999, b)
    return sorted(nomes, key=up)


# ======================================================================================
# barra lateral — seleção
# ======================================================================================
with st.sidebar:
    st.markdown("## 🌧️ IAC Pernambuco")
    st.caption(f"Índice de Anomalia de Chuva · dados da APAC  \nBase atualizada em **{atualizado_em}**")

    if postos_com_dado.empty:
        st.warning("A base de dados ainda está vazia. Rode o coletor (ATUALIZAR_DADOS_WINDOWS.bat) "
                   "e envie os arquivos da pasta dados para o GitHub — veja o LEIA-ME.")

    st.markdown("**1. Localidade**")
    vertentes = sorted(v for v in bacias_df["vertente"].unique() if v)
    opcoes_bacia = ["Todas as cidades"] + [f"▸ {v}" for v in vertentes] + ordenar_bacias(bacias_df["bacia"].unique())
    bacia_esc = st.selectbox("Bacia hidrográfica", opcoes_bacia, help="Escolha uma bacia, uma vertente inteira ou todas.")
    so_sede = st.radio("Municípios da bacia", ["Com sede na bacia", "Todos (inclui parciais)"],
                       horizontal=True, disabled=bacia_esc == "Todas as cidades",
                       help="Os postos da APAC costumam ficar na sede do município; município só parcialmente "
                            "inserido tem a sede fora da bacia.") == "Com sede na bacia"

    if bacia_esc == "Todas as cidades":
        filtro = None
    else:
        b = bacias_df[bacias_df["vertente"] == bacia_esc[2:]] if bacia_esc.startswith("▸ ") \
            else bacias_df[bacias_df["bacia"] == bacia_esc]
        if so_sede:
            b = b[~b["insercao"].str.lower().str.startswith("parcial")]
        filtro = dict(zip(b["chave"], b["insercao"]))

    cidades_disp = {}
    for mun, g in postos_com_dado.groupby("municipio"):
        k = chave_municipio(mun)
        if filtro is None or k in filtro:
            cidades_disp[mun] = g
    nomes_cidades = sorted(cidades_disp, key=normalizar)
    sem_posto = []
    if filtro is not None:
        tem = {chave_municipio(c) for c in nomes_cidades}
        nomes_bacia = dict(zip(bacias_df["chave"], bacias_df["municipio"]))
        sem_posto = sorted(nomes_bacia[k] for k in filtro if k not in tem)

    todas = st.toggle("Selecionar todas as cidades da bacia") if filtro is not None else False
    cidades = st.multiselect(
        f"Cidades ({len(nomes_cidades)} com dados)", nomes_cidades,
        default=nomes_cidades if todas else None,
        format_func=lambda c: f"{c}  ({len(cidades_disp[c])} posto{'s' if len(cidades_disp[c]) > 1 else ''})",
        placeholder="Escolha uma ou mais cidades")
    if sem_posto:
        with st.expander(f"{len(sem_posto)} município(s) da seleção sem posto com dados"):
            st.write(", ".join(sem_posto))

    escolha_postos: dict[str, tuple] = {}
    if cidades:
        with st.expander("Postos usados em cada cidade (média mês a mês)"):
            for c in cidades:
                g = cidades_disp[c]
                rot = {r.codigo: f"{r.nome} [{r.codigo}] · {r.primeiro_ano}–{r.ultimo_ano}" for r in g.itertuples()}
                sel = st.multiselect(c, list(rot), default=list(rot), format_func=rot.get, key=f"p_{c}")
                escolha_postos[c] = tuple(sel)

    st.markdown("**2. Período e opções**")
    ano_max_dado = int(chuva_df["ano"].max()) if not chuva_df.empty else date.today().year - 1
    ano_min_dado = int(chuva_df["ano"].min()) if not chuva_df.empty else 1960
    ultimo_completo = min(ano_max_dado, date.today().year - 1)
    periodo = st.slider("Período", ano_min_dado, max(ano_max_dado, ano_min_dado + 1),
                        (max(ano_min_dado, ultimo_completo - 34), ultimo_completo))
    meses_min = st.number_input("Meses mínimos para o ano entrar no IAC", 1, 12, 12)
    preencher = st.checkbox("Preencher falhas com a média do mês", False)
    if periodo[1] - periodo[0] + 1 < 30:
        st.caption("⚠️ Período com menos de 30 anos.")


# ======================================================================================
# cálculos
# ======================================================================================
resultados: dict[str, ResultadoAnalise] = {}
erros: dict[str, str] = {}
for c in cidades:
    cods = escolha_postos.get(c) or tuple(cidades_disp[c]["codigo"])
    if not cods:
        continue
    try:
        resultados[c] = analisar_cidade(c, cods, periodo[0], periodo[1], int(meses_min), preencher)
    except Exception as e:
        erros[c] = str(e)

# ======================================================================================
# cabeçalho
# ======================================================================================
st.markdown("# Índice de Anomalia de Chuva — Pernambuco")
st.markdown("<div class='subtitulo'>Histórico pluviométrico dos postos da APAC · IAC (Rooy, 1965) · "
            "estatística e testes de tendência</div>", unsafe_allow_html=True)
for c, e in erros.items():
    st.warning(f"**{c}:** {e}")

atual: ResultadoAnalise | None = None
if resultados:
    if len(resultados) > 1:
        nome_atual = st.selectbox("Cidade exibida nas abas", list(resultados), key="cidade_exibida")
    else:
        nome_atual = next(iter(resultados))
    atual = resultados[nome_atual]

abas = st.tabs(["📋 Resumo", "🗂️ Planilha", "📊 IAC", "📈 Gráficos", "🧮 Estatísticas e testes",
                "🗺️ Comparar cidades", "📍 Postos da APAC", "ℹ️ Sobre o método"])


def sem_selecao(aba):
    with aba:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Postos com dados", len(postos_com_dado))
        c2.metric("Municípios com posto", postos_com_dado["municipio"].nunique())
        c3.metric("Bacias cadastradas", bacias_df["bacia"].nunique())
        c4.metric("Base atualizada em", atualizado_em)
        st.info("👈 Escolha a **bacia** e as **cidades** na barra lateral. O IAC, a planilha, os gráficos e os "
                "testes aparecem aqui automaticamente. Na aba **Postos da APAC** você consulta qualquer posto.")


# ---------------------------------------------------------------------------------- Resumo
if atual is None:
    for aba in abas[:5]:
        sem_selecao(aba)
else:
    r = atual
    p = r.params
    v = r.iac.dropna(subset=["IAC"])
    seco, umido = v.loc[v.IAC.idxmin()], v.loc[v.IAC.idxmax()]
    sen = r.testes[(r.testes.Teste == "Sen") & r.testes["Parâmetro"].str.startswith("Declividade")]
    mk = r.testes[(r.testes.Teste == "Mann-Kendall") & (r.testes["Parâmetro"] == "Resultado")]

    with abas[0]:
        st.subheader(f"{r.nome} · {p['ano_ini']}–{p['ano_fim']}")
        st.caption("Postos: " + "; ".join(r.postos))
        m = st.columns(5)
        m[0].metric("Chuva média anual", f"{fmt(p['media'], 0)} mm")
        m[1].metric("Anos completos", f"{p['n_anos']}" + ("" if p["n_anos"] >= 30 else " ⚠️"),
                    help=None if p["n_anos"] >= 30 else "Série com menos de 30 anos completos")
        m[2].metric("Ano mais seco", f"{int(seco.Ano)} · IAC {fmt(seco.IAC, 2)}")
        m[3].metric("Ano mais úmido", f"{int(umido.Ano)} · IAC {fmt(umido.IAC, 2)}")
        m[4].metric("Tendência (Sen)", f"{fmt(sen.Valor.iloc[0], 1)} mm/ano" if not sen.empty else "—",
                    help=("Mann-Kendall: " + mk.Valor.iloc[0]) if not mk.empty else None)
        if not mk.empty:
            st.caption(f"Teste de Mann-Kendall (5%): **{mk.Valor.iloc[0]}**")
        c1, c2 = st.columns([2, 3])
        with c1:
            st.markdown("#### Resumo")
            for linha in r.resumo.splitlines():
                st.markdown(f"- {linha}")
        with c2:
            st.pyplot(graficos.grafico_iac(r.iac, r.nome), width="stretch")

    # ------------------------------------------------------------------------------ Planilha
    with abas[1]:
        st.markdown("Chuva mensal (mm). 🟥 falha (sem dado) · 🟧 falha preenchida com a média do mês · "
                    "linhas cinzas = ano sem meses suficientes (fica fora do IAC).")
        t = r.tabela.copy()
        an = r.anual.set_index("Ano")
        t["Total"] = an["Total"].where(an["Valido"])
        t["Meses"] = an["Meses_validos"]
        t["Completo"] = an["Valido"].map({True: "Sim", False: "Não"})
        orig = r.tabela_original

        def cores(df):
            out = pd.DataFrame("", index=df.index, columns=df.columns)
            for ano in df.index:
                if df.loc[ano, "Completo"] == "Não":
                    out.loc[ano, :] = "background-color:#eef1f5;color:#7b8794"
                for m_ in MESES:
                    if ano in orig.index and pd.isna(orig.loc[ano, m_]):
                        out.loc[ano, m_] = "background-color:#fde2cf" if pd.notna(df.loc[ano, m_]) else "background-color:#fecaca"
            return out

        st.dataframe(t.style.apply(cores, axis=None).format(precision=1, decimal=",", thousands=".", na_rep="—"),
                     width="stretch", height=560)
        c1, c2, _ = st.columns([1, 1, 2])
        with c1:
            if st.button("📊 Gerar planilha Excel (com fórmulas e gráficos)", type="primary"):
                with st.spinner("Montando a planilha…"):
                    with tempfile.TemporaryDirectory() as tmp:
                        arq = Path(tmp) / "iac.xlsx"
                        gerar_planilha(r, arq)
                        st.session_state[f"xlsx_{r.nome}"] = arq.read_bytes()
            if f"xlsx_{r.nome}" in st.session_state:
                st.download_button("⬇️ Baixar planilha", st.session_state[f"xlsx_{r.nome}"],
                                   file_name=f"IAC_{normalizar(r.nome).replace(' ', '_')}_{p['ano_ini']}-{p['ano_fim']}.xlsx",
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        with c2:
            st.download_button("⬇️ Dados mensais (CSV)", r.tabela.to_csv(sep=";", decimal=",").encode("utf-8-sig"),
                               file_name=f"{normalizar(r.nome).replace(' ', '_')}_mensal.csv", mime="text/csv")

    # ------------------------------------------------------------------------------ IAC
    with abas[2]:
        m = st.columns(4)
        m[0].metric("N̄ — média da série", f"{fmt(p['media'])} mm")
        m[1].metric(f"M̄ — média dos {p['n_extremos']} maiores", f"{fmt(p['M_10_maiores'])} mm")
        m[2].metric(f"X̄ — média dos {p['n_extremos']} menores", f"{fmt(p['X_10_menores'])} mm")
        m[3].metric("Anos úmidos / secos", f"{int((v.IAC >= 0).sum())} / {int((v.IAC < 0).sum())}")
        c1, c2 = st.columns([2, 3])
        with c1:
            tab = r.iac[["Ano", "Total", "Anomalia_mm", "IAC", "Classe"]].rename(
                columns={"Total": "Chuva (mm)", "Anomalia_mm": "Anomalia (mm)"})

            def cor_linha(s):
                c = cor_classe(s["Classe"])
                txt = "#fff" if c.lower() in ("#08519c", "#3182bd", "#e6550d", "#a63603") else "#1f2933"
                return [f"background-color:{c};color:{txt}" if col == "Classe" else "" for col in s.index]

            st.dataframe(tab.style.apply(cor_linha, axis=1).format(
                {"Chuva (mm)": "{:.1f}", "Anomalia (mm)": "{:+.1f}", "IAC": "{:+.2f}"}, na_rep="—", decimal=","),
                hide_index=True, width="stretch", height=520)
            st.dataframe(r.classes.style.format({"%": "{:.0f}%"}), hide_index=True, width="stretch")
            st.download_button("⬇️ IAC (CSV)", r.iac.to_csv(sep=";", decimal=",", index=False).encode("utf-8-sig"),
                               file_name=f"{normalizar(r.nome).replace(' ', '_')}_iac.csv", mime="text/csv")
        with c2:
            st.pyplot(graficos.grafico_iac(r.iac, r.nome), width="stretch")
            st.pyplot(graficos.grafico_classes(r.iac, r.nome), width="stretch")

    # ------------------------------------------------------------------------------ Gráficos
    with abas[3]:
        c1, c2 = st.columns([1, 4])
        with c1:
            tipo = st.radio("Gráfico", [t for t, _ in graficos.GRAFICOS], label_visibility="collapsed")
            chave = dict(graficos.GRAFICOS)[tipo]
        fig = graficos.gerar(chave, r)
        with c2:
            st.pyplot(fig, width="stretch")
        with c1:
            st.download_button("⬇️ Este gráfico (PNG)", fig_png(fig), file_name=f"{normalizar(r.nome).replace(' ', '_')}_{chave}.png",
                               mime="image/png")
            if st.button("📦 Preparar todos (ZIP)"):
                b = io.BytesIO()
                with zipfile.ZipFile(b, "w") as z:
                    for t_, k_ in graficos.GRAFICOS:
                        z.writestr(f"{k_}.png", fig_png(graficos.gerar(k_, r)))
                st.session_state[f"zip_{r.nome}"] = b.getvalue()
            if f"zip_{r.nome}" in st.session_state:
                st.download_button("⬇️ Baixar ZIP", st.session_state[f"zip_{r.nome}"],
                                   file_name=f"graficos_{normalizar(r.nome).replace(' ', '_')}.zip", mime="application/zip")

    # ------------------------------------------------------------------------------ Estatísticas
    with abas[4]:
        c1, c2 = st.columns([1, 2])
        with c1:
            st.markdown("#### Estatística descritiva (chuva anual)")
            st.dataframe(r.estat.style.format({"Valor": lambda x: fmt(x, 0 if float(x).is_integer() else 2)}),
                         hide_index=True, width="stretch")
        with c2:
            st.markdown("#### Climatologia mensal")
            st.dataframe(r.clima.style.format(precision=1, decimal=","), hide_index=True, width="stretch")
        st.markdown("#### Testes de tendência (Mann-Kendall, Sen) e de ponto de mudança (Pettitt) — 5%")

        def fv(x):
            if isinstance(x, str):
                return x
            x = float(x)
            return fmt(x, 0) if x.is_integer() else fmt(x, 4 if abs(x) < 1 else 2)

        st.dataframe(r.testes.assign(Valor=r.testes["Valor"].map(fv)).style.apply(
            lambda s: ["background-color:#fde68a" if isinstance(x, str) and ("significativa a 5%" in x or x.startswith("Mudança signif"))
                       else "" for x in s], subset=["Valor"]), hide_index=True, width="stretch")

# ---------------------------------------------------------------------------------- Comparar
with abas[5]:
    if len(resultados) < 2:
        st.info("Selecione duas ou mais cidades (ou uma bacia inteira com **Todas**) para comparar.")
    else:
        series_iac = {n: rr.iac for n, rr in resultados.items()}
        st.pyplot(graficos.grafico_comparacao_calor(series_iac), width="stretch")
        if len(series_iac) <= 6:
            st.pyplot(graficos.grafico_comparacao(series_iac), width="stretch")
        linhas = []
        for n, rr in resultados.items():
            vv = rr.iac.dropna(subset=["IAC"])
            t_ = rr.testes.set_index(["Teste", "Parâmetro"])["Valor"]
            linhas.append({
                "Cidade": n, "Postos": len(rr.postos), "Anos completos": rr.params["n_anos"],
                "Média anual (mm)": rr.params["media"], "CV (%)": float(rr.estat.set_index("Estatística").loc["Coeficiente de variação (%)", "Valor"]),
                "Anos secos": int((vv.IAC < 0).sum()), "Anos úmidos": int((vv.IAC >= 0).sum()),
                "Ano mais seco": int(vv.loc[vv.IAC.idxmin(), "Ano"]), "Ano mais úmido": int(vv.loc[vv.IAC.idxmax(), "Ano"]),
                "Sen (mm/ano)": t_.get(("Sen", "Declividade de Sen (mm/ano)")),
                "Mann-Kendall p": t_.get(("Mann-Kendall", "p-valor")),
                "Tendência": t_.get(("Mann-Kendall", "Resultado")),
            })
        comp = pd.DataFrame(linhas)
        st.markdown("#### Resumo por cidade")
        st.dataframe(comp.style.format({"Média anual (mm)": "{:.0f}", "CV (%)": "{:.1f}", "Sen (mm/ano)": "{:+.2f}",
                                        "Mann-Kendall p": "{:.3f}"}, decimal=","), hide_index=True, width="stretch")
        tab_iac = None
        for n, rr in resultados.items():
            s = rr.iac.set_index("Ano")["IAC"].rename(n)
            tab_iac = s.to_frame() if tab_iac is None else tab_iac.join(s, how="outer")
        st.markdown("#### IAC por ano e cidade")
        st.dataframe(tab_iac.style.background_gradient(cmap="BrBG", vmin=-4, vmax=4).format("{:+.2f}", na_rep="—", decimal=","),
                     width="stretch", height=420)
        c1, c2, _ = st.columns([1, 1, 2])
        c1.download_button("⬇️ Resumo (CSV)", comp.to_csv(sep=";", decimal=",", index=False).encode("utf-8-sig"),
                           file_name="resumo_cidades.csv", mime="text/csv")
        c2.download_button("⬇️ IAC por cidade (CSV)", tab_iac.to_csv(sep=";", decimal=",").encode("utf-8-sig"),
                           file_name="iac_por_cidade.csv", mime="text/csv")

# ---------------------------------------------------------------------------------- Postos
with abas[6]:
    st.markdown("Catálogo de todos os postos pluviométricos da base, com o período coberto. "
                "Escolha um posto para ver a série mensal e baixar os dados brutos.")
    busca = st.text_input("Buscar posto ou município", placeholder="ex.: Serra Talhada")
    cat = postos_df.copy()
    cat["bacias"] = cat["municipio"].map(
        lambda m: "; ".join(sorted(bacias_df[bacias_df["chave"] == chave_municipio(m)]["bacia"].str.replace(r" \(UP\d+\)", "", regex=True))))
    if busca:
        n = normalizar(busca)
        cat = cat[cat["nome"].map(normalizar).str.contains(n, regex=False) | cat["municipio"].map(normalizar).str.contains(n, regex=False)]
    st.dataframe(cat[["codigo", "nome", "municipio", "bacias", "primeiro_ano", "ultimo_ano", "anos_completos", "meses_com_dado"]]
                 .rename(columns={"codigo": "Código", "nome": "Posto", "municipio": "Município", "bacias": "Bacia(s)",
                                  "primeiro_ano": "Primeiro ano", "ultimo_ano": "Último ano",
                                  "anos_completos": "Anos completos", "meses_com_dado": "Meses com dado"}),
                 hide_index=True, width="stretch", height=360)
    rot = {r_.codigo: f"{r_.nome} [{r_.codigo}] — {r_.municipio}" for r_ in cat.itertuples() if r_.meses_com_dado > 0}
    if rot:
        cod = st.selectbox("Ver série de um posto", list(rot), format_func=rot.get)
        s = serie_posto(cod)
        tabp = s.pivot_table(index="ano", columns="mes", values="valor").reindex(columns=range(1, 13))
        tabp.columns = MESES
        tabp.index.name = "Ano"
        tabp["Total"] = tabp.sum(axis=1, min_count=12)
        c1, c2 = st.columns([3, 2])
        c1.dataframe(tabp.style.format(precision=1, decimal=",", na_rep="—"), width="stretch", height=420)
        c2.pyplot(graficos.grafico_mapa_calor(tabp[MESES], rot[cod].split(" [")[0]), width="stretch")
        c2.download_button("⬇️ Dados deste posto (CSV)", tabp.to_csv(sep=";", decimal=",").encode("utf-8-sig"),
                           file_name=f"posto_{cod}.csv", mime="text/csv")
    st.download_button("⬇️ Base completa (todos os postos, CSV)", chuva_df.to_csv(sep=";", decimal=",", index=False).encode("utf-8-sig"),
                       file_name="apac_chuva_mensal_todos_postos.csv", mime="text/csv")

# ---------------------------------------------------------------------------------- Sobre
with abas[7]:
    leg = "".join(f"<span class='legenda' style='background:{c};color:{'#fff' if n.startswith(('Extrem', 'Muito')) else '#1f2933'}'>{n}</span>"
                  for *_, n, c in CLASSES_IAC)
    st.markdown(f"""
### Fonte dos dados
Histórico pluviométrico dos postos da **APAC — Agência Pernambucana de Águas e Clima** (Monitoramento Pluviométrico,
visualização mensal). A base deste site é atualizada periodicamente por um coletor automático; a data da última
atualização aparece na barra lateral. Nas tabelas da APAC, “-” num mês significa que nenhum dia teve chuva acima de 0;
o site conta esses meses como 0 mm, e anos com os 12 meses em “-” ficam sem dado.

### Índice de Anomalia de Chuva (IAC)
Rooy (1965), adaptado por Freitas (2005):

- anomalia positiva: **IAC = 3 · (N − N̄) / (M̄ − N̄)**
- anomalia negativa: **IAC = −3 · (N − N̄) / (X̄ − N̄)**

N = precipitação anual; N̄ = média anual da série; M̄ e X̄ = médias dos 10 maiores e dos 10 menores totais anuais.
Só entram anos com o número mínimo de meses escolhido (padrão 12). Quando a cidade tem mais de um posto, usa-se a média
mês a mês dos postos marcados.

**Classes** (Freitas, 2005; Araújo et al., 2009): ≥ 4 · 2 a 4 · 0 a 2 · 0 a −2 · −2 a −4 · ≤ −4<br>{leg}

### Testes estatísticos
**Mann-Kendall** (tendência monotônica), **declividade de Sen** (magnitude da tendência, mm/ano) e **Pettitt**
(ponto de mudança), todos a 5% de significância, aplicados à precipitação anual dos anos completos.

### Bacias hidrográficas
13 bacias principais (UP1–UP13) com os municípios listados pela APAC em cada bacia, separados em totalmente inseridos,
com sede na bacia e parcialmente inseridos.

### Como citar
Dados: APAC — Agência Pernambucana de Águas e Clima. Processamento: Site IAC Pernambuco (acesso em {date.today():%d/%m/%Y}).
""", unsafe_allow_html=True)
