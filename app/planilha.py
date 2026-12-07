"""Gera a planilha Excel do estudo de IAC no MODELO DO PROJETO (planilha de Arcoverde/INMET).

Abas (as três primeiras são iguais ao modelo):
  IAC-anual      – Código | Posto | Ano | Janeiro…Dezembro | Meses com dado | SOMA | Média (jan a dez) |
                   Anomalia | IAC | Classe; parâmetros do IAC (W:X) e série crescente/decrescente (Z:AB)
  Dados do Posto – espelho dos dados mensais com total anual e análise decadal
  Gráfico IAC    – gráfico de colunas do IAC anual
  Classes, Estatísticas, Testes, Postos, Leia-me – complementos do App/Site IAC

Todas as contas são FÓRMULAS (recalculam se um valor for corrigido) e o resultado de cada fórmula
também é gravado no arquivo, para aparecer em qualquer visualizador (celular, Google Planilhas,
modo protegido do Excel).
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import numpy as np
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .analise import ResultadoAnalise
from .calculos import CLASSES_IAC, MESES

F = "Arial"
AZUL = Font(name=F, size=10, color="0000FF")
VERDE = Font(name=F, size=10, color="008000")
NORMAL = Font(name=F, size=10)
NEGRITO = Font(name=F, size=10, bold=True)
TITULO = Font(name=F, size=12, bold=True)
PEQ = Font(name=F, size=9, italic=True, color="52606D")
FUNDO_CAB = PatternFill("solid", fgColor="D9E1F2")
FUNDO_PARAM = PatternFill("solid", fgColor="FFFF00")
FUNDO_INCOMPLETO = PatternFill("solid", fgColor="FCE4D6")   # igual ao modelo (ano com menos de 12 meses)
FUNDO_PREENCHIDO = PatternFill("solid", fgColor="F8CBAD")
CORES_POSTO = ["DDEBF7", "E2EFDA", "EDE2F6", "FFF2CC", "F2DDE6", "E3E8EE"]
FINO = Side(style="thin", color="BFBFBF")
BORDA = Border(left=FINO, right=FINO, top=FINO, bottom=FINO)
CAB_ALIN = Alignment(horizontal="center", vertical="center", wrap_text=True)
ESQ = Alignment(horizontal="left", vertical="center")

NOMES_MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro",
               "Outubro", "Novembro", "Dezembro"]
ABREV = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]


def _classe(t: float) -> str:
    """Mesma regra da coluna 'Classe de intensidade' do modelo."""
    return ("Extremamente úmido" if t > 4 else "Muito úmido" if t >= 2 else "Úmido" if t >= 0 else
            "Seco" if t >= -2 else "Muito seco" if t >= -4 else "Extremamente seco")


def _codigo_nome(nome: str) -> tuple:
    """'Arcoverde (INMET) (16)' -> (16, 'Arcoverde (INMET)')."""
    m = re.search(r"^(.*?)\s*\((\d+)\)\s*$", str(nome))
    if m:
        return int(m.group(2)), m.group(1).strip()
    return "", str(nome)


class _Escritor:
    """Escreve células e guarda o resultado de cada fórmula (gravado depois no XML)."""

    def __init__(self):
        self.cache: dict[str, dict] = {}

    def val(self, ws, lin, col, v, fonte=NORMAL, fmt=None, fundo=None, alin=None, borda=True):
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
        if resultado is None or (isinstance(resultado, float) and resultado != resultado):
            resultado = ""
        self.cache.setdefault(ws.title, {})[c.coordinate] = resultado
        return c


def _cab(ws, linha, textos, col0=1, altura=42):
    for i, t in enumerate(textos):
        c = ws.cell(linha, col0 + i, t)
        c.font, c.fill, c.border, c.alignment = NEGRITO, FUNDO_CAB, BORDA, CAB_ALIN
    ws.row_dimensions[linha].height = altura


def _larguras(ws, larguras: dict):
    for col, w in larguras.items():
        ws.column_dimensions[col].width = w


# =================================================================================================
def gerar_planilha(r: ResultadoAnalise, destino: str | Path, incluir_graficos: bool = True) -> Path:
    destino = Path(destino)
    E = _Escritor()
    wb = Workbook()

    tab = r.tabela
    anos = [int(a) for a in tab.index]
    n = len(anos)
    vals = np.array([[np.nan if v != v else round(float(v), 1) for v in tab.loc[a, MESES]] for a in tab.index])
    meses_min = int(r.opcoes.meses_minimos)
    info = r.info_composicao or {}
    principal_modo = info.get("modo") == "principal"
    complementares = list((info.get("preenchidos") or {}).keys())
    cor_posto = {k: PatternFill("solid", fgColor=CORES_POSTO[i % len(CORES_POSTO)]) for i, k in enumerate(complementares)}

    # identificação do posto (colunas Código e Posto)
    if principal_modo or len(r.postos) == 1:
        cod, nome_posto = _codigo_nome(info.get("principal") or r.postos[0])
    else:
        cods = [str(_codigo_nome(p)[0]) for p in r.postos]
        cod, nome_posto = "+".join(c for c in cods if c), f"Média dos postos de {r.nome}"
    rotulo = f"{nome_posto} (código {cod})" if cod != "" else nome_posto

    # ------------------------------------------------------------------ valores (iguais às fórmulas)
    P = (~np.isnan(vals)).sum(axis=1)
    Q = [round(float(np.nansum(vals[i])), 6) if P[i] > 0 else "" for i in range(n)]
    R = [float(np.nanmean(vals[i])) if (P[i] > 0 and P[i] >= meses_min) else "" for i in range(n)]
    Rn = [x for x in R if x != ""]
    N = len(Rn)
    k = min(10, N // 2) or 1                       # 10 anos extremos (modelo); menos se a série for curta
    media = float(np.mean(Rn)) if Rn else 0.0
    Mbar = float(np.mean(sorted(Rn, reverse=True)[:k])) if Rn else 0.0
    Xbar = float(np.mean(sorted(Rn)[:k])) if Rn else 0.0

    def iac(x):
        if x >= media:
            return 3 * (x - media) / (Mbar - media) if Mbar != media else 0.0
        return -3 * (x - media) / (Xbar - media) if Xbar != media else 0.0

    T = [iac(x) if x != "" else "" for x in R]

    # ================================================================== IAC-anual
    wi = wb.active
    wi.title = "IAC-anual"
    wi["A1"] = f"Índice de Anomalia de Chuva (IAC) — {rotulo}"
    wi["A1"].font = TITULO
    _cab(wi, 2, ["Código", "Posto", "Ano"] + NOMES_MESES +
         ["Meses com dado", "SOMA", "Média - de jan a dez", "Anomalia = Média JAN a DEZ - Média Total", "IAC",
          "Classe de intensidade"])
    L0, LF = 3, 2 + n
    RR = f"$R${L0}:$R${LF}"
    for i, ano in enumerate(anos):
        lin = L0 + i
        E.val(wi, lin, 1, cod if cod != "" else None, AZUL)
        E.val(wi, lin, 2, nome_posto, AZUL)
        E.val(wi, lin, 3, ano, AZUL, "0")
        for j, m in enumerate(MESES):
            v = vals[i, j]
            o = r.origem.loc[ano, m] if r.origem is not None and ano in r.origem.index else ""
            emprestado = isinstance(o, str) and o in cor_posto
            c = E.val(wi, lin, 4 + j, None if v != v else float(v), Font(name=F, size=10, color="0000FF",
                                                                         italic=emprestado), "0.0")
            if emprestado:
                c.fill = cor_posto[o]
                c.comment = Comment(f"Valor do posto {o}", "IAC")
            elif r.opcoes.preencher_falhas and ano in r.tabela_original.index and \
                    r.tabela_original.loc[ano, m] != r.tabela_original.loc[ano, m] and v == v:
                c.fill = FUNDO_PREENCHIDO
                c.comment = Comment("Falha preenchida com a média do mês", "IAC")
        E.fx(wi, lin, 16, f"=COUNT(D{lin}:O{lin})", int(P[i]), NORMAL, "0")
        E.fx(wi, lin, 17, f'=IF(P{lin}=0,"",SUM(D{lin}:O{lin}))', Q[i], NORMAL, "0.0")
        E.fx(wi, lin, 18, f'=IF(OR(P{lin}=0,P{lin}<$X$3),"",AVERAGE(D{lin}:O{lin}))', R[i], NORMAL, "0.0")
        E.fx(wi, lin, 19, f'=IF(R{lin}="","",R{lin}-$X$5)', (R[i] - media) if R[i] != "" else "", NORMAL, "0.0")
        E.fx(wi, lin, 20, f'=IF(R{lin}="","",IF(R{lin}>=$X$5,3*(R{lin}-$X$5)/($X$6-$X$5),'
                          f'-3*(R{lin}-$X$5)/($X$7-$X$5)))', T[i], NORMAL, "0.00")
        E.fx(wi, lin, 21, f'=IF(T{lin}="","",IF(T{lin}>4,"Extremamente úmido",IF(T{lin}>=2,"Muito úmido",'
                          f'IF(T{lin}>=0,"Úmido",IF(T{lin}>=-2,"Seco",IF(T{lin}>=-4,"Muito seco",'
                          f'"Extremamente seco"))))))', _classe(T[i]) if T[i] != "" else "", NORMAL)
        # série ordenada (Posição | Crescente | Decrescente)
        pos = i + 1
        E.val(wi, lin, 26, pos, NORMAL, "0")
        cres, decr = sorted(Rn), sorted(Rn, reverse=True)
        E.fx(wi, lin, 27, f'=IF(Z{lin}>$X$4,"",SMALL({RR},Z{lin}))', cres[pos - 1] if pos <= N else "", NORMAL, "0.0")
        E.fx(wi, lin, 28, f'=IF(Z{lin}>$X$4,"",LARGE({RR},Z{lin}))', decr[pos - 1] if pos <= N else "", NORMAL, "0.0")
    wi.conditional_formatting.add(f"A{L0}:U{LF}", FormulaRule(formula=[f"$P{L0}<12"], fill=FUNDO_INCOMPLETO))

    # parâmetros do IAC
    for col, t in ((23, "Parâmetros do IAC"), (24, "Valor"), (26, "Posição"), (27, "Crescente"), (28, "Decrescente")):
        c = wi.cell(2, col, t)
        c.font, c.fill, c.border = NEGRITO, FUNDO_CAB, BORDA
    lista = ",".join(str(x) for x in range(1, k + 1))
    params = [
        (3, "Mínimo de meses com dado para o ano entrar no cálculo", meses_min, None, "0"),
        (4, "Anos usados no cálculo (N)", f"=COUNT({RR})", N, "0"),
        (5, "Média Total (N̄) — média das médias anuais", f"=AVERAGE({RR})", media, "0.0"),
        (6, f"M̄ — média dos {k} maiores", f"=SUMPRODUCT(LARGE({RR},{{{lista}}}))/{k}", Mbar, "0.0"),
        (7, f"X̄ — média dos {k} menores", f"=SUMPRODUCT(SMALL({RR},{{{lista}}}))/{k}", Xbar, "0.0"),
        (8, "Primeiro ano", f"=MIN(C{L0}:C{LF})", anos[0], "0"),
        (9, "Último ano", f"=MAX(C{L0}:C{LF})", anos[-1], "0"),
        (10, "Anos com os 12 meses", f"=COUNTIF(P{L0}:P{LF},12)", int((P == 12).sum()), "0"),
        (11, "Atende 30 anos (OMM)?", '=IF(X4>=30,"SIM","NÃO")', "SIM" if N >= 30 else "NÃO", "General"),
    ]
    for lin, rot, f, res, fmt in params:
        E.val(wi, lin, 23, rot)
        if res is None:
            E.val(wi, lin, 24, f, AZUL, fmt, FUNDO_PARAM)
        else:
            E.fx(wi, lin, 24, f, res, NORMAL, fmt)
    wi["X3"].comment = Comment("Anos com menos meses com dado que este número ficam fora do IAC. "
                               "Com 12, só entram anos completos.", "IAC")
    # totais no pé da tabela
    E.val(wi, LF + 2, 16, "TOTAL", NEGRITO)
    E.fx(wi, LF + 2, 17, f"=SUM(Q{L0}:Q{LF})", sum(x for x in Q if x != ""), NEGRITO, "0.0")
    E.val(wi, LF + 4, 16, "Média Total", NEGRITO)
    E.fx(wi, LF + 4, 18, "=$X$5", media, NEGRITO, "0.0")
    wi.freeze_panes = "D3"
    _larguras(wi, {"A": 8, "B": 24, "C": 7, **{get_column_letter(c): 9 for c in range(4, 16)}, "P": 9, "Q": 9,
                   "R": 11, "S": 14, "T": 8, "U": 18, "V": 3, "W": 46, "X": 10, "Y": 3, "Z": 8, "AA": 10, "AB": 11})

    # ================================================================== Dados do Posto
    wd = wb.create_sheet("Dados do Posto")
    _cab(wd, 1, ["Código", "Posto", "Ano"] + NOMES_MESES + ["Total anual"], col0=2)
    for i in range(n):
        lin, src = 2 + i, L0 + i
        E.fx(wd, lin, 2, f"='IAC-anual'!A{src}", cod, VERDE, "0")
        E.fx(wd, lin, 3, f"='IAC-anual'!B{src}", nome_posto, VERDE)
        E.fx(wd, lin, 4, f"='IAC-anual'!C{src}", anos[i], VERDE, "0")
        for j in range(12):
            col = get_column_letter(4 + j)
            v = vals[i, j]
            E.fx(wd, lin, 5 + j, f"=IF('IAC-anual'!{col}{src}=\"\",\"\",'IAC-anual'!{col}{src})",
                 "" if v != v else float(v), VERDE, "0.0")
        E.fx(wd, lin, 17, f"='IAC-anual'!Q{src}", Q[i], VERDE, "0.0")
    DL, DF = 2, 1 + n
    for col, t in ((19, "Década"), (20, "Análise decadal — média do total anual (mm)"), (21, "Anos com dado na década")):
        c = wd.cell(1, col, t)
        c.font, c.fill, c.border, c.alignment = NEGRITO, FUNDO_CAB, BORDA, CAB_ALIN
    dec0, dec1 = anos[0] // 10 * 10, anos[-1] // 10 * 10
    for kk, d in enumerate(range(dec0, dec1 + 1, 10)):
        lin = 2 + kk
        E.val(wd, lin, 19, f"{d}-{d + 9}")
        sel = [Q[i] for i in range(n) if d <= anos[i] <= d + 9 and Q[i] != ""]
        E.fx(wd, lin, 20, f'=IFERROR(AVERAGEIFS($Q${DL}:$Q${DF},$D${DL}:$D${DF},">="&{d},$D${DL}:$D${DF},"<="&{d + 9}),"")',
             float(np.mean(sel)) if sel else "", NORMAL, "0.0")
        E.fx(wd, lin, 21, f'=COUNTIFS($D${DL}:$D${DF},">="&{d},$D${DL}:$D${DF},"<="&{d + 9},$Q${DL}:$Q${DF},">=0")',
             len(sel), NORMAL, "0")
    wd.freeze_panes = "E2"
    _larguras(wd, {"A": 3, "B": 9, "C": 24, "D": 7, **{get_column_letter(c): 9 for c in range(5, 18)},
                   "R": 3, "S": 11, "T": 20, "U": 12})

    # ================================================================== Gráfico IAC
    wg = wb.create_sheet("Gráfico IAC")
    ch = BarChart()
    ch.type, ch.grouping, ch.gapWidth = "col", "clustered", 150
    ch.title = f"IAC anual — {nome_posto}"
    ch.y_axis.title, ch.x_axis.title = "IAC", "Ano"
    ch.add_data(Reference(wi, min_col=20, min_row=L0, max_row=LF), titles_from_data=False)
    ch.set_categories(Reference(wi, min_col=3, min_row=L0, max_row=LF))
    ch.series[0].invertIfNegative = True
    ch.legend = None
    ch.roundedCorners = False
    ch.x_axis.delete = ch.y_axis.delete = False
    ch.title.overlay = ch.x_axis.title.overlay = ch.y_axis.title.overlay = False
    ch.x_axis.tickLblPos = "low"        # anos embaixo do gráfico, sem cruzar as barras negativas
    ch.y_axis.number_format = "0.0"
    ch.width, ch.height = 26, 12
    wg.add_chart(ch, "B2")

    # ================================================================== Classes
    wk = wb.create_sheet("Classes")
    wk["A1"] = "Frequência das classes do IAC"
    wk["A1"].font = TITULO
    _cab(wk, 3, ["Classe", "Faixa do IAC", "Nº de anos", "% dos anos"], altura=20)
    faixas = ["IAC > 4", "2 ≤ IAC ≤ 4", "0 ≤ IAC < 2", "−2 ≤ IAC < 0", "−4 ≤ IAC < −2", "IAC < −4"]
    classes_py = [_classe(t) for t in T if t != ""]
    tot_cl = len(classes_py)
    for kk, ((_, _, nome, cor), fx) in enumerate(zip(CLASSES_IAC, faixas)):
        lin = 4 + kk
        E.val(wk, lin, 1, nome, Font(name=F, size=10, bold=True,
                                     color="FFFFFF" if nome.startswith(("Extrem", "Muito")) else "000000"),
              fundo=PatternFill("solid", fgColor=cor.strip("#")))
        E.val(wk, lin, 2, fx)
        q = classes_py.count(nome)
        E.fx(wk, lin, 3, f"=COUNTIF('IAC-anual'!$U${L0}:$U${LF},A{lin})", q, NORMAL, "0")
        E.fx(wk, lin, 4, f"=IF(SUM($C$4:$C$9)=0,0,C{lin}/SUM($C$4:$C$9))", (q / tot_cl) if tot_cl else 0, NORMAL, "0.0%")
    E.val(wk, 10, 1, "Total", NEGRITO)
    E.val(wk, 10, 2, None)
    E.fx(wk, 10, 3, "=SUM(C4:C9)", tot_cl, NEGRITO, "0")
    E.fx(wk, 10, 4, "=SUM(D4:D9)", 1 if tot_cl else 0, NEGRITO, "0.0%")
    umidos = sum(1 for t in T if t != "" and t >= 0)
    E.val(wk, 12, 1, "Anos úmidos (IAC ≥ 0)")
    E.fx(wk, 12, 3, f"=COUNTIF('IAC-anual'!$T${L0}:$T${LF},\">=0\")", umidos, NORMAL, "0")
    E.val(wk, 13, 1, "Anos secos (IAC < 0)")
    E.fx(wk, 13, 3, f"=COUNTIF('IAC-anual'!$T${L0}:$T${LF},\"<0\")", tot_cl - umidos, NORMAL, "0")
    _larguras(wk, {"A": 22, "B": 16, "C": 12, "D": 12})

    # ================================================================== Estatísticas
    we = wb.create_sheet("Estatísticas")
    we["A1"] = "Estatística da precipitação"
    we["A1"].font = TITULO
    we["A2"] = "Total anual só dos anos com os 12 meses (coluna C). A climatologia usa todos os meses com dado."
    we["A2"].font = PEQ
    _cab(we, 4, ["Ano", "Meses com dado", "Total anual dos anos completos (mm)"], altura=30)
    for i in range(n):
        lin, src = 5 + i, L0 + i
        E.fx(we, lin, 1, f"='IAC-anual'!C{src}", anos[i], VERDE, "0")
        E.fx(we, lin, 2, f"='IAC-anual'!P{src}", int(P[i]), VERDE, "0")
        E.fx(we, lin, 3, f"=IF('IAC-anual'!P{src}=12,'IAC-anual'!Q{src},\"\")", Q[i] if P[i] == 12 else "", NORMAL, "0.0")
    RC = f"$C$5:$C${4 + n}"
    a = np.array([Q[i] for i in range(n) if P[i] == 12], dtype=float)
    from scipy import stats as sp
    dp = float(a.std(ddof=1)) if len(a) > 1 else ""
    est = [
        ("Nº de anos completos", f"=COUNT({RC})", len(a), "0"),
        ("Média (mm)", f"=IFERROR(AVERAGE({RC}),\"\")", a.mean() if len(a) else "", "0.0"),
        ("Mediana (mm)", f"=IFERROR(MEDIAN({RC}),\"\")", float(np.median(a)) if len(a) else "", "0.0"),
        ("Desvio padrão (mm)", f"=IFERROR(STDEV({RC}),\"\")", dp, "0.0"),
        ("Coeficiente de variação", "=IFERROR(G8/G6,\"\")", (dp / a.mean()) if len(a) > 1 and a.mean() else "", "0.0%"),
        ("Mínimo (mm)", f"=IFERROR(MIN({RC}),\"\")", a.min() if len(a) else "", "0.0"),
        ("Máximo (mm)", f"=IFERROR(MAX({RC}),\"\")", a.max() if len(a) else "", "0.0"),
        ("1º quartil (mm)", f"=IFERROR(QUARTILE({RC},1),\"\")", float(np.percentile(a, 25)) if len(a) else "", "0.0"),
        ("3º quartil (mm)", f"=IFERROR(QUARTILE({RC},3),\"\")", float(np.percentile(a, 75)) if len(a) else "", "0.0"),
        ("Assimetria", f"=IFERROR(SKEW({RC}),\"\")", float(sp.skew(a, bias=False)) if len(a) > 2 else "", "0.000"),
        ("Curtose", f"=IFERROR(KURT({RC}),\"\")", float(sp.kurtosis(a, bias=False)) if len(a) > 3 else "", "0.000"),
    ]
    _cab(we, 4, ["Estatística (total anual)", "Valor"], col0=6, altura=30)
    for kk, (rot, f, res, fmt) in enumerate(est):
        E.val(we, 5 + kk, 6, rot)
        E.fx(we, 5 + kk, 7, f, res, NORMAL, fmt)
    _cab(we, 4, ["Mês", "Média (mm)", "Mediana (mm)", "Desvio (mm)", "Mínimo (mm)", "Máximo (mm)", "% do ano"],
         col0=9, altura=30)
    medias_m = []
    for j in range(12):
        lin = 5 + j
        col = get_column_letter(4 + j)
        Rm = f"'IAC-anual'!{col}${L0}:{col}${LF}"
        v = vals[:, j][~np.isnan(vals[:, j])]
        E.val(we, lin, 9, NOMES_MESES[j], NEGRITO)
        res = [v.mean() if len(v) else "", float(np.median(v)) if len(v) else "",
               v.std(ddof=1) if len(v) > 1 else "", v.min() if len(v) else "", v.max() if len(v) else ""]
        for kk, (f, rr) in enumerate(zip([f"AVERAGE({Rm})", f"MEDIAN({Rm})", f"STDEV({Rm})", f"MIN({Rm})",
                                          f"MAX({Rm})"], res)):
            E.fx(we, lin, 10 + kk, f"=IFERROR({f},\"\")", rr, NORMAL, "0.0")
        medias_m.append(float(v.mean()) if len(v) else 0.0)
    soma = sum(medias_m)
    for j in range(12):
        lin = 5 + j
        E.fx(we, lin, 15, f"=IFERROR(J{lin}/SUM($J$5:$J$16),\"\")", (medias_m[j] / soma) if soma else "", NORMAL, "0.0%")
    we.freeze_panes = "A5"
    _larguras(we, {"A": 7, "B": 9, "C": 16, "D": 3, "E": 3, "F": 26, "G": 10, "H": 3, "I": 11,
                   **{get_column_letter(c): 11 for c in range(10, 16)}})

    # ================================================================== Testes
    wt = wb.create_sheet("Testes")
    wt["A1"] = "Testes de tendência e de ponto de mudança (precipitação anual)"
    wt["A1"].font = TITULO
    wt["A2"] = "Valores calculados pelo App/Site IAC (Python/SciPy) sobre os anos do IAC. Nível de significância: 5%."
    wt["A2"].font = PEQ
    _cab(wt, 4, ["Teste", "Variável", "Parâmetro", "Valor"], altura=20)
    for kk, row in enumerate(r.testes.itertuples(index=False)):
        for j, v in enumerate(row):
            if isinstance(v, (np.floating, np.integer)):
                v = v.item()
            c = E.val(wt, 5 + kk, 1 + j, v)
            if isinstance(v, float):
                c.number_format = "0.0000" if abs(v) < 10 else "#,##0.00"
    _larguras(wt, {"A": 16, "B": 20, "C": 30, "D": 40})

    # ================================================================== Postos (dados originais)
    if r.por_posto and (len(r.por_posto) > 1 or principal_modo):
        wp = wb.create_sheet("Postos")
        wp["A1"] = "Dados originais de cada posto usado (mm)"
        wp["A1"].font = TITULO
        lin = 3
        for nome, t in r.por_posto.items():
            papel = ("posto principal" if principal_modo and nome == info.get("principal") else
                     "complementar" if nome in complementares else "entra na média")
            c = wp.cell(lin, 1, f"{nome} — {papel}")
            c.font = NEGRITO
            if nome in cor_posto:
                c.fill = cor_posto[nome]
            _cab(wp, lin + 1, ["Ano"] + NOMES_MESES + ["Meses com dado", "SOMA"], altura=30)
            lin += 2
            for ano, linha in t.iterrows():
                E.val(wp, lin, 1, int(ano), AZUL, "0")
                for j, m in enumerate(MESES):
                    v = linha[m]
                    E.val(wp, lin, 2 + j, None if v != v else round(float(v), 1), AZUL, "0.0")
                q = int(linha.notna().sum())
                E.fx(wp, lin, 14, f"=COUNT(B{lin}:M{lin})", q, NORMAL, "0")
                E.fx(wp, lin, 15, f'=IF(N{lin}=0,"",SUM(B{lin}:M{lin}))', round(float(linha.sum()), 6) if q else "",
                     NORMAL, "0.0")
                lin += 1
            lin += 2
        _larguras(wp, {"A": 7, **{get_column_letter(c): 9 for c in range(2, 16)}})

    # ================================================================== Leia-me
    wl = wb.create_sheet("Leia-me")
    wl["A1"] = f"Estudo de IAC — {r.nome}"
    wl["A1"].font = TITULO
    if principal_modo and complementares:
        comp_txt = (f"Posto principal {info.get('principal')}; falhas completadas por "
                    + "; ".join(f"{kk} ({info['preenchidos'][kk]} meses"
                                + (f", × {info['fatores'][kk][0]:.3f} pela razão das médias"
                                   if r.composicao.ajuste_razao and info['fatores'][kk][1] >= 5 else "") + ")"
                                for kk in complementares)
                    + (" — mês a mês" if r.composicao.preenchimento == "mes" else " — ano inteiro"))
    elif len(r.postos) > 1:
        comp_txt = "Média mês a mês dos postos: " + "; ".join(r.postos)
    else:
        comp_txt = f"Posto {r.postos[0]}"
    linhas = [
        ("Localidade", r.nome),
        ("Série", comp_txt),
        ("Período", f"{anos[0]}–{anos[-1]}"),
        ("Fonte dos dados", "APAC — Agência Pernambucana de Águas e Clima, monitoramento pluviométrico"),
        ("Gerado em", datetime.now().strftime("%d/%m/%Y %H:%M")),
        ("", ""),
        ("Método", "IAC de Rooy (1965) sobre a média dos meses com dado no ano (coluna R). Anomalia positiva: "
                   "IAC = 3·(N − N̄)/(M̄ − N̄); negativa: IAC = −3·(N − N̄)/(X̄ − N̄). N̄ = média total; M̄ e X̄ = "
                   "médias dos 10 maiores e 10 menores valores."),
        ("Mínimo de meses", f"Célula amarela X3 da aba IAC-anual (está em {meses_min}). Com 12 meses a média do ano "
                            "equivale ao total anual; com menos, um ano incompleto entra pela média dos meses que tem."),
        ("“-” da APAC", "Na APAC, “-” significa nenhum dia de chuva no mês (0 mm), não falta de dado."
                        + (" Em meses que normalmente chovem (mediana ≥ 30 mm) e o “-” é raro, ele foi tratado como "
                           "falha (célula vazia)." if r.opcoes.zeros_chuvosos_falha else "")),
        ("Cores", "Números azuis = dados de entrada; linha laranja-clara = ano com menos de 12 meses; amarelo = "
                  "parâmetro; células coloridas em itálico = valor emprestado de outro posto (ver comentário)."),
    ]
    for i, (a_, b_) in enumerate(linhas, start=3):
        wl.cell(i, 1, a_).font = NEGRITO
        c = wl.cell(i, 2, b_)
        c.font, c.alignment = NORMAL, Alignment(wrap_text=True, vertical="top")
        if len(str(b_)) > 100:
            wl.row_dimensions[i].height = 14 * (len(str(b_)) // 100 + 1)
    _larguras(wl, {"A": 20, "B": 110})

    for w in wb.worksheets:
        w.page_setup.orientation = "landscape"
        w.page_setup.fitToWidth, w.page_setup.fitToHeight = 1, 0
        w.sheet_properties.pageSetUpPr.fitToPage = True
    wb.active = 0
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
