"""
Atualiza a base de dados do site com o histórico de chuva da APAC.

Uso:
    python coletar_dados.py                 # todos os postos (incremental)
    python coletar_dados.py --postos 52 286 # só alguns postos (códigos da APAC)
    python coletar_dados.py --refazer       # baixa tudo de novo

Gera (na pasta dados/):
    postos.csv           lista de postos com período e nº de anos completos
    chuva_mensal.csv.gz  chuva mensal (mm) de todos os postos: posto;ano;mes;valor
    atualizado.txt       data/hora da última atualização

É incremental: anos que já têm dado não são pedidos de novo (exceto o ano atual).
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.apac import DADOS_DIR, Cache, ColetorAPAC, Posto  # noqa: E402

ARQ_POSTOS = DADOS_DIR / "postos.csv"
ARQ_CHUVA = DADOS_DIR / "chuva_mensal.csv.gz"
ARQ_DATA = DADOS_DIR / "atualizado.txt"
ANO_INICIAL = 1960  # igual à consulta manual no site da APAC; use --desde 1910 para incluir o período antigo


ARQ_LOG = DADOS_DIR / "coleta_log.txt"


def log(msg: str):
    linha = f"[{datetime.now():%d/%m %H:%M:%S}] {msg}"
    print(linha, flush=True)
    try:
        with open(ARQ_LOG, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        pass


def carregar_base_existente(cache: Cache):
    """Recoloca no cache os dados já publicados (para a coleta ser incremental mesmo em máquina nova)."""
    if ARQ_POSTOS.exists():
        p = pd.read_csv(ARQ_POSTOS, dtype=str).fillna("")
        cache.salvar_postos([Posto(r.codigo, r.nome, r.municipio, r.mesorregiao, r.mesorregiao_codigo)
                             for r in p.itertuples()])
    if ARQ_CHUVA.exists():
        c = pd.read_csv(ARQ_CHUVA, dtype={"posto": str})
        for cod, g in c.groupby("posto"):
            cache.salvar_mensal(cod, g[["ano", "mes", "valor"]].assign(dias=-1), "APAC")
            for a, ga in g.groupby("ano"):
                if len(ga) >= 12:
                    cache.marcar_consulta(cod, int(a), "ok")
        log(f"Base existente carregada: {c.posto.nunique()} postos, {len(c)} meses.")


def exportar(cache: Cache):
    postos = cache.postos()
    linhas, partes = [], []
    for p in postos:
        df = cache.mensal(p.codigo)
        df = df.dropna(subset=["valor"])
        if df.empty:
            linhas.append((p.codigo, p.nome, p.municipio, p.mesorregiao, p.mesorregiao_codigo, "", "", 0, 0))
            continue
        cont = df.groupby("ano").size()
        linhas.append((p.codigo, p.nome, p.municipio, p.mesorregiao, p.mesorregiao_codigo,
                       int(df.ano.min()), int(df.ano.max()), int((cont >= 12).sum()), len(df)))
        partes.append(df[["ano", "mes", "valor"]].assign(posto=p.codigo))
    pd.DataFrame(linhas, columns=["codigo", "nome", "municipio", "mesorregiao", "mesorregiao_codigo",
                                  "primeiro_ano", "ultimo_ano", "anos_completos", "meses_com_dado"]
                 ).to_csv(ARQ_POSTOS, index=False)
    chuva = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=["posto", "ano", "mes", "valor"])
    chuva = chuva[["posto", "ano", "mes", "valor"]].sort_values(["posto", "ano", "mes"])
    chuva["valor"] = chuva["valor"].round(1)
    chuva.to_csv(ARQ_CHUVA, index=False, compression="gzip")
    ARQ_DATA.write_text(datetime.now().strftime("%d/%m/%Y %H:%M"), encoding="utf-8")
    log(f"Exportado: {len(postos)} postos, {len(chuva)} meses → {ARQ_CHUVA.name} "
        f"({ARQ_CHUVA.stat().st_size / 1e6:.1f} MB)")


def salvar_enso():
    """Guarda o índice El Niño/La Niña da NOAA (RONI, ou ONI) em dados/enso.csv para o site."""
    try:
        from app.hidromet import baixar_enso
        e = baixar_enso()
        if len(e) > 100:
            e.to_csv(DADOS_DIR / "enso.csv", index=False)
            log(f"Índice ENSO ({e['indice'].iloc[0]}) salvo: {int(e['ano'].min())}–{int(e['ano'].max())}.")
        else:
            log("Não foi possível baixar o índice ENSO da NOAA agora (o site tenta de novo sozinho).")
    except Exception as ex:
        log(f"Índice ENSO não atualizado: {ex}")


def diagnosticar(codigos: list[str]):
    from app.apac import inspecionar_resposta, motivo_vazio, opcoes_visualizacao
    pasta = DADOS_DIR / "diagnostico"
    pasta.mkdir(parents=True, exist_ok=True)
    coletor = ColetorAPAC(Cache(DADOS_DIR / "cache_coleta.sqlite"), log=log)
    try:
        postos = {p.codigo: p for p in coletor.atualizar_postos()}
        m = coletor._motor()
        (pasta / "formulario_detectado.txt").write_text(m.form.resumo(), encoding="utf-8")
        log("Formulário detectado:\n" + m.form.resumo())
        for cod in codigos:
            p = postos.get(cod)
            if not p:
                parecidos = [f"{x.codigo}={x.nome}" for x in postos.values() if cod.lower() in x.nome.lower()][:10]
                log(f"Posto {cod} não está na lista da APAC. Parecidos: {parecidos}")
                continue
            for ini, fim in ((date(1960, 1, 1), date.today()), (date(1910, 1, 1), date(2009, 12, 31))):
                for vis in opcoes_visualizacao(m.form, coletor.cfg):
                    html = m.consultar(p, ini, fim, vis)
                    info = inspecionar_resposta(html)
                    nome = f"teste_{cod}_{ini.year}-{fim.year}_{vis[1] if vis else 'padrao'}.html"
                    (pasta / nome).write_text(html, encoding="utf-8")
                    log(f"{p.nome} [{cod}] {ini:%d/%m/%Y}–{fim:%d/%m/%Y} visualização={vis[1] if vis else '-'}: "
                        f"{info['tabelas']} tabela(s), {info['linhas']} linha(s), códigos={info['codigos'][:5]} "
                        f"→ {'OK' if info['linhas'] and cod in info['codigos'] else motivo_vazio(info, cod)}  [{nome}]")
    finally:
        coletor.fechar()
    log(f"Páginas salvas em {pasta}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--postos", nargs="*", help="códigos de postos a atualizar (padrão: todos)")
    ap.add_argument("--refazer", action="store_true", help="ignora o que já foi baixado")
    ap.add_argument("--limite", type=int, default=0, help="no máximo N postos nesta rodada (0 = sem limite)")
    ap.add_argument("--desde", type=int, default=ANO_INICIAL, help=f"primeiro ano a coletar (padrão {ANO_INICIAL})")
    ap.add_argument("--diagnostico", action="store_true",
                    help="não grava a base: mostra o que a APAC devolve para os --postos e salva as páginas")
    a = ap.parse_args()
    if a.diagnostico:
        return diagnosticar(a.postos or [])

    log("=" * 60)
    log("Coleta iniciada. NÃO feche esta janela até aparecer 'Concluído'.")
    cache = Cache(DADOS_DIR / "cache_coleta.sqlite")
    if not a.refazer:
        carregar_base_existente(cache)
    coletor = ColetorAPAC(cache, log=log)
    t0 = time.time()
    try:
        postos = coletor.atualizar_postos()
        if a.postos:
            postos = [p for p in postos if p.codigo in set(a.postos)]
        if a.limite:
            postos = postos[: a.limite]
        ano_fim = date.today().year
        for i, p in enumerate(postos, 1):
            log(f"[{i}/{len(postos)}] {p.nome} ({p.codigo})")
            try:
                coletor.baixar_posto(p, a.desde, ano_fim, forcar=a.refazer)
            except Exception as e:  # um posto com problema não para a coleta
                log(f"   erro: {e}")
            if i == 1 or i % 10 == 0:
                exportar(cache)  # salva o progresso: os arquivos já aparecem na pasta dados
    finally:
        coletor.fechar()
        exportar(cache)
        salvar_enso()
        log(f"Concluído em {(time.time() - t0) / 60:.1f} min.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        log("ERRO GERAL:\n" + traceback.format_exc())
        sys.exit(1)
