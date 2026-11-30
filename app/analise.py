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


def analisar(nome: str, series: dict[str, pd.DataFrame], op: c.OpcoesSerie) -> ResultadoAnalise:
    tab_orig = c.combinar_postos(series)
    if tab_orig.empty:
        raise ValueError("Não há dados de chuva para esta seleção. Faça a coleta primeiro.")
    tab, anual = c.preparar_serie(tab_orig, op)
    original_filtrada, _ = c.preparar_serie(tab_orig, c.OpcoesSerie(op.ano_ini, op.ano_fim, op.meses_minimos, False))
    iac, params = c.calcular_iac(anual)
    validos = iac.dropna(subset=["IAC"])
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
    )
