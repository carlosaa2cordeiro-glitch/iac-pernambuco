"""Junta tudo: série mensal -> anual -> IAC -> estatísticas -> testes."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from . import calculos as c


@dataclass
class ResultadoAnalise:
    nome: str
    postos: list[str]
    tabela: pd.DataFrame          # Ano x Jan..Dez (após filtros/preenchimento)
    tabela_original: pd.DataFrame  # sem preenchimento
    anual: pd.DataFrame
    iac: pd.DataFrame
    params: dict
    iac_mensal: pd.DataFrame
    estat: pd.DataFrame
    clima: pd.DataFrame
    classes: pd.DataFrame
    testes: pd.DataFrame
    resumo: str
    opcoes: c.OpcoesSerie = field(default_factory=c.OpcoesSerie)
    composicao: c.Composicao = field(default_factory=c.Composicao)
    origem: pd.DataFrame | None = None      # Ano x mês: "" = posto principal/média, nome = posto que completou
    info_composicao: dict = field(default_factory=dict)
    por_posto: dict = field(default_factory=dict)  # nome -> tabela Ano x mês de cada posto (após regra dos zeros)


def analisar(nome: str, series: dict[str, pd.DataFrame], op: c.OpcoesSerie,
             comp: c.Composicao | None = None) -> ResultadoAnalise:
    comp = comp or c.Composicao()
    tab_orig, origem, info = c.compor_serie(series, comp, op.zeros_chuvosos_falha)
    if tab_orig.empty:
        raise ValueError("Não há dados de chuva para esta seleção. Faça a coleta primeiro.")
    tab, anual = c.preparar_serie(tab_orig, op)
    original_filtrada, _ = c.preparar_serie(tab_orig, c.OpcoesSerie(op.ano_ini, op.ano_fim, op.meses_minimos, False, op.zeros_chuvosos_falha))
    iac, params = c.calcular_iac(anual)
    validos = iac.dropna(subset=["IAC"])
    origem = origem.reindex(tab.index)
    por_posto = {}
    for k, df in series.items():
        if df is not None and not df.empty:
            t = c.tabela_mensal(df)
            t = c.zeros_suspeitos_para_falha(t) if op.zeros_chuvosos_falha else t
            por_posto[k] = t[(t.index >= tab.index.min()) & (t.index <= tab.index.max())]
    testes = c.testes_tendencia(iac)
    return ResultadoAnalise(
        nome=nome,
        postos=list(series.keys()),
        tabela=tab,
        tabela_original=original_filtrada,
        anual=anual,
        iac=iac,
        params=params,
        iac_mensal=c.iac_mensal(tab),
        estat=c.estatisticas(validos["Total"]),
        clima=c.climatologia(tab),
        classes=c.contagem_classes(iac),
        testes=testes,
        resumo=c.resumo_texto(nome, iac, params, testes),
        opcoes=op,
        composicao=comp,
        origem=origem,
        info_composicao=info,
        por_posto=por_posto,
    )
