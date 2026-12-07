"""Gera a planilha Excel do estudo de IAC.

Organização (uma aba por etapa do método):
  Leia-me        – localidade, postos, período, composição da série e como ler
  IAC            – TABELA COMPLETA: ano, chuva de jan a dez, total, meses, anomalia, IAC, classe e fonte
  Cálculo do IAC – parâmetros (N̄, M̄, X̄) e a série ordenada que mostra quais anos entram em M̄ e X̄
  Classes        – frequência das classes
  Estatísticas   – estatística da chuva anual e climatologia mensal
  Testes         – Mann-Kendall, Sen, Pettitt
  IAC mensal     – IAC de cada mês
  Postos         – dados originais de cada posto usado
  Gráficos       – gráfico nativo do Excel + figuras

Todas as contas são FÓRMULAS (recalculam se um valor for corrigido) e o resultado de cada fórmula
também é gravado no arquivo, para aparecer em qualquer visualizador (celular, Google Planilhas,
modo protegido do Excel).
"""
from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as XLImage
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import graficos
from .analise import ResultadoAnalise
from .calculos import CLASSES_IAC, MESES

F = "Arial"
AZUL_ENTRADA = Font(name=F, color="0000FF")
VERDE_LINK = Font(name=F, color="008000")
NORMAL = Font(name=F)
NEGRITO = Font(name=F, bold=True)
PEQ = Font(name=F, italic=True, color="52606D", size=9)
TITULO = Font(name=F, bold=True, size=14, color="1F3A5F")
SUBT = Font(name=F, bold=True, size=11, color="1F3A5F")
CAB = Font(name=F, bold=True, color="FFFFFF")
FUNDO_CAB = PatternFill("solid", fgColor="1F4E79")
FUNDO_CAB2 = PatternFill("solid", fgColor="2E6E8E")
FUNDO_PARAM = PatternFill("solid", fgColor="FFFF00")
FUNDO_PREENCHIDO = PatternFill("solid", fgColor="FCE4D6")
FUNDO_FALHA = PatternFill("solid", fgColor="FDE2E2")
FUNDO_INCOMPLETO = PatternFill("solid", fgColor="EEF1F0")
FUNDO_TOTAL = PatternFill("solid", fgColor="EAF1F7")
CORES_POSTO = ["D6ECEF", "E6E0F3", "F3EBC8", "DCEBD9", "F2DDE6", "E3E8EE"]
FINO = Side(style="thin", color="BFC7D5")
BORDA = Border(left=FINO, right=FINO, top=FINO, bottom=FINO)
CENTRO = Alignment(horizontal="center", vertical="center")
ESQ = Alignment(horizontal="left", vertical="center")
QUEBRA = Alignment(wrap_text=True, vertical="top")

ABREV = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]


def _classe(d: float) -> str:
    return ("Extremamente úmido" if d >= 4 else "Muito úmido" if d >= 2 else "Úmido" if d >= 0 else
            "Seco" if d > -2 else "Muito seco" if d > -4 else "Extremamente seco")


def _formula_classe(ref: str) -> str:
    return (f'=IF({ref}="","Ano incompleto",IF({ref}>=4,"Extremamente úmido",IF({ref}>=2,"Muito úmido",'
            f'IF({ref}>=0,"Úmido",IF({ref}>-2,"Seco",IF({ref}>-4,"Muito seco","Extremamente seco"))))))')


class _Escritor:
    """Escreve células e guarda o resultado de cada fórmula (gravado depois no XML)."""

    def __init__(self):
        self.cache: dict[str, dict] = {}

    def val(self, ws, lin, col, v, fonte=NORMAL, fmt=None, fundo=None, alin=CENTRO, borda=True):
        c = ws.cell(lin, col, v)
        c.font = fonte
        if fmt:
            c.number_format = fmt
        if fundo:
            c.fill = fundo
        if alin:
            c.alignment = alin
        if borda:
            c.border = BORDA
        return c

    def fx(self, ws, lin, col, formula, resultado, *a, **kw):
        c = self.val(ws, lin, col, formula, *a, **kw)
        if isinstance(resultado, (np.floating, np.integer)):
            resultado = resultado.item()
        if isinstance(resultado, float) and resultado != resultado:
            resultado = ""
        self.cache.setdefault(ws.title, {})[c.coordinate] = resultado
        return c


def _cab(ws, linha, textos, col0=1, fundo=FUNDO_CAB, altura=30):
    for i, t in enumerate(textos):
        c = ws.cell(linha, col0 + i, t)
        c.font, c.fill, c.border = CAB, fundo, BORDA
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[linha].height = altura


def _larguras(ws, larguras: dict):
    for col, w in larguras.items():
        ws.column_dimensions[col].width = w


def _titulo(ws, texto, sub=None):
    ws["A1"] = texto
    ws["A1"].font = TITULO
    ws.row_dimensions[1].height = 22
    if sub:
        ws["A2"] = sub
        ws["A2"].font = PEQ


def _curto(nome: str) -> str:
    """'Inajá (CHESF) (33)' -> 'Posto 33' (mais legível na coluna Fonte)."""
    import re
    m = re.search(r"\((\d+)\)\s*$", str(nome))
    return f"Posto {m.group(1)}" if m else str(nome)


def _fonte_do_ano(r: ResultadoAnalise, ano: int) -> str:
    info = r.info_composicao or {}
    if info.get("modo") == "principal" and r.origem is not None and ano in r.origem.index:
        o = r.origem.loc[ano]
        principal = _curto(info.get("principal", ""))
        emprestados = {}
        for m, ab in zip(MESES, ABREV):
            v = o[m]
            if isinstance(v, str) and v:
                emprestados.setdefault(_curto(v), []).append(ab)
        if not emprestados:
            return principal
        partes = [f"{k} ({'ano todo' if len(ms) == 12 else ', '.join(ms)})" for k, ms in emprestados.items()]
        if all(len(ms) == 12 for ms in emprestados.values()):
            return "; ".join(partes)
        return f"{principal} + " + "; ".join(partes)
    usados = [k for k, t in (r.por_posto or {}).items() if ano in t.index and t.loc[ano].notna().any()]
    if len(usados) <= 1:
        return _curto(usados[0]) if usados else (_curto(r.postos[0]) if len(r.postos) == 1 else "")
    return "Média: " + ", ".join(_curto(u) for u in usados)


# =================================================================================================
def gerar_planilha(r: ResultadoAnalise, destino: str | Path, incluir_graficos: bool = True) -> Path:
    destino = Path(destino)
    E = _Escritor()
    wb = Workbook()

    tab = r.tabela.copy()
    orig = r.tabela_original
    anos = [int(a) for a in tab.index]
    n = len(anos)
    vals = np.array([[np.nan if v != v else round(float(v), 1) for v in tab.loc[a, MESES]] for a in tab.index])
    meses_min = int(r.opcoes.meses_minimos)
    n_ext = int(r.params["n_extremos"])
    cont = (~np.isnan(vals)).sum(axis=1)
    totais = [round(float(np.nansum(vals[i])), 6) if cont[i] >= meses_min else None for i in range(n)]
    num = [t for t in totais if t is not None]
    media = float(np.mean(num)) if num else 0.0
    ordem_desc = sorted(num, reverse=True)
    M = float(np.mean(ordem_desc[:n_ext])) if num else 0.0
    X = float(np.mean(ordem_desc[-n_ext:])) if num else 0.0
    desvio = float(np.std(num, ddof=1)) if len(num) > 1 else 0.0

    def iac_de(t):
        if t >= media:
            return 3 * (t - media) / (M - media) if M != media else 0.0
        return -3 * (t - media) / (X - media) if X != media else 0.0

    info = r.info_composicao or {}
    principal_modo = info.get("modo") == "principal"
    complementares = list((info.get("preenchidos") or {}).keys())
    cor_posto = {k: PatternFill("solid", fgColor=CORES_POSTO[i % len(CORES_POSTO)]) for i, k in enumerate(complementares)}

    # ------------------------------------------------------------------ posições
    I0 = 6                       # 1ª linha de dados na aba IAC
    IF_ = I0 + n - 1             # última linha
    LM = IF_ + 1                 # linha de médias
    CALC = "'Cálculo do IAC'"
    P_MEDIA, P_M, P_X, P_N, P_MIN, P_ANOS, P_DP = (f"{CALC}!$C${k}" for k in (5, 6, 7, 8, 9, 10, 11))

    # ================================================================== Leia-me
    ws = wb.active
    ws.title = "Leia-me"
    _titulo(ws, f"Estudo de IAC — {r.nome}")
    if principal_modo:
        comp_txt = (f"Posto principal {info.get('principal')}, com as falhas completadas por "
                    + "; ".join(f"{k} ({info['preenchidos'][k]} meses"
                                + (f", × {info['fatores'][k][0]:.3f} pela razão das médias"
                                   if r.composicao.ajuste_razao and info['fatores'][k][1] >= 5 else "") + ")"
                                for k in complementares)
                    + (" — preenchimento mês a mês" if r.composicao.preenchimento == "mes"
                       else " — troca do ano inteiro quando o principal está incompleto"))
    elif len(r.postos) > 1:
        comp_txt = "Média mês a mês dos postos listados"
    else:
        comp_txt = "Série de um único posto"
    linhas_info = [
        ("Localidade", r.nome),
        ("Posto(s) APAC", "; ".join(r.postos)),
        ("Composição da série", comp_txt),
        ("Período analisado", f"{anos[0]}–{anos[-1]}"),
        ("Anos completos (entram no IAC)", len(num)),
        ("Meses mínimos para o ano entrar", meses_min),
        ("Falhas preenchidas com a média do mês?", "Sim" if r.opcoes.preencher_falhas else "Não"),
        ("Fonte dos dados", "APAC — Agência Pernambucana de Águas e Clima, Monitoramento Pluviométrico"),
        ("Gerado em", datetime.now().strftime("%d/%m/%Y %H:%M")),
    ]
    for i, (k, v) in enumerate(linhas_info, start=3):
        ws.cell(i, 1, k).font = NEGRITO
        c = ws.cell(i, 2, v)
        c.font, c.alignment = NORMAL, Alignment(horizontal="left", vertical="top", wrap_text=True)
        if len(str(v)) > 95:
            ws.row_dimensions[i].height = 15 * (len(str(v)) // 95 + 1)
    l = len(linhas_info) + 4
    ws.cell(l, 1, "Abas").font = SUBT
    abas = [
        ("IAC", "Tabela completa: chuva de cada mês, total anual, anomalia, IAC, classe e de qual posto veio cada dado."),
        ("Cálculo do IAC", "Parâmetros N̄, M̄ e X̄ e a série ordenada que mostra quais anos formam M̄ (maiores) e X̄ (menores)."),
        ("Classes", "Quantos anos caíram em cada classe do IAC."),
        ("Estatísticas", "Estatística descritiva da chuva anual e climatologia mensal."),
        ("Testes", "Mann-Kendall, declividade de Sen e Pettitt sobre a chuva anual."),
        ("IAC mensal", "IAC de cada mês comparado com o mesmo mês dos outros anos."),
        ("Postos", "Dados originais de cada posto usado, para conferência."),
        ("Gráficos", "Gráfico do IAC (Excel) e figuras do estudo."),
    ]
    for i, (a, t) in enumerate(abas, start=l + 1):
        ws.cell(i, 1, a).font = NEGRITO
        c = ws.cell(i, 2, t)
        c.font, c.alignment = NORMAL, Alignment(wrap_text=True, vertical="top")
    l = l + len(abas) + 2
    ws.cell(l, 1, "Método").font = SUBT
    textos = [
        "IAC de Rooy (1965): anomalia positiva IAC = 3·(N − N̄)/(M̄ − N̄); anomalia negativa IAC = −3·(N − N̄)/(X̄ − N̄).",
        f"N = precipitação anual; N̄ = média da série; M̄ = média dos {n_ext} maiores totais; X̄ = média dos {n_ext} menores totais.",
        "Classes (Freitas, 2005; Araújo et al., 2009): ≥ 4 extremamente úmido; 2 a 4 muito úmido; 0 a 2 úmido; "
        "0 a −2 seco; −2 a −4 muito seco; ≤ −4 extremamente seco.",
        "Anos com menos meses que o mínimo ficam sem total anual e não entram no IAC (linha cinza).",
    ]
    if r.opcoes.zeros_chuvosos_falha:
        textos.append("Na APAC, “-” = nenhum dia com chuva no mês. Nos meses em que o posto costuma chover (mediana ≥ "
                      "30 mm) e o “-” é raro, ele foi tratado como falha de medição; nos meses secos, como 0 mm.")
    for i, t in enumerate(textos, start=l + 1):
        c = ws.cell(i, 2, t)
        c.font, c.alignment = NORMAL, Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[i].height = 30 if len(t) > 100 else 16
    l = l + len(textos) + 2
    ws.cell(l, 1, "Cores").font = SUBT
    legenda = [
        (PatternFill("solid", fgColor="FFFFFF"), AZUL_ENTRADA, "Número azul", "Dado da APAC (pode corrigir; o resto recalcula)."),
        (FUNDO_FALHA, NORMAL, "Vermelho claro", "Mês sem dado (falha)."),
        (FUNDO_PREENCHIDO, NORMAL, "Laranja claro", "Falha preenchida com a média do mês."),
        (FUNDO_INCOMPLETO, NORMAL, "Cinza", "Ano incompleto, fora do IAC."),
        (FUNDO_PARAM, AZUL_ENTRADA, "Amarelo", "Parâmetro que pode ser alterado."),
    ] + [(cor_posto[k], Font(name=F, italic=True), k, "Valor emprestado deste posto para completar o principal.")
         for k in complementares]
    for i, (fundo, fonte, a, t) in enumerate(legenda, start=l + 1):
        c = ws.cell(i, 1, a)
        c.fill, c.font, c.border = fundo, fonte, BORDA
        ws.cell(i, 2, t).font = NORMAL
    _larguras(ws, {"A": 42, "B": 105})

    # ================================================================== IAC (tabela completa)
    wi = wb.create_sheet("IAC")
    _titulo(wi, f"Índice de Anomalia de Chuva (IAC) — {r.nome}, {anos[0]}–{anos[-1]}",
            "Chuva mensal em mm (números azuis = dados da APAC). Total, anomalia, IAC e classe são fórmulas "
            "que usam os parâmetros da aba 'Cálculo do IAC'.")
    # faixa de grupo sobre o cabeçalho
    wi.merge_cells(start_row=4, start_column=2, end_row=4, end_column=13)
    wi.cell(4, 2, "Precipitação mensal (mm)")
    wi.merge_cells(start_row=4, start_column=14, end_row=4, end_column=18)
    wi.cell(4, 14, "Cálculo do IAC")
    for col in (2, 14):
        c = wi.cell(4, col)
        c.font, c.fill, c.alignment = CAB, FUNDO_CAB2, CENTRO
    for col in range(1, 20):
        wi.cell(4, col).border = BORDA
        if col in (1, 19):
            wi.cell(4, col).fill = FUNDO_CAB2
    _cab(wi, 5, ["Ano"] + ABREV + ["Total anual (mm)", "Meses com dado", "Anomalia (mm)", "IAC", "Classe",
                                   "Fonte dos dados"], altura=42)
    for i, ano in enumerate(anos):
        lin = I0 + i
        completo = totais[i] is not None
        E.val(wi, lin, 1, ano, NEGRITO, "0")
        for j, m in enumerate(MESES):
            v = vals[i, j]
            o = r.origem.loc[ano, m] if r.origem is not None and ano in r.origem.index else ""
            emprestado = isinstance(o, str) and o in cor_posto
            c = E.val(wi, lin, 2 + j, None if v != v else float(v),
                      Font(name=F, color="0000FF", italic=emprestado), "0.0")
            if emprestado:
                c.fill = cor_posto[o]
                c.comment = Comment(f"Valor do posto {o}", "App IAC")
            elif r.opcoes.preencher_falhas and ano in orig.index and orig.loc[ano, m] != orig.loc[ano, m] and v == v:
                c.fill = FUNDO_PREENCHIDO
                c.comment = Comment("Falha preenchida com a média do mês", "App IAC")
            elif v != v:
                c.fill = FUNDO_FALHA
        t = totais[i]
        E.fx(wi, lin, 14, f'=IF(O{lin}>={P_MIN},SUM(B{lin}:M{lin}),"")', t if completo else "", NEGRITO, "#,##0.0",
             FUNDO_TOTAL)
        E.fx(wi, lin, 15, f"=COUNT(B{lin}:M{lin})", int(cont[i]), NORMAL, "0")
        E.fx(wi, lin, 16, f'=IF(N{lin}="","",N{lin}-{P_MEDIA})', (t - media) if completo else "", NORMAL,
             "+#,##0.0;-#,##0.0;0.0")
        d = iac_de(t) if completo else ""
        E.fx(wi, lin, 17, f'=IF(N{lin}="","",IF(N{lin}>={P_MEDIA},3*(N{lin}-{P_MEDIA})/({P_M}-{P_MEDIA}),'
                          f'-3*(N{lin}-{P_MEDIA})/({P_X}-{P_MEDIA})))', d, NEGRITO, "+0.00;-0.00;0.00")
        E.fx(wi, lin, 18, _formula_classe(f"Q{lin}"), _classe(d) if completo else "Ano incompleto", NORMAL)
        E.val(wi, lin, 19, _fonte_do_ano(r, ano), Font(name=F, size=9, color="52606D"), alin=ESQ)
        # chave de ordenação (desempata anos com o mesmo total) — coluna oculta usada na série ordenada
        E.fx(wi, lin, 20, f'=IF(N{lin}="","",N{lin}+A{lin}/10000000)', (t + ano / 1e7) if completo else "",
             Font(name=F, size=8, color="9AA5B1"), "0.0000000", borda=False)
    # médias
    E.val(wi, LM, 1, "Média", NEGRITO)
    for j in range(12):
        col = get_column_letter(2 + j)
        coluna = vals[:, j]
        E.fx(wi, LM, 2 + j, f'=IFERROR(AVERAGE({col}{I0}:{col}{IF_}),"")',
             float(np.nanmean(coluna)) if (~np.isnan(coluna)).any() else "", NEGRITO, "0.0", FUNDO_TOTAL)
    E.fx(wi, LM, 14, f'=IFERROR(AVERAGE(N{I0}:N{IF_}),"")', media if num else "", NEGRITO, "#,##0.0", FUNDO_TOTAL)
    for col in range(15, 20):
        E.val(wi, LM, col, None, fundo=FUNDO_TOTAL)
    # formatação condicional
    for lo, hi, nome, cor in CLASSES_IAC:
        wi.conditional_formatting.add(
            f"R{I0}:R{IF_}", CellIsRule(operator="equal", formula=[f'"{nome}"'],
                                        fill=PatternFill("solid", fgColor=cor.strip("#")),
                                        font=Font(name=F, color="FFFFFF" if nome.startswith(("Extrem", "Muito")) else "000000")))
    wi.conditional_formatting.add(f"A{I0}:A{IF_}", FormulaRule(formula=[f'$N{I0}=""'], fill=FUNDO_INCOMPLETO))
    wi.conditional_formatting.add(f"N{I0}:R{IF_}", FormulaRule(formula=[f'$N{I0}=""'], fill=FUNDO_INCOMPLETO))
    wi.conditional_formatting.add(
        f"Q{I0}:Q{IF_}", ColorScaleRule(start_type="num", start_value=-4, start_color="E9A56B",
                                        mid_type="num", mid_value=0, mid_color="FFFFFF",
                                        end_type="num", end_value=4, end_color="7FB8D8"))
    wi.freeze_panes = "B6"
    _larguras(wi, {"A": 7, **{get_column_letter(c): 7.2 for c in range(2, 14)}, "N": 11, "O": 8, "P": 11,
                   "Q": 8, "R": 19, "S": 34})
    wi.auto_filter.ref = f"A5:S{IF_}"
    wi.cell(5, 20, "Chave de ordenação").font = Font(name=F, size=8, color="9AA5B1")
    wi.column_dimensions["T"].hidden = True

    # ================================================================== Cálculo do IAC
    wc = wb.create_sheet("Cálculo do IAC")
    _titulo(wc, "Como o IAC foi calculado",
            "Os parâmetros abaixo alimentam as fórmulas da aba IAC. Mude os campos amarelos para refazer o cálculo.")
    _cab(wc, 4, ["Símbolo", "Parâmetro", "Valor", "Como é obtido"], fundo=FUNDO_CAB)
    rngN = f"IAC!$N${I0}:$N${IF_}"
    S0 = 15                      # 1ª linha da série ordenada
    SF = S0 + max(n, 1) - 1
    params = [
        (5, "N̄", "Média da série (mm)", f"=AVERAGE({rngN})", media, "#,##0.0",
         "Média dos totais anuais dos anos completos"),
        (6, "M̄", "Média dos maiores totais (mm)", f'=AVERAGEIFS(C{S0}:C{SF},A{S0}:A{SF},"<="&C8)', M, "#,##0.0",
         "Média dos N maiores totais (grupo 'Maiores' na série ordenada)"),
        (7, "X̄", "Média dos menores totais (mm)",
         f'=AVERAGEIFS(C{S0}:C{SF},A{S0}:A{SF},">"&(C10-C8),A{S0}:A{SF},"<="&C10)', X, "#,##0.0",
         "Média dos N menores totais (grupo 'Menores' na série ordenada)"),
        (8, "N", "Nº de anos extremos", n_ext, None, "0", "Padrão do método: 10 (pode alterar)"),
        (9, "", "Meses mínimos para o ano completo", meses_min, None, "0", "Ano com menos meses não entra no IAC"),
        (10, "n", "Anos completos", f"=COUNT({rngN})", len(num), "0", "Anos que entram no cálculo"),
        (11, "s", "Desvio padrão (mm)", f"=IFERROR(STDEV({rngN}),0)", desvio, "#,##0.0", "Desvio padrão amostral"),
    ]
    for lin, simb, rot, f, res, fmt, como in params:
        E.val(wc, lin, 1, simb, NEGRITO)
        E.val(wc, lin, 2, rot, NORMAL, alin=ESQ)
        if res is None:
            E.val(wc, lin, 3, f, AZUL_ENTRADA, fmt, FUNDO_PARAM)
        else:
            E.fx(wc, lin, 3, f, res, NEGRITO, fmt)
        E.val(wc, lin, 4, como, Font(name=F, size=9, color="52606D"), alin=ESQ)
    wc["C8"].comment = Comment("Padrão do método de Rooy: 10 maiores e 10 menores totais anuais.", "App IAC")
    wc.cell(12, 1, "IAC > 0:  3·(N − N̄)/(M̄ − N̄)        IAC < 0:  −3·(N − N̄)/(X̄ − N̄)").font = Font(
        name=F, italic=True, color="1F3A5F")
    wc.cell(S0 - 2, 1, "Série ordenada (do mais chuvoso para o mais seco)").font = SUBT
    _cab(wc, S0 - 1, ["Posição", "Ano", "Precipitação anual (mm)", "Grupo"], fundo=FUNDO_CAB2)
    anos_tot = [(anos[i], totais[i]) for i in range(n) if totais[i] is not None]
    ordenados = sorted(anos_tot, key=lambda x: (-x[1], -x[0]))
    rngA = f"IAC!$A${I0}:$A${IF_}"
    rngT = f"IAC!$T${I0}:$T${IF_}"
    for k in range(1, max(n, 1) + 1):
        lin = S0 + k - 1
        E.val(wc, lin, 1, k, NORMAL, "0")
        tem = k <= len(ordenados)
        E.fx(wc, lin, 5, f'=IFERROR(LARGE({rngT},A{lin}),"")',
             (ordenados[k - 1][1] + ordenados[k - 1][0] / 1e7) if tem else "", Font(name=F, size=8, color="9AA5B1"),
             "0.0000000", borda=False)
        E.fx(wc, lin, 3, f'=IF(E{lin}="","",INDEX({rngN},MATCH(E{lin},{rngT},0)))', ordenados[k - 1][1] if tem else "",
             NORMAL, "#,##0.0")
        E.fx(wc, lin, 2, f'=IF(E{lin}="","",INDEX({rngA},MATCH(E{lin},{rngT},0)))', ordenados[k - 1][0] if tem else "",
             NORMAL, "0")
        grupo = ("Maiores (M̄)" if k <= n_ext else "Menores (X̄)" if k > len(ordenados) - n_ext else "") if tem else ""
        E.fx(wc, lin, 4, f'=IF(C{lin}="","",IF(A{lin}<=$C$8,"Maiores (M̄)",IF(A{lin}>$C$10-$C$8,"Menores (X̄)","")))',
             grupo, NORMAL)
    wc.conditional_formatting.add(f"A{S0}:D{SF}", FormulaRule(formula=[f'LEFT($D{S0},4)="Maio"'],
                                                              fill=PatternFill("solid", fgColor="D6E9F5")))
    wc.conditional_formatting.add(f"A{S0}:D{SF}", FormulaRule(formula=[f'LEFT($D{S0},4)="Meno"'],
                                                              fill=PatternFill("solid", fgColor="FBE3D0")))
    wc.freeze_panes = f"A{S0}"
    wc.column_dimensions["E"].hidden = True
    _larguras(wc, {"A": 10, "B": 34, "C": 22, "D": 58})

    # ================================================================== Classes
    wk = wb.create_sheet("Classes")
    _titulo(wk, "Frequência das classes do IAC")
    _cab(wk, 3, ["Classe", "Faixa do IAC", "Nº de anos", "% dos anos"])
    faixas = ["IAC ≥ 4", "2 ≤ IAC < 4", "0 ≤ IAC < 2", "−2 < IAC < 0", "−4 < IAC ≤ −2", "IAC ≤ −4"]
    classes_py = [_classe(iac_de(t)) for t in num]
    tot_cl = len(classes_py)
    for k, ((lo, hi, nome, cor), fx) in enumerate(zip(CLASSES_IAC, faixas)):
        lin = 4 + k
        c = E.val(wk, lin, 1, nome, Font(name=F, bold=True, color="FFFFFF" if nome.startswith(("Extrem", "Muito")) else "000000"),
                  fundo=PatternFill("solid", fgColor=cor.strip("#")), alin=ESQ)
        E.val(wk, lin, 2, fx)
        q = classes_py.count(nome)
        E.fx(wk, lin, 3, f"=COUNTIF(IAC!$R${I0}:$R${IF_},A{lin})", q, NORMAL, "0")
        E.fx(wk, lin, 4, f"=IF(SUM($C$4:$C$9)=0,0,C{lin}/SUM($C$4:$C$9))", (q / tot_cl) if tot_cl else 0, NORMAL, "0.0%")
    E.val(wk, 10, 1, "Total", NEGRITO, alin=ESQ)
    E.val(wk, 10, 2, None)
    E.fx(wk, 10, 3, "=SUM(C4:C9)", tot_cl, NEGRITO, "0")
    E.fx(wk, 10, 4, "=SUM(D4:D9)", 1 if tot_cl else 0, NEGRITO, "0.0%")
    umidos = sum(iac_de(t) >= 0 for t in num)
    E.val(wk, 12, 1, "Anos úmidos (IAC ≥ 0)", alin=ESQ)
    E.fx(wk, 12, 3, f'=COUNTIF(IAC!$Q${I0}:$Q${IF_},">=0")', umidos, NORMAL, "0")
    E.val(wk, 13, 1, "Anos secos (IAC < 0)", alin=ESQ)
    E.fx(wk, 13, 3, f'=COUNTIF(IAC!$Q${I0}:$Q${IF_},"<0")', len(num) - umidos, NORMAL, "0")
    _larguras(wk, {"A": 24, "B": 16, "C": 12, "D": 12})

    # ================================================================== Estatísticas
    we = wb.create_sheet("Estatísticas")
    _titulo(we, "Estatística da precipitação")
    we.cell(3, 1, "Chuva anual (anos completos)").font = SUBT
    _cab(we, 4, ["Estatística", "Valor"])
    R = rngN
    a = np.array(num, dtype=float)
    from scipy import stats as sp
    est = [
        ("Nº de anos", f"=COUNT({R})", len(a), "0"),
        ("Média (mm)", f"=AVERAGE({R})", a.mean() if len(a) else "", "#,##0.0"),
        ("Mediana (mm)", f"=MEDIAN({R})", float(np.median(a)) if len(a) else "", "#,##0.0"),
        ("Desvio padrão (mm)", f"=STDEV({R})", desvio, "#,##0.0"),
        ("Coeficiente de variação", "=IFERROR(B8/B6,\"\")", (desvio / a.mean()) if len(a) and a.mean() else "", "0.0%"),
        ("Mínimo (mm)", f"=MIN({R})", a.min() if len(a) else "", "#,##0.0"),
        ("Máximo (mm)", f"=MAX({R})", a.max() if len(a) else "", "#,##0.0"),
        ("Amplitude (mm)", "=B11-B10", (a.max() - a.min()) if len(a) else "", "#,##0.0"),
        ("1º quartil (mm)", f"=QUARTILE({R},1)", float(np.percentile(a, 25)) if len(a) else "", "#,##0.0"),
        ("3º quartil (mm)", f"=QUARTILE({R},3)", float(np.percentile(a, 75)) if len(a) else "", "#,##0.0"),
        ("Assimetria", f"=IFERROR(SKEW({R}),\"\")", float(sp.skew(a, bias=False)) if len(a) > 2 else "", "0.000"),
        ("Curtose", f"=IFERROR(KURT({R}),\"\")", float(sp.kurtosis(a, bias=False)) if len(a) > 3 else "", "0.000"),
    ]
    for k, (rot, f, res, fmt) in enumerate(est):
        E.val(we, 5 + k, 1, rot, alin=ESQ)
        E.fx(we, 5 + k, 2, f, res, NORMAL, fmt)
    we.cell(3, 4, "Climatologia mensal").font = SUBT
    _cab(we, 4, ["Mês", "Média (mm)", "Mediana (mm)", "Desvio (mm)", "Mínimo (mm)", "Máximo (mm)", "% do ano"], col0=4)
    medias_m = []
    for j, m in enumerate(MESES):
        lin = 5 + j
        col = get_column_letter(2 + j)
        Rm = f"IAC!{col}${I0}:{col}${IF_}"
        v = vals[:, j][~np.isnan(vals[:, j])]
        E.val(we, lin, 4, m, NEGRITO, alin=ESQ)
        res = [v.mean() if len(v) else "", float(np.median(v)) if len(v) else "",
               v.std(ddof=1) if len(v) > 1 else "", v.min() if len(v) else "", v.max() if len(v) else ""]
        for k, (f, rr) in enumerate(zip([f"AVERAGE({Rm})", f"MEDIAN({Rm})", f"STDEV({Rm})", f"MIN({Rm})", f"MAX({Rm})"], res)):
            E.fx(we, lin, 5 + k, f"=IFERROR({f},\"\")", rr, NORMAL, "0.0")
        medias_m.append(float(v.mean()) if len(v) else 0.0)
    soma = sum(medias_m)
    for j in range(12):
        lin = 5 + j
        E.fx(we, lin, 10, f"=IFERROR(E{lin}/SUM($E$5:$E$16),\"\")", (medias_m[j] / soma) if soma else "", NORMAL, "0.0%")
    _larguras(we, {"A": 26, "B": 12, "C": 3, "D": 11, "E": 11, "F": 12, "G": 11, "H": 11, "I": 11, "J": 10})

    # ================================================================== Testes
    wt = wb.create_sheet("Testes")
    _titulo(wt, "Testes de tendência e de ponto de mudança (precipitação anual)",
            "Valores calculados pelo App IAC (Python/SciPy) sobre os anos completos. Nível de significância: 5%.")
    _cab(wt, 4, ["Teste", "Variável", "Parâmetro", "Valor"])
    for k, row in enumerate(r.testes.itertuples(index=False)):
        for j, v in enumerate(row):
            if isinstance(v, (np.floating, np.integer)):
                v = v.item()
            c = E.val(wt, 5 + k, 1 + j, v, alin=ESQ if j < 3 else CENTRO)
            if isinstance(v, float):
                c.number_format = "0.0000" if abs(v) < 10 else "#,##0.00"
    _larguras(wt, {"A": 16, "B": 20, "C": 30, "D": 40})

    # ================================================================== IAC mensal
    wm = wb.create_sheet("IAC mensal")
    _titulo(wm, "IAC mensal — cada mês comparado com o mesmo mês dos outros anos")
    _cab(wm, 3, ["Ano"] + ABREV[: len(r.iac_mensal.columns)])
    for i, (ano, linha) in enumerate(r.iac_mensal.iterrows()):
        E.val(wm, 4 + i, 1, int(ano), NEGRITO, "0")
        for j, v in enumerate(linha):
            E.val(wm, 4 + i, 2 + j, None if v != v else round(float(v), 2), NORMAL, "+0.00;-0.00;0.00")
    if len(r.iac_mensal):
        wm.conditional_formatting.add(
            f"B4:M{3 + len(r.iac_mensal)}",
            ColorScaleRule(start_type="num", start_value=-4, start_color="A63603", mid_type="num", mid_value=0,
                           mid_color="FFFFFF", end_type="num", end_value=4, end_color="08519C"))
    wm.freeze_panes = "B4"
    _larguras(wm, {"A": 7, **{get_column_letter(c): 7.5 for c in range(2, 14)}})

    # ================================================================== Postos (dados originais)
    wp = wb.create_sheet("Postos")
    _titulo(wp, "Dados originais de cada posto (mm)",
            "Para conferência. A série da aba IAC foi montada a partir destes postos (veja 'Composição' no Leia-me).")
    lin = 4
    for k, (nome, t) in enumerate((r.por_posto or {}).items()):
        papel = ("principal" if principal_modo and nome == info.get("principal") else
                 "complementar" if nome in complementares else ("média" if len(r.por_posto) > 1 and not principal_modo else ""))
        c = wp.cell(lin, 1, f"{nome}" + (f" — {papel}" if papel else ""))
        c.font = SUBT
        if nome in cor_posto:
            c.fill = cor_posto[nome]
        _cab(wp, lin + 1, ["Ano"] + ABREV + ["Total", "Meses"], fundo=FUNDO_CAB2, altura=18)
        lin += 2
        for ano, linha in t.iterrows():
            E.val(wp, lin, 1, int(ano), NEGRITO, "0")
            for j, m in enumerate(MESES):
                v = linha[m]
                c = E.val(wp, lin, 2 + j, None if v != v else round(float(v), 1), NORMAL, "0.0")
                if v != v:
                    c.fill = FUNDO_FALHA
            q = int(linha.notna().sum())
            E.fx(wp, lin, 14, f'=IF(O{lin}=12,SUM(B{lin}:M{lin}),"")', round(float(linha.sum()), 1) if q == 12 else "",
                 NEGRITO, "#,##0.0")
            E.fx(wp, lin, 15, f"=COUNT(B{lin}:M{lin})", q, NORMAL, "0")
            lin += 1
        lin += 2
    _larguras(wp, {"A": 7, **{get_column_letter(c): 7.2 for c in range(2, 14)}, "N": 10, "O": 8})

    # ================================================================== Gráficos
    wg = wb.create_sheet("Gráficos")
    _titulo(wg, f"Gráficos — {r.nome}")
    ch = BarChart()
    ch.type = "col"
    ch.title = f"IAC anual — {r.nome}"
    ch.y_axis.title = "IAC"
    ch.x_axis.title = "Ano"
    ch.add_data(Reference(wi, min_col=17, min_row=5, max_row=IF_), titles_from_data=True)
    ch.set_categories(Reference(wi, min_col=1, min_row=I0, max_row=IF_))
    ch.legend = None
    ch.roundedCorners = False
    ch.x_axis.delete = False
    ch.y_axis.delete = False
    ch.title.overlay = False
    ch.x_axis.title.overlay = False
    ch.y_axis.title.overlay = False
    ch.height, ch.width = 9, 24
    wg.add_chart(ch, "A3")
    if incluir_graficos:
        tmp = Path(tempfile.mkdtemp(prefix="appiac_"))
        linha = 23
        for _titulo_g, chave in graficos.GRAFICOS:
            try:
                fig = graficos.gerar(chave, r)
            except Exception:
                continue
            png = tmp / f"{chave}.png"
            fig.savefig(png, dpi=90)
            img = XLImage(str(png))
            wg.add_image(img, f"A{linha}")
            linha += int(img.height / 20) + 3

    for w in wb.worksheets:
        w.sheet_view.showGridLines = False
        w.page_setup.orientation = "landscape"
        w.page_setup.fitToWidth, w.page_setup.fitToHeight = 1, 0
        w.sheet_properties.pageSetUpPr.fitToPage = True
    wi.print_title_rows = "4:5"
    wb.active = 1  # abre na aba IAC
    wb.calculation.fullCalcOnLoad = True
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    _gravar_resultados(destino, [w.title for w in wb.worksheets], E.cache)
    return destino


# ---------------------------------------------------------------------------------------------
# resultados das fórmulas gravados no arquivo: aparecem mesmo em visualização protegida,
# no celular e em visualizadores online (o openpyxl só grava a fórmula, sem o resultado)
# ---------------------------------------------------------------------------------------------
def _gravar_resultados(caminho: Path, titulos: list[str], cache: dict):
    """Escreve o resultado (<v>) de cada fórmula dentro do XML das abas."""
    import re
    import shutil
    import zipfile
    from xml.sax.saxutils import escape

    tmp = caminho.with_suffix(".tmp.xlsx")
    with zipfile.ZipFile(caminho) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            dados = zin.read(item.filename)
            m = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", item.filename)
            if m and int(m.group(1)) - 1 < len(titulos) and titulos[int(m.group(1)) - 1] in cache:
                valores = cache[titulos[int(m.group(1)) - 1]]
                xml = dados.decode("utf-8")

                def repor(mt):
                    attrs, formula = mt.group(1), mt.group(2)
                    ref = re.search(r'r="([A-Z]+\d+)"', attrs)
                    if not ref or ref.group(1) not in valores:
                        return mt.group(0)
                    v = valores[ref.group(1)]
                    attrs = re.sub(r'\s+t="[^"]*"', "", attrs)
                    if v is None:
                        v = ""
                    if isinstance(v, str):
                        return f'<c{attrs} t="str"><f>{formula}</f><v>{escape(v)}</v></c>'
                    if isinstance(v, bool):
                        v = int(v)
                    return f"<c{attrs}><f>{formula}</f><v>{repr(float(v)) if isinstance(v, float) else v}</v></c>"

                xml = re.sub(r"<c(\s[^>]*?)><f>(.*?)</f>(?:<v>.*?</v>|<v\s*/>)?</c>", repor, xml, flags=re.S)
                dados = xml.encode("utf-8")
            zout.writestr(item, dados)
    shutil.move(tmp, caminho)
