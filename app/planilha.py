"""Gera a planilha Excel do estudo, com FÓRMULAS (tudo recalcula se um valor for corrigido)."""
from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as XLImage
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import graficos
from .analise import ResultadoAnalise
from .calculos import CLASSES_IAC, MESES

F = "Arial"
AZUL_ENTRADA = Font(name=F, color="0000FF")
NORMAL = Font(name=F)
NEGRITO = Font(name=F, bold=True)
TITULO = Font(name=F, bold=True, size=14, color="1F3A5F")
CAB = Font(name=F, bold=True, color="FFFFFF")
FUNDO_CAB = PatternFill("solid", fgColor="1F4E79")
FUNDO_PARAM = PatternFill("solid", fgColor="FFFF00")
FUNDO_PREENCHIDO = PatternFill("solid", fgColor="FCE4D6")
FUNDO_ZEBRA = PatternFill("solid", fgColor="F3F6FA")
FINO = Side(style="thin", color="BFC7D5")
BORDA = Border(left=FINO, right=FINO, top=FINO, bottom=FINO)
CENTRO = Alignment(horizontal="center", vertical="center")


def _cab(ws, linha, textos, col0=1):
    for i, t in enumerate(textos):
        c = ws.cell(linha, col0 + i, t)
        c.font, c.fill, c.alignment, c.border = CAB, FUNDO_CAB, Alignment(horizontal="center", vertical="center", wrap_text=True), BORDA


def _larguras(ws, larguras: dict):
    for col, w in larguras.items():
        ws.column_dimensions[col].width = w


def gerar_planilha(r: ResultadoAnalise, destino: str | Path, incluir_graficos: bool = True) -> Path:
    destino = Path(destino)
    wb = Workbook()

    # ------------------------------------------------------------------ Leia-me
    ws = wb.active
    ws.title = "Leia-me"
    ws["A1"] = f"Estudo de IAC — {r.nome}"
    ws["A1"].font = TITULO
    info = [
        ("Localidade", r.nome),
        ("Posto(s) APAC", "; ".join(r.postos)),
        ("Período analisado", f"{r.params['ano_ini']}–{r.params['ano_fim']}"),
        ("Anos completos", r.params["n_anos"]),
        ("Fonte dos dados", "APAC — Agência Pernambucana de Águas e Clima, Monitoramento Pluviométrico (histórico)"),
        ("Gerado em", datetime.now().strftime("%d/%m/%Y %H:%M")),
        ("Falhas preenchidas com a média do mês?", "Sim (células em laranja claro)" if r.opcoes.preencher_falhas else "Não"),
    ]
    for i, (k, v) in enumerate(info, start=3):
        ws.cell(i, 1, k).font = NEGRITO
        ws.cell(i, 2, v).font = NORMAL
    l = len(info) + 4
    ws.cell(l, 1, "Como ler esta planilha").font = NEGRITO
    textos = [
        "• Aba 'Dados mensais': chuva mensal (mm) baixada da APAC. Números em AZUL são dados de entrada — pode corrigir; o resto recalcula sozinho.",
        "• Aba 'IAC': total anual, anomalia e IAC de cada ano. Células AMARELAS são parâmetros (nº de anos extremos, meses mínimos).",
        "• IAC de Rooy (1965): anomalia positiva IAC = 3·(N − N̄)/(M̄ − N̄); anomalia negativa IAC = −3·(N − N̄)/(X̄ − N̄).",
        "   N = precipitação anual; N̄ = média da série; M̄ = média dos 10 maiores totais; X̄ = média dos 10 menores totais.",
        "• Classificação (Freitas, 2005; Araújo et al., 2009): ≥ 4 extremamente úmido; 2 a 4 muito úmido; 0 a 2 úmido; 0 a −2 seco; −2 a −4 muito seco; ≤ −4 extremamente seco.",
        "• Anos com menos meses que o mínimo ficam sem total anual e não entram no IAC.",
        "• Aba 'Testes': Mann-Kendall, declividade de Sen e Pettitt calculados pelo App IAC (valores fixos).",
    ]
    for i, t in enumerate(textos, start=l + 1):
        ws.cell(i, 1, t).font = NORMAL
    _larguras(ws, {"A": 38, "B": 90})

    # ------------------------------------------------------------------ Dados mensais
    wd = wb.create_sheet("Dados mensais")
    wd["A1"] = f"Precipitação mensal (mm) — {r.nome}"
    wd["A1"].font = TITULO
    _cab(wd, 3, ["Ano"] + MESES + ["Total anual (mm)", "Meses com dado", "Ano completo?"])
    tab, orig = r.tabela, r.tabela_original
    p0 = 4
    n = len(tab)
    pf = p0 + n - 1
    for i, (ano, linha) in enumerate(tab.iterrows()):
        lin = p0 + i
        c = wd.cell(lin, 1, int(ano))
        c.font, c.alignment, c.border = NEGRITO, CENTRO, BORDA
        for j, m in enumerate(MESES):
            v = linha[m]
            cel = wd.cell(lin, 2 + j, None if v != v else round(float(v), 1))
            cel.font, cel.border, cel.number_format = AZUL_ENTRADA, BORDA, "0.0"
            if r.opcoes.preencher_falhas and orig.loc[ano, m] != orig.loc[ano, m] and v == v:
                cel.fill = FUNDO_PREENCHIDO
                cel.comment = Comment("Falha preenchida com a média do mês", "App IAC")
            elif i % 2:
                cel.fill = FUNDO_ZEBRA
        wd.cell(lin, 14, f"=IF(COUNT(B{lin}:M{lin})>=IAC!$I$8,SUM(B{lin}:M{lin}),\"\")").number_format = "#,##0.0"
        wd.cell(lin, 15, f"=COUNT(B{lin}:M{lin})")
        wd.cell(lin, 16, f"=IF(N{lin}=\"\",\"Não\",\"Sim\")")
        for col in (14, 15, 16):
            wd.cell(lin, col).font, wd.cell(lin, col).border, wd.cell(lin, col).alignment = NORMAL, BORDA, CENTRO
    # linha de médias
    lm = pf + 1
    wd.cell(lm, 1, "Média").font = NEGRITO
    for j in range(13):
        col = get_column_letter(2 + j)
        c = wd.cell(lm, 2 + j, f"=IFERROR(AVERAGE({col}{p0}:{col}{pf}),\"\")")
        c.font, c.number_format, c.border = NEGRITO, "0.0", BORDA
    wd.freeze_panes = "B4"
    _larguras(wd, {"A": 8, **{get_column_letter(c): 8.5 for c in range(2, 14)}, "N": 15, "O": 10, "P": 11})

    # ------------------------------------------------------------------ IAC
    wi = wb.create_sheet("IAC")
    wi["A1"] = f"Índice de Anomalia de Chuva — {r.nome}"
    wi["A1"].font = TITULO
    _cab(wi, 3, ["Ano", "Precipitação anual (mm)", "Anomalia (mm)", "IAC", "Classe"])
    i0 = 4
    i_f = i0 + n - 1
    rng = f"$B${i0}:$B${i_f}"
    for i in range(n):
        lin, ld = i0 + i, p0 + i
        wi.cell(lin, 1, f"='Dados mensais'!A{ld}").font = Font(name=F, color="008000")
        wi.cell(lin, 2, f"='Dados mensais'!N{ld}").font = Font(name=F, color="008000")
        wi.cell(lin, 3, f"=IF(B{lin}=\"\",\"\",B{lin}-$I$4)")
        wi.cell(lin, 4, f"=IF(B{lin}=\"\",\"\",IF(B{lin}>=$I$4,3*(B{lin}-$I$4)/($I$5-$I$4),-3*(B{lin}-$I$4)/($I$6-$I$4)))")
        wi.cell(lin, 5, f"=IF(D{lin}=\"\",\"Ano incompleto\",IF(D{lin}>=4,\"Extremamente úmido\",IF(D{lin}>=2,\"Muito úmido\","
                        f"IF(D{lin}>=0,\"Úmido\",IF(D{lin}>-2,\"Seco\",IF(D{lin}>-4,\"Muito seco\",\"Extremamente seco\"))))))")
        for col, fmt in ((1, "0"), (2, "#,##0.0"), (3, "#,##0.0;-#,##0.0"), (4, "0.00;-0.00"), (5, "@")):
            cel = wi.cell(lin, col)
            cel.number_format, cel.border = fmt, BORDA
            if col > 2:
                cel.font = NORMAL
            cel.alignment = CENTRO
    # cores por classe
    for lo, hi, nome, cor in CLASSES_IAC:
        wi.conditional_formatting.add(
            f"E{i0}:E{i_f}", CellIsRule(operator="equal", formula=[f'"{nome}"'],
                                        fill=PatternFill("solid", fgColor=cor.strip("#")),
                                        font=Font(name=F, color="FFFFFF" if nome.startswith(("Extrem", "Muito")) else "000000")))
    # parâmetros
    wi["H3"], wi["I3"] = "Parâmetros", ""
    wi["H3"].font = NEGRITO
    params = [
        (4, "Média da série N̄ (mm)", f"=AVERAGE({rng})", "#,##0.0"),
        (5, "M̄ — média dos maiores (mm)", f"=SUMPRODUCT(LARGE({rng},ROW(INDIRECT(\"1:\"&$I$7))))/$I$7", "#,##0.0"),
        (6, "X̄ — média dos menores (mm)", f"=SUMPRODUCT(SMALL({rng},ROW(INDIRECT(\"1:\"&$I$7))))/$I$7", "#,##0.0"),
        (7, "Nº de anos extremos", int(r.params["n_extremos"]), "0"),
        (8, "Meses mínimos p/ ano completo", int(r.opcoes.meses_minimos), "0"),
        (9, "Anos completos", f"=COUNT({rng})", "0"),
        (10, "Desvio padrão (mm)", f"=STDEV({rng})", "#,##0.0"),
    ]
    for lin, rot, val, fmt in params:
        wi.cell(lin, 8, rot).font = NORMAL
        c = wi.cell(lin, 9, val)
        c.number_format, c.border = fmt, BORDA
        if isinstance(val, int):
            c.font, c.fill = AZUL_ENTRADA, FUNDO_PARAM
        else:
            c.font = NEGRITO
    wi["I7"].comment = Comment("Padrão do método: 10 maiores e 10 menores totais anuais. Pode alterar.", "App IAC")
    wi["I8"].comment = Comment("Anos com menos meses com dado não entram no cálculo.", "App IAC")
    # gráfico nativo do Excel
    ch = BarChart()
    ch.type = "col"
    ch.title = "IAC anual"
    ch.y_axis.title = "IAC"
    ch.x_axis.title = "Ano"
    ch.add_data(Reference(wi, min_col=4, min_row=3, max_row=i_f), titles_from_data=True)
    ch.set_categories(Reference(wi, min_col=1, min_row=i0, max_row=i_f))
    ch.legend = None
    ch.roundedCorners = False
    ch.x_axis.delete = False
    ch.y_axis.delete = False
    ch.title.overlay = False
    ch.height, ch.width = 9, 22
    wi.add_chart(ch, "H13")
    wi.freeze_panes = "A4"
    _larguras(wi, {"A": 8, "B": 14, "C": 13, "D": 9, "E": 20, "F": 3, "G": 3, "H": 32, "I": 13})

    # ------------------------------------------------------------------ Classes
    wc = wb.create_sheet("Classes")
    wc["A1"] = "Frequência das classes do IAC"
    wc["A1"].font = TITULO
    _cab(wc, 3, ["Classe", "Faixa do IAC", "Nº de anos", "% dos anos"])
    faixas = ["IAC ≥ 4", "2 ≤ IAC < 4", "0 ≤ IAC < 2", "−2 < IAC < 0", "−4 < IAC ≤ −2", "IAC ≤ −4"]
    for k, ((lo, hi, nome, cor), fx) in enumerate(zip(CLASSES_IAC, faixas)):
        lin = 4 + k
        a = wc.cell(lin, 1, nome)
        a.fill = PatternFill("solid", fgColor=cor.strip("#"))
        a.font = Font(name=F, bold=True, color="FFFFFF" if nome.startswith(("Extrem", "Muito")) else "000000")
        wc.cell(lin, 2, fx).font = NORMAL
        wc.cell(lin, 3, f"=COUNTIF(IAC!$E${i0}:$E${i_f},A{lin})").font = NORMAL
        c = wc.cell(lin, 4, f"=IF(SUM($C$4:$C$9)=0,0,C{lin}/SUM($C$4:$C$9))")
        c.number_format, c.font = "0.0%", NORMAL
        for col in range(1, 5):
            wc.cell(lin, col).border = BORDA
    wc.cell(10, 1, "Total").font = NEGRITO
    wc.cell(10, 3, "=SUM(C4:C9)").font = NEGRITO
    c = wc.cell(10, 4, "=SUM(D4:D9)")
    c.font, c.number_format = NEGRITO, "0.0%"
    wc.cell(12, 1, "Anos úmidos (IAC ≥ 0)").font = NORMAL
    wc.cell(12, 3, f"=COUNTIF(IAC!$D${i0}:$D${i_f},\">=0\")")
    wc.cell(13, 1, "Anos secos (IAC < 0)").font = NORMAL
    wc.cell(13, 3, f"=COUNTIF(IAC!$D${i0}:$D${i_f},\"<0\")")
    _larguras(wc, {"A": 24, "B": 16, "C": 12, "D": 12})

    # ------------------------------------------------------------------ Estatísticas
    we = wb.create_sheet("Estatísticas")
    we["A1"] = "Estatística descritiva da precipitação anual"
    we["A1"].font = TITULO
    _cab(we, 3, ["Estatística", "Valor"])
    R = f"IAC!$B${i0}:$B${i_f}"
    est = [
        ("Nº de anos", f"=COUNT({R})", "0"),
        ("Média (mm)", f"=AVERAGE({R})", "#,##0.0"),
        ("Mediana (mm)", f"=MEDIAN({R})", "#,##0.0"),
        ("Desvio padrão (mm)", f"=STDEV({R})", "#,##0.0"),
        ("Coeficiente de variação", "=B7/B5", "0.0%"),
        ("Mínimo (mm)", f"=MIN({R})", "#,##0.0"),
        ("Máximo (mm)", f"=MAX({R})", "#,##0.0"),
        ("Amplitude (mm)", "=B10-B9", "#,##0.0"),
        ("1º quartil (mm)", f"=QUARTILE({R},1)", "#,##0.0"),
        ("3º quartil (mm)", f"=QUARTILE({R},3)", "#,##0.0"),
        ("Assimetria", f"=SKEW({R})", "0.000"),
        ("Curtose", f"=KURT({R})", "0.000"),
    ]
    for k, (rot, f, fmt) in enumerate(est):
        lin = 4 + k
        we.cell(lin, 1, rot).font = NORMAL
        c = we.cell(lin, 2, f)
        c.number_format, c.font, c.border = fmt, NORMAL, BORDA
    # climatologia mensal
    _cab(we, 3, ["Mês", "Média (mm)", "Mediana (mm)", "Desvio (mm)", "Mínimo (mm)", "Máximo (mm)", "% do ano"], col0=4)
    for j, m in enumerate(MESES):
        lin = 4 + j
        col = get_column_letter(2 + j)
        Rm = f"'Dados mensais'!{col}${p0}:{col}${pf}"
        we.cell(lin, 4, m).font = NEGRITO
        for k, f in enumerate([f"AVERAGE({Rm})", f"MEDIAN({Rm})", f"STDEV({Rm})", f"MIN({Rm})", f"MAX({Rm})"]):
            c = we.cell(lin, 5 + k, f"=IFERROR({f},\"\")")
            c.number_format, c.font, c.border = "0.0", NORMAL, BORDA
        c = we.cell(lin, 10, f"=IFERROR(E{lin}/SUM($E$4:$E$15),\"\")")
        c.number_format, c.font, c.border = "0.0%", NORMAL, BORDA
    _larguras(we, {"A": 26, "B": 12, "C": 3, "D": 8, "E": 12, "F": 13, "G": 12, "H": 12, "I": 12, "J": 10})

    # ------------------------------------------------------------------ Testes
    wt = wb.create_sheet("Testes")
    wt["A1"] = "Testes de tendência e de ponto de mudança (precipitação anual)"
    wt["A1"].font = TITULO
    wt["A2"] = "Valores calculados pelo App IAC (Python/SciPy) sobre os anos completos. Nível de significância: 5%."
    wt["A2"].font = Font(name=F, italic=True, color="52606D")
    _cab(wt, 4, ["Teste", "Variável", "Parâmetro", "Valor"])
    for k, row in enumerate(r.testes.itertuples(index=False)):
        lin = 5 + k
        for j, v in enumerate(row):
            c = wt.cell(lin, 1 + j, float(v) if hasattr(v, "dtype") or isinstance(v, float) else v)
            c.font, c.border = NORMAL, BORDA
            if isinstance(v, float):
                c.number_format = "0.0000" if abs(v) < 10 else "#,##0.00"
    _larguras(wt, {"A": 16, "B": 20, "C": 30, "D": 38})

    # ------------------------------------------------------------------ IAC mensal (valores)
    wm = wb.create_sheet("IAC mensal")
    wm["A1"] = "IAC mensal (cada mês comparado com a própria série) — valores do App IAC"
    wm["A1"].font = TITULO
    _cab(wm, 3, ["Ano"] + list(r.iac_mensal.columns))
    for i, (ano, linha) in enumerate(r.iac_mensal.iterrows()):
        wm.cell(4 + i, 1, int(ano)).font = NEGRITO
        for j, v in enumerate(linha):
            c = wm.cell(4 + i, 2 + j, None if v != v else round(float(v), 2))
            c.number_format, c.font, c.border = "0.00", NORMAL, BORDA
    from openpyxl.formatting.rule import ColorScaleRule
    wm.conditional_formatting.add(
        f"B4:M{3 + len(r.iac_mensal)}",
        ColorScaleRule(start_type="num", start_value=-4, start_color="A63603",
                       mid_type="num", mid_value=0, mid_color="FFFFFF",
                       end_type="num", end_value=4, end_color="08519C"))
    wm.freeze_panes = "B4"

    # ------------------------------------------------------------------ Gráficos
    if incluir_graficos:
        wg = wb.create_sheet("Gráficos")
        wg["A1"] = f"Gráficos de estudo — {r.nome}"
        wg["A1"].font = TITULO
        tmp = Path(tempfile.mkdtemp(prefix="appiac_"))
        linha = 3
        for titulo, chave in graficos.GRAFICOS:
            fig = graficos.gerar(chave, r)
            png = tmp / f"{chave}.png"
            fig.savefig(png, dpi=90)
            img = XLImage(str(png))
            wg.add_image(img, f"A{linha}")
            linha += int(img.height / 20) + 3

    for w in wb.worksheets:
        w.sheet_view.showGridLines = w.title in ("Dados mensais",)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return destino
