"""
Coleta automática do histórico pluviométrico da APAC (Agência Pernambucana de Águas e Clima).

Como funciona
-------------
1. O coletor abre a página "Monitoramento Pluviométrico" da APAC e DESCOBRE sozinho o
   formulário de pesquisa (campos de data, posto, mesorregião, visualização).
   Assim, não dependemos de nomes de campos fixos: se a APAC mudar o site, o app se adapta.
2. Para cada posto escolhido, consulta ano a ano (período configurável), lê a tabela
   devolvida pelo site e transforma em totais MENSAIS de chuva (mm).
3. Tudo fica guardado num banco local (dados/cache_apac.sqlite). Depois da primeira coleta
   o app não precisa voltar ao site para os anos que já baixou — só busca o que falta.

Dois "motores" de coleta:
- "requests": rápido, envia o formulário diretamente (funciona quando a página é HTML simples).
- "navegador": usa o Chrome/Edge do computador em modo invisível (Playwright). Usado
  automaticamente quando a página depende de JavaScript (ex.: postos carregados após
  escolher a mesorregião).

Também é possível IMPORTAR arquivos exportados manualmente do site (botão "Exportar para
excel" da APAC) — útil como plano B.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from io import StringIO
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urljoin

import pandas as pd

if getattr(sys, "frozen", False):  # executável gerado pelo PyInstaller
    BASE_DIR = Path(sys.executable).resolve().parent          # pasta do .exe (dados do usuário)
    RECURSOS_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))   # arquivos embutidos
else:
    BASE_DIR = RECURSOS_DIR = Path(__file__).resolve().parent.parent
DADOS_DIR = BASE_DIR / "dados"
CONFIG_PATH = BASE_DIR / "config.json"
if not CONFIG_PATH.exists() and (RECURSOS_DIR / "config.json").exists():
    try:
        shutil.copy(RECURSOS_DIR / "config.json", CONFIG_PATH)
    except OSError:
        CONFIG_PATH = RECURSOS_DIR / "config.json"
DADOS_DIR.mkdir(parents=True, exist_ok=True)
if not (DADOS_DIR / "bacias.csv").exists() and (RECURSOS_DIR / "dados" / "bacias.csv").exists():
    shutil.copy(RECURSOS_DIR / "dados" / "bacias.csv", DADOS_DIR / "bacias.csv")

MESES_ABREV = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
_MESES_TOKENS = {
    "jan": 1, "janeiro": 1, "fev": 2, "fevereiro": 2, "mar": 3, "marco": 3, "abr": 4, "abril": 4,
    "mai": 5, "maio": 5, "jun": 6, "junho": 6, "jul": 7, "julho": 7, "ago": 8, "agosto": 8,
    "set": 9, "setembro": 9, "out": 10, "outubro": 10, "nov": 11, "novembro": 11,
    "dez": 12, "dezembro": 12,
}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 AppIAC-Pesquisa/1.0"
)


# ----------------------------------------------------------------------------------------
# utilidades
# ----------------------------------------------------------------------------------------
def normalizar(txt) -> str:
    """minúsculas, sem acento, espaços simples."""
    if txt is None:
        return ""
    txt = str(txt)
    txt = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", txt).strip().lower()


# grafias diferentes do mesmo município (APAC antiga x IBGE atual), já sem acento e sem "da/de/do"
_STOP_MUN = {"da", "de", "do", "das", "dos", "e"}
_ALIASES_MUNICIPIO = {
    "iguaraci": "iguaracy", "sao caetano": "sao caitano", "palmerina": "palmeirina", "amaragi": "amaraji",
    "itamaraca": "ilha itamaraca", "calcados": "calcado", "santa cruz venerada": "santa cruz",
}


def chave_municipio(nome) -> str:
    """Chave para comparar municípios: ignora acento, maiúsculas, espaços extras, "da/de/do" e grafias antigas
    (ex.: "Buique" = "Buíque", "São Lourenço Mata" = "São Lourenço da Mata", "Calçados" = "Calçado")."""
    n = re.sub(r"[^a-z ]", " ", normalizar(nome))
    k = " ".join(w for w in n.split() if w not in _STOP_MUN)
    return _ALIASES_MUNICIPIO.get(k, k)


def carregar_config() -> dict:
    padrao = {
        "apac_url": "http://old.apac.pe.gov.br/meteorologia/monitoramento-pluvio.php",
        "apac_urls_alternativas": [],
        "apac_paginas_iniciais": ["https://www.apac.pe.gov.br/", "https://apac.pe.gov.br/"],
        "motor": "auto",
        "campos": {},
        "formato_data": "%d/%m/%Y",
        "pausa_entre_consultas_seg": 1.0,
        "tempo_limite_seg": 60,
        "anos_por_consulta": 100,
        "traco_como_zero": True,
        "ano_inicial_padrao": 1990,
        "ano_final_padrao": date.today().year - 1,
        "minimo_anos": 30,
        "meses_minimos_para_ano_valido": 12,
    }
    if CONFIG_PATH.exists():
        try:
            padrao.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return padrao


def para_numero(v) -> float:
    """Converte '12,5' / '1.234,5' / '-' / '' em float (NaN quando vazio)."""
    if v is None:
        return float("nan")
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("mm", "").strip()
    if s in ("", "-", "--", "---", "nan", "NaN", "None", "*", "s/d", "S/D", "x", "X"):
        return float("nan")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return float("nan")


def separar_municipio(nome_posto: str) -> str:
    """'Recife (Várzea)' -> 'Recife';  'Serra Talhada - IPA' -> 'Serra Talhada'."""
    nome = re.sub(r"^\s*\d+\s*[-–.]\s*", "", nome_posto or "")  # remove código inicial "123 - "
    nome = re.split(r"\s*\(|\s+[-–/]\s+", nome)[0]
    return nome.strip().title() if nome.isupper() else nome.strip()


# ----------------------------------------------------------------------------------------
# cache local (SQLite)
# ----------------------------------------------------------------------------------------
class Cache:
    def __init__(self, caminho: Path | None = None):
        DADOS_DIR.mkdir(parents=True, exist_ok=True)
        self.caminho = caminho or DADOS_DIR / "cache_apac.sqlite"
        self.con = sqlite3.connect(self.caminho, check_same_thread=False)
        self.con.executescript(
            """
            CREATE TABLE IF NOT EXISTS postos(
                codigo TEXT PRIMARY KEY, nome TEXT, municipio TEXT, mesorregiao TEXT,
                mesorregiao_codigo TEXT, atualizado TEXT);
            CREATE TABLE IF NOT EXISTS chuva_mensal(
                posto TEXT, ano INTEGER, mes INTEGER, valor REAL, dias_com_dado INTEGER,
                fonte TEXT, atualizado TEXT, PRIMARY KEY(posto, ano, mes));
            CREATE TABLE IF NOT EXISTS consultas(
                posto TEXT, ano INTEGER, status TEXT, atualizado TEXT, PRIMARY KEY(posto, ano));
            """
        )
        self.con.commit()

    # postos ------------------------------------------------------------------
    def salvar_postos(self, postos: list["Posto"]):
        agora = datetime.now().isoformat(timespec="seconds")
        self.con.executemany(
            "INSERT OR REPLACE INTO postos VALUES(?,?,?,?,?,?)",
            [(p.codigo, p.nome, p.municipio, p.mesorregiao, p.mesorregiao_codigo, agora) for p in postos],
        )
        self.con.commit()

    def postos(self) -> list["Posto"]:
        cur = self.con.execute(
            "SELECT codigo,nome,municipio,mesorregiao,mesorregiao_codigo FROM postos ORDER BY municipio,nome"
        )
        return [Posto(*r) for r in cur.fetchall()]

    def postos_atualizado_em(self) -> Optional[str]:
        r = self.con.execute("SELECT MAX(atualizado) FROM postos").fetchone()
        return r[0] if r else None

    # chuva -------------------------------------------------------------------
    def salvar_mensal(self, posto: str, df: pd.DataFrame, fonte: str):
        agora = datetime.now().isoformat(timespec="seconds")
        linhas = [
            (posto, int(r.ano), int(r.mes), None if pd.isna(r.valor) else float(r.valor),
             int(getattr(r, "dias", -1)) if not pd.isna(getattr(r, "dias", -1)) else -1, fonte, agora)
            for r in df.itertuples()
        ]
        self.con.executemany("INSERT OR REPLACE INTO chuva_mensal VALUES(?,?,?,?,?,?,?)", linhas)
        self.con.commit()

    def marcar_consulta(self, posto: str, ano: int, status: str):
        self.con.execute(
            "INSERT OR REPLACE INTO consultas VALUES(?,?,?,?)",
            (posto, ano, status, datetime.now().isoformat(timespec="seconds")),
        )
        self.con.commit()

    def anos_consultados(self, posto: str) -> dict[int, str]:
        cur = self.con.execute("SELECT ano,status FROM consultas WHERE posto=?", (posto,))
        return {a: s for a, s in cur.fetchall()}

    def mensal(self, posto: str) -> pd.DataFrame:
        return pd.read_sql_query(
            "SELECT ano, mes, valor, fonte FROM chuva_mensal WHERE posto=? ORDER BY ano, mes",
            self.con, params=(posto,),
        )

    def postos_com_dados(self) -> list[str]:
        return [r[0] for r in self.con.execute("SELECT DISTINCT posto FROM chuva_mensal").fetchall()]

    def apagar_posto(self, posto: str):
        self.con.execute("DELETE FROM chuva_mensal WHERE posto=?", (posto,))
        self.con.execute("DELETE FROM consultas WHERE posto=?", (posto,))
        self.con.commit()


@dataclass
class Posto:
    codigo: str
    nome: str
    municipio: str = ""
    mesorregiao: str = ""
    mesorregiao_codigo: str = ""

    @property
    def rotulo(self) -> str:
        return f"{self.nome}  [{self.codigo}]"


# ----------------------------------------------------------------------------------------
# descoberta do formulário
# ----------------------------------------------------------------------------------------
@dataclass
class Campo:
    nome: str
    tipo: str  # select, text, date, radio, checkbox, hidden, submit
    rotulo: str = ""
    valor: str = ""
    opcoes: list[tuple[str, str]] = field(default_factory=list)  # (value, texto)

    @property
    def descritor(self) -> str:
        bruto = re.sub(r"([a-z])([A-Z])", r"\1 \2", f"{self.nome} {self.rotulo}")  # dtInicial -> dt Inicial
        return re.sub(r"[_\-\[\].:]+", " ", normalizar(bruto))


@dataclass
class Formulario:
    url_pagina: str
    action: str
    metodo: str
    campos: dict[str, Campo]
    mapa: dict[str, str]  # chave lógica -> nome do campo
    html: str = ""

    def resumo(self) -> str:
        linhas = [f"Página: {self.url_pagina}", f"Envio: {self.metodo.upper()} {self.action}", "Campos:"]
        for c in self.campos.values():
            ops = ", ".join(f"{v}={t}" for v, t in c.opcoes[:8])
            extra = f" | opções({len(c.opcoes)}): {ops}" if c.opcoes else ""
            linhas.append(f"  - {c.nome} [{c.tipo}] rótulo='{c.rotulo}' valor='{c.valor}'{extra}")
        linhas.append("Mapeamento detectado:")
        for k, v in self.mapa.items():
            linhas.append(f"  {k:>15} -> {v}")
        return "\n".join(linhas)


_REGRAS = {
    "posto": [r"posto", r"estac", r"pluviom", r"\bcod\b", r"\bpcd\b"],
    "mesorregiao": [r"meso", r"regiao", r"regi"],
    "data_inicial": [r"inici", r"\bini\b", r"dt ?ini", r"data ?ini", r"datai\b", r"\bde\b", r"inicio", r"\bdt1\b", r"\bdata1\b"],
    "data_final": [r"\bfinal", r"\bfim\b", r"dt ?fim", r"data ?fim", r"dataf\b", r"\bate\b", r"term", r"\bdt2\b", r"\bdata2\b"],
    "visualizacao": [r"visualiza", r"tipo", r"exib", r"periodic"],
    "exportar": [r"excel", r"export", r"xls"],
    "ordenacao": [r"orden"],
}


def _rotulos(soup) -> dict[str, str]:
    rot = {}
    for lab in soup.find_all("label"):
        alvo = lab.get("for")
        if alvo:
            rot[alvo] = lab.get_text(" ", strip=True)
    return rot


def descobrir_formulario(html: str, url_pagina: str, cfg: dict | None = None) -> Formulario:
    from bs4 import BeautifulSoup

    cfg = cfg or carregar_config()
    soup = BeautifulSoup(html, "html.parser")
    rotulos = _rotulos(soup)

    forms = soup.find_all("form") or [soup]
    melhor, melhor_pts = None, -1
    for f in forms:
        txt = normalizar(" ".join(
            (e.get("name") or "") + " " + (e.get("id") or "") for e in f.find_all(["input", "select"])
        ) + " " + f.get_text(" ", strip=True)[:2000])
        pts = sum(3 for k in ("posto", "inici", "final", "data") if k in txt) + len(f.find_all("select"))
        if pts > melhor_pts:
            melhor, melhor_pts = f, pts
    form = melhor

    campos: dict[str, Campo] = {}

    def rotulo_de(el) -> str:
        r = rotulos.get(el.get("id") or "", "")
        if not r:
            # texto imediatamente anterior (célula de tabela / label envolvente)
            pai = el.find_parent("label")
            if pai:
                r = pai.get_text(" ", strip=True)
        if not r:
            prev = el.find_previous(string=True)
            r = (prev or "").strip()[:60]
        return r

    for el in form.find_all("select"):
        nome = el.get("name") or el.get("id")
        if not nome:
            continue
        opcoes = []
        sel = ""
        for o in el.find_all("option"):
            v = o.get("value")
            t = o.get_text(" ", strip=True)
            v = t if v is None else v
            opcoes.append((v, t))
            if o.has_attr("selected"):
                sel = v
        campos[nome] = Campo(nome, "select", rotulo_de(el), sel or (opcoes[0][0] if opcoes else ""), opcoes)

    for el in form.find_all("input"):
        nome = el.get("name") or el.get("id")
        tipo = (el.get("type") or "text").lower()
        if not nome:
            continue
        if tipo == "radio":
            c = campos.setdefault(nome, Campo(nome, "radio", ""))
            v = el.get("value", "on")
            t = rotulos.get(el.get("id") or "", "") or (el.next_sibling.strip() if isinstance(el.next_sibling, str) else "")
            if not t:
                nxt = el.find_next(string=True)
                t = (nxt or "").strip()[:30]
            c.opcoes.append((v, t))
            c.rotulo = (c.rotulo + " " + t).strip()
            if el.has_attr("checked"):
                c.valor = v
            elif not c.valor:
                c.valor = c.valor
        else:
            campos[nome] = Campo(nome, tipo, rotulo_de(el), el.get("value", ""))

    # mapeamento lógico -> campo
    mapa: dict[str, str] = {}
    forcados = {k: v for k, v in (cfg.get("campos") or {}).items() if v and k != "valor_visualizacao"}
    mapa.update(forcados)
    for chave, padroes in _REGRAS.items():
        if chave in mapa:
            continue
        for c in campos.values():
            if c.nome in mapa.values() or c.tipo in ("submit", "button", "image"):
                continue
            d = c.descritor
            if chave == "posto" and c.tipo != "select":
                continue
            if chave == "mesorregiao" and c.tipo != "select":
                continue
            if chave.startswith("data") and c.tipo not in ("text", "date", "hidden", "select"):
                continue
            if chave.startswith("data") and c.tipo == "hidden":
                continue
            if any(re.search(p, d) for p in padroes):
                mapa[chave] = c.nome
                break

    # se não achou o posto pelo nome, usa a lista com mais opções (normalmente a de postos)
    if "posto" not in mapa:
        selects = [c for c in campos.values() if c.tipo == "select" and c.nome not in mapa.values()]
        selects.sort(key=lambda c: len(c.opcoes), reverse=True)
        if selects and len(selects[0].opcoes) >= 20:
            mapa["posto"] = selects[0].nome

    # se não achou datas por nome, usa os dois primeiros campos de texto/data
    if "data_inicial" not in mapa or "data_final" not in mapa:
        textos = [c.nome for c in campos.values() if c.tipo in ("text", "date") and c.nome not in mapa.values()]
        if "data_inicial" not in mapa and textos:
            mapa["data_inicial"] = textos.pop(0)
        if "data_final" not in mapa and textos:
            mapa["data_final"] = textos.pop(0)

    action = form.get("action") if hasattr(form, "get") else None
    metodo = (form.get("method") if hasattr(form, "get") else None) or "get"
    return Formulario(url_pagina, urljoin(url_pagina, action or url_pagina), metodo.lower(), campos, mapa)


def formatar_data(form: Formulario, nome_campo: str, d: date, cfg: dict) -> str:
    c = form.campos.get(nome_campo)
    if c and c.tipo == "date":
        return d.strftime("%Y-%m-%d")
    return d.strftime(cfg["formato_data"])


def escolher_visualizacao(form: Formulario, cfg: dict) -> Optional[tuple[str, str]]:
    """Prefere a visualização DIÁRIA (dá controle de falhas), senão a mensal."""
    nome = form.mapa.get("visualizacao")
    if not nome:
        return None
    forcado = (cfg.get("campos") or {}).get("valor_visualizacao")
    if forcado:
        return nome, forcado
    c = form.campos[nome]
    for preferido in ("mens", "diar"):
        for v, t in c.opcoes:
            if preferido in normalizar(f"{v} {t}"):
                return nome, v
    return None


def opcoes_visualizacao(form: Formulario, cfg: dict) -> list[Optional[tuple[str, str]]]:
    """Preferida primeiro e depois as demais (diária, mensal…). [None] se o formulário não tiver o campo."""
    pref = escolher_visualizacao(form, cfg)
    if not pref:
        return [None]
    c = form.campos[pref[0]]
    outras = [(c.nome, v) for v, _ in c.opcoes if v != pref[1]]
    return [pref] + outras


def opcoes_validas(campo: Campo) -> list[tuple[str, str]]:
    ruins = ("selecione", "escolha", "todos", "todas", "--", "")
    return [(v, t) for v, t in campo.opcoes if normalizar(t) not in ruins and not normalizar(t).startswith(("selecione", "escolha", "--"))
            and str(v).strip() not in ("", "0", "-1")]


# ----------------------------------------------------------------------------------------
# leitura das tabelas de resultado
# ----------------------------------------------------------------------------------------
def _mes_de(texto) -> tuple[Optional[int], Optional[int]]:
    """Extrai (mes, ano) de textos como '01/1990', 'Jan/1990', 'Janeiro de 1990', 'Jan'."""
    s = normalizar(texto)
    m = re.search(r"\b(\d{1,2})\s*[/\-.]\s*(\d{4})\b", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"\b(\d{4})\s*[/\-.]\s*(\d{1,2})\b", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return int(m.group(2)), int(m.group(1))
    for tok in re.findall(r"[a-z]+", s):
        if tok in _MESES_TOKENS:
            a = re.search(r"\b(1[89]\d{2}|20\d{2})\b", s)
            return _MESES_TOKENS[tok], int(a.group(1)) if a else None
    return None, None


def _achatar_colunas(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        cols = []
        for tup in df.columns:
            partes = [str(x) for x in tup if not str(x).startswith("Unnamed")]
            vistos = []
            for p in partes:
                if p not in vistos:
                    vistos.append(p)
            cols.append(" ".join(vistos))
        df.columns = cols
    else:
        df.columns = [str(c) for c in df.columns]
    vistos: dict[str, int] = {}
    unicos = []
    for c in df.columns:
        if c in vistos:
            vistos[c] += 1
            unicos.append(f"{c}__{vistos[c]}")
        else:
            vistos[c] = 0
            unicos.append(c)
    df.columns = unicos
    return df


def _promover_cabecalho(df: pd.DataFrame) -> pd.DataFrame:
    """Se o cabeçalho real estiver numa linha de dados, promove-o."""
    def eh_cab(vals):
        dias = sum(1 for v in vals if re.fullmatch(r"\d{1,2}", str(v).strip() or "x") and 1 <= int(str(v).strip()) <= 31)
        meses = sum(1 for v in vals if _mes_de(v)[0] and len(normalizar(v)) <= 9)
        return dias >= 28 or meses >= 12 or any("total" in normalizar(v) for v in vals)

    if eh_cab(df.columns):
        return df
    for i in range(min(4, len(df))):
        vals = [str(v) for v in df.iloc[i].tolist()]
        if eh_cab(vals):
            novo = df.iloc[i + 1:].copy()
            novo.columns = [v if v != "nan" else f"col{j}" for j, v in enumerate(vals)]
            return _achatar_colunas(novo.reset_index(drop=True))
    return df


_TRACOS = {"-", "--", "—", "–"}


def ler_tabelas_html(html: str) -> list[pd.DataFrame]:
    """pandas.read_html com lxml quando existir; senão usa BeautifulSoup + html5lib (sem compilar nada)."""
    try:
        import lxml  # noqa: F401
        flavor = "lxml"
    except ImportError:
        flavor = "bs4"
    return pd.read_html(StringIO(html), decimal=",", thousands=".", flavor=flavor)


def extrair_mensal(html_ou_tabelas, ano_padrao: Optional[int] = None, codigo_posto: Optional[str] = None,
                   traco_zero: bool = True) -> pd.DataFrame:
    """
    Converte o HTML devolvido pela APAC (ou lista de DataFrames) em tabela mensal:
    colunas [ano, mes, valor, dias]. 'dias' = número de dias com dado (quando visível).
    Aceita os formatos:
      A) visualização diária: linhas = meses, colunas = dias 1..31 (+ Total)
      B) visualização mensal: colunas Jan..Dez (com coluna Ano ou ano do período)
      C) formato longo: coluna de data (dd/mm/aaaa ou mm/aaaa) + coluna de valor
    """
    if isinstance(html_ou_tabelas, str):
        try:
            tabelas = ler_tabelas_html(html_ou_tabelas)
        except ValueError:
            return pd.DataFrame(columns=["ano", "mes", "valor", "dias"])
    else:
        tabelas = list(html_ou_tabelas)

    resultados = []
    for t in tabelas:
        if t is None or t.empty or t.shape[1] < 2:
            continue
        t = _promover_cabecalho(_achatar_colunas(t.copy()))
        cols = list(t.columns)
        ncols = [normalizar(c) for c in cols]

        # ---- formato A: dias 1..31 como colunas
        col_dias = {}
        for c, n in zip(cols, ncols):
            m = re.fullmatch(r"(?:dia\s*)?(\d{1,2})(?:\.0)?", n)
            if m and 1 <= int(m.group(1)) <= 31:
                col_dias[int(m.group(1))] = c
        if len(col_dias) >= 28:
            col_total = next((c for c, n in zip(cols, ncols) if "total" in n or "acum" in n), None)
            outras = [c for c in cols if c not in col_dias.values() and c != col_total]
            for _, linha in t.iterrows():
                mes = ano = None
                for c in outras + [cols[0]]:
                    mes, ano = _mes_de(linha[c])
                    if mes:
                        break
                if not mes:
                    continue
                ano = ano or ano_padrao
                dias_vals = [para_numero(linha[c]) for c in col_dias.values()]
                validos = [v for v in dias_vals if v == v]
                if col_total is not None and para_numero(linha[col_total]) == para_numero(linha[col_total]):
                    valor = para_numero(linha[col_total])
                else:
                    valor = sum(validos) if validos else float("nan")
                resultados.append((ano, mes, valor, len(validos)))
            continue

        # ---- formato B: meses como colunas
        col_meses = {}
        for c, n in zip(cols, ncols):
            if len(n) <= 12:
                mes, _ = _mes_de(n)
                if mes and mes not in col_meses:
                    col_meses[mes] = c
        if len(col_meses) >= 10:
            col_ano = next((c for c, n in zip(cols, ncols) if n in ("ano", "anos") or n.startswith("ano")), None)
            col_cod = next((c for c, n in zip(cols, ncols) if n in ("codigo", "cod", "cod.", "id") or n.startswith("codigo")), None)
            for _, linha in t.iterrows():
                if codigo_posto is not None and col_cod is not None:
                    try:
                        if str(int(float(str(linha[col_cod]).strip()))) != str(codigo_posto).strip():
                            continue
                    except ValueError:
                        pass
                ano = None
                if col_ano is not None:
                    try:
                        ano = int(float(str(linha[col_ano]).strip()))
                    except ValueError:
                        ano = None
                if ano is None:
                    for c in cols:
                        m = re.fullmatch(r"\s*(1[89]\d{2}|20\d{2})\s*", str(linha[c]))
                        if m:
                            ano = int(m.group(1))
                            break
                ano = ano or ano_padrao
                if ano is None:
                    continue
                brutos = {mes: str(linha[c]).strip() for mes, c in col_meses.items()}
                if all(b in _TRACOS or b in ("", "nan", "None") for b in brutos.values()):
                    continue  # ano inteiro sem registro = ano sem dado (não é seca de 0 mm)
                for mes, c in col_meses.items():
                    v = para_numero(linha[c])
                    if v != v and traco_zero and brutos[mes] in _TRACOS:
                        v = 0.0  # na APAC "-" = nenhum dia com chuva > 0 no mês
                    resultados.append((ano, mes, v, -1))
            continue

        # ---- formato C: data + valor
        col_data = None
        for c in cols:
            amostra = [str(x) for x in t[c].head(20).tolist()]
            if sum(1 for v in amostra if re.search(r"\d{1,2}/\d{1,2}/\d{4}|\b\d{1,2}/\d{4}\b", v)) >= max(1, len(amostra) // 2):
                col_data = c
                break
        if col_data is not None:
            col_valor = next(
                (c for c, n in zip(cols, ncols) if c != col_data and any(k in n for k in ("precip", "chuva", "mm", "valor", "total", "acum"))),
                None,
            )
            if col_valor is None:
                nums = [c for c in cols if c != col_data and t[c].map(para_numero).notna().mean() > 0.5]
                col_valor = nums[-1] if nums else None
            if col_valor is None:
                continue
            reg = []
            for _, linha in t.iterrows():
                s = str(linha[col_data])
                m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
                if m:
                    reg.append((int(m.group(3)), int(m.group(2)), para_numero(linha[col_valor]), True))
                    continue
                m = re.search(r"\b(\d{1,2})/(\d{4})\b", s)
                if m:
                    reg.append((int(m.group(2)), int(m.group(1)), para_numero(linha[col_valor]), False))
            if reg:
                d = pd.DataFrame(reg, columns=["ano", "mes", "valor", "diario"])
                if d["diario"].any():
                    g = d.groupby(["ano", "mes"])["valor"]
                    agg = pd.DataFrame({"valor": g.sum(min_count=1), "dias": g.count()}).reset_index()
                else:
                    agg = d.drop(columns="diario").assign(dias=-1)
                resultados.extend(agg[["ano", "mes", "valor", "dias"]].itertuples(index=False, name=None))

    out = pd.DataFrame(resultados, columns=["ano", "mes", "valor", "dias"])
    if out.empty:
        return out
    out = out.dropna(subset=["ano", "mes"])
    out["ano"] = out["ano"].astype(int)
    out["mes"] = out["mes"].astype(int)
    out = out.groupby(["ano", "mes"], as_index=False).agg(valor=("valor", "max"), dias=("dias", "max"))
    return out.sort_values(["ano", "mes"]).reset_index(drop=True)


def inspecionar_resposta(html: str) -> dict:
    """Resumo do que veio na resposta: nº de tabelas de chuva, linhas e códigos de posto encontrados."""
    info = {"tabelas": 0, "linhas": 0, "codigos": [], "tamanho": len(html or "")}
    try:
        tabelas = ler_tabelas_html(html)
    except Exception:
        return info
    for t in tabelas:
        t = _achatar_colunas(t.copy())
        ncols = [normalizar(c) for c in t.columns]
        meses = sum(1 for n in ncols if len(n) <= 12 and _mes_de(n)[0])
        if meses < 10:
            continue
        info["tabelas"] += 1
        info["linhas"] += len(t)
        col_cod = next((c for c, n in zip(t.columns, ncols) if n.startswith("codigo") or n in ("cod", "id")), None)
        if col_cod is not None:
            for v in t[col_cod].dropna().astype(str).unique()[:10]:
                info["codigos"].append(v.replace(".0", ""))
    return info


def motivo_vazio(info: dict, codigo: str) -> str:
    if info["tabelas"] == 0:
        return "a APAC não devolveu tabela de chuva" + (" (página vazia)" if info["tamanho"] < 500 else "")
    if info["linhas"] == 0:
        return "a tabela veio sem linhas (posto sem registros no período)"
    if info["codigos"] and codigo not in info["codigos"]:
        return f"a tabela veio com outro(s) código(s) de posto: {', '.join(info['codigos'][:5])}"
    return "a tabela veio só com meses sem registro"


def importar_arquivo(caminho: str | Path) -> pd.DataFrame:
    """Lê um arquivo exportado da APAC (.xls que na verdade é HTML, .xlsx, .csv)."""
    caminho = Path(caminho)
    bruto = caminho.read_bytes()
    texto = None
    for enc in ("utf-8", "latin-1"):
        try:
            texto = bruto.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if texto and "<table" in texto.lower():
        return extrair_mensal(texto)
    if caminho.suffix.lower() in (".csv", ".txt"):
        sep = ";" if texto and texto.count(";") > texto.count(",") else ","
        return extrair_mensal([pd.read_csv(caminho, sep=sep, dtype=str, header=None).pipe(lambda d: d)] +
                              [pd.read_csv(caminho, sep=sep, dtype=str)])
    planilhas = pd.read_excel(caminho, sheet_name=None, header=None, dtype=str)
    tabelas = []
    for df in planilhas.values():
        tabelas.append(df)
        # também tenta com a primeira linha não vazia como cabeçalho
        df2 = df.dropna(how="all").reset_index(drop=True)
        if len(df2) > 1:
            tabelas.append(df2.iloc[1:].set_axis([str(x) for x in df2.iloc[0]], axis=1))
    return extrair_mensal(tabelas)


# ----------------------------------------------------------------------------------------
# localizar a página de histórico (o endereço da APAC muda de tempos em tempos)
# ----------------------------------------------------------------------------------------
_PADRAO_LINK = re.compile(
    r"hist[oó]rico\s+(de\s+)?chuvas?|monitoramento\s+pluvi|hist[oó]rico\s+pluvi|s[eé]ries?\s+hist[oó]ricas?", re.I)
_PADRAO_HREF = re.compile(r"pluvio|historico|hist[oó]rico-de-chuva|chuvas?-hist", re.I)


def links_candidatos(html: str, base: str) -> list[str]:
    """iframes da página + links cujo texto/endereço lembra 'Histórico de chuvas'."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    out: list[str] = []
    for f in soup.find_all(["iframe", "frame"]):
        if f.get("src"):
            out.append(urljoin(base, f["src"]))
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith(("javascript:", "mailto:", "#")):
            continue
        txt = a.get_text(" ", strip=True) + " " + (a.get("title") or "")
        if _PADRAO_LINK.search(txt) or _PADRAO_HREF.search(href):
            out.append(urljoin(base, href))
    vistos, unicos = set(), []
    for u in out:
        if u not in vistos and not re.search(r"\.(pdf|jpg|png|zip|docx?)$", u, re.I):
            vistos.add(u)
            unicos.append(u)
    return unicos


def salvar_url_config(url: str):
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
        cfg["apac_url"] = url
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def explorar_ate_formulario(buscar, cfg: dict, log=print, max_paginas: int = 25) -> Formulario:
    """
    Visita a URL configurada; se não houver formulário, entra pela página inicial da APAC e segue os
    links "Histórico de chuvas"/"Monitoramento pluviométrico" (e iframes) até achar o formulário.
    buscar(url) -> (html, url_final)
    """
    fila = [(u, 0) for u in [cfg.get("apac_url")] + list(cfg.get("apac_urls_alternativas") or []) if u]
    fila += [(u, 0) for u in (cfg.get("apac_paginas_iniciais") or ["https://www.apac.pe.gov.br/"])]
    visitados, erros = set(), []
    while fila and len(visitados) < max_paginas:
        url, prof = fila.pop(0)
        if url in visitados:
            continue
        visitados.add(url)
        try:
            html, final = buscar(url)
        except Exception as e:
            erros.append(f"{url} → {str(e).splitlines()[0][:140]}")
            continue
        try:
            form = descobrir_formulario(html, final, cfg)
            if "posto" not in form.mapa:
                resumo = ", ".join(f"{c.nome}[{c.tipo}{'/' + str(len(c.opcoes)) if c.opcoes else ''}]"
                                   for c in list(form.campos.values())[:12]) or "nenhum campo de formulário"
                erros.append(f"{final} → abriu, mas sem campo de posto (campos: {resumo})")
            else:
                form.html = html
                if final != cfg.get("apac_url"):
                    log(f"Página de histórico da APAC encontrada: {final} (endereço salvo no config.json)")
                    salvar_url_config(final)
                    cfg["apac_url"] = final
                return form
        except Exception as e:
            erros.append(f"{final} → {e}")
        if prof < 3:
            novos = [(u, prof + 1) for u in links_candidatos(html, final) if u not in visitados]
            # iframes e links mais promissores primeiro
            fila = novos + fila
    raise ConnectionError(
        "Não encontrei o formulário de histórico de chuvas da APAC.\n"
        "Abra o site da APAC no navegador, entre em 'Histórico de chuvas' e cole o endereço da página "
        "no campo 'Página da APAC' (aba Coleta).\nTentativas:\n  " + "\n  ".join(erros[-8:] or ["(nenhuma página respondeu)"]))


# ----------------------------------------------------------------------------------------
# motores de coleta
# ----------------------------------------------------------------------------------------
class PrecisaNavegador(Exception):
    pass


class MotorRequests:
    nome = "requests"

    def __init__(self, cfg: dict):
        import requests

        self.cfg = cfg
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "pt-BR,pt;q=0.9"})
        self.form: Optional[Formulario] = None
        self.html_inicial = ""

    def abrir(self, log=print) -> Formulario:
        def buscar(u):
            r = self.s.get(u, timeout=self.cfg["tempo_limite_seg"])
            r.raise_for_status()
            r.encoding = r.apparent_encoding or r.encoding
            return r.text, r.url

        self.form = explorar_ate_formulario(buscar, self.cfg, log)
        return self.form

    def _payload(self, extras: dict) -> dict:
        dados = {}
        for c in self.form.campos.values():
            if c.tipo in ("submit", "button", "image", "checkbox"):
                continue
            dados[c.nome] = c.valor
        dados.update(extras)
        return dados

    def _enviar(self, extras: dict) -> str:
        dados = self._payload(extras)
        # inclui o botão de envio (alguns scripts PHP checam isso)
        for c in self.form.campos.values():
            if c.tipo == "submit" and c.nome:
                dados.setdefault(c.nome, c.valor or "Pesquisar")
                break
        if self.form.metodo == "post":
            r = self.s.post(self.form.action, data=dados, timeout=self.cfg["tempo_limite_seg"])
        else:
            r = self.s.get(self.form.action, params=dados, timeout=self.cfg["tempo_limite_seg"])
        r.raise_for_status()
        r.encoding = r.apparent_encoding or r.encoding
        return r.text

    def listar_postos(self) -> list[Posto]:
        if not self.form:
            self.abrir()
        cposto = self.form.campos[self.form.mapa["posto"]]
        ops = opcoes_validas(cposto)
        if len(ops) >= 3:
            return [Posto(str(v), t, separar_municipio(t)) for v, t in ops]
        raise PrecisaNavegador("A lista de postos é carregada por JavaScript.")

    def consultar(self, posto: Posto, inicio: date, fim: date, vis=None) -> str:
        if not self.form:
            self.abrir()
        f = self.form.mapa
        extras = {f["posto"]: posto.codigo}
        if "data_inicial" in f:
            extras[f["data_inicial"]] = formatar_data(self.form, f["data_inicial"], inicio, self.cfg)
        if "data_final" in f:
            extras[f["data_final"]] = formatar_data(self.form, f["data_final"], fim, self.cfg)
        if "mesorregiao" in f and posto.mesorregiao_codigo:
            extras[f["mesorregiao"]] = posto.mesorregiao_codigo
        vis = vis or escolher_visualizacao(self.form, self.cfg)
        if vis:
            extras[vis[0]] = vis[1]
        return self._enviar(extras)

    def fechar(self):
        self.s.close()


class MotorNavegador:
    """Usa o Chrome/Edge instalado (Playwright) — para páginas que dependem de JavaScript."""

    nome = "navegador"

    def __init__(self, cfg: dict, visivel: bool = False):
        self.cfg = cfg
        self.visivel = visivel
        self.pw = self.browser = self.page = None
        self.form: Optional[Formulario] = None

    def _iniciar(self):
        from playwright.sync_api import sync_playwright

        self.pw = sync_playwright().start()
        erros = []
        for canal in ("chrome", "msedge", None):
            try:
                kw = {"headless": not self.visivel}
                if canal:
                    kw["channel"] = canal
                self.browser = self.pw.chromium.launch(**kw)
                break
            except Exception as e:
                erros.append(f"{canal}: {e}")
        if not self.browser:
            raise RuntimeError("Nenhum navegador encontrado (Chrome/Edge). " + " | ".join(erros)[:400])
        self.page = self.browser.new_page(user_agent=USER_AGENT, locale="pt-BR")
        self.page.set_default_timeout(self.cfg["tempo_limite_seg"] * 1000)

    def abrir(self, log=print) -> Formulario:
        if not self.page:
            self._iniciar()

        def nova_aba():
            try:
                self.page.close()
            except Exception:
                pass
            self.page = self.browser.new_page(user_agent=USER_AGENT, locale="pt-BR")
            self.page.set_default_timeout(self.cfg["tempo_limite_seg"] * 1000)

        def buscar(u):
            if self.page.url.startswith("chrome-error"):
                nova_aba()
            try:
                self.page.goto(u, wait_until="networkidle")
            except Exception:
                nova_aba()  # a aba fica presa na página de erro do Chrome; começa limpa na próxima
                raise
            return self.page.content(), self.page.url

        self.form = explorar_ate_formulario(buscar, self.cfg, log)
        if self.page.url != self.form.url_pagina:
            self.page.goto(self.form.url_pagina, wait_until="networkidle")
        return self.form

    def _sel(self, nome):
        return f'[name="{nome}"], #{nome}' if re.fullmatch(r"[A-Za-z][\w-]*", nome) else f'[name="{nome}"]'

    def _opcoes_posto(self) -> list[tuple[str, str]]:
        nome = self.form.mapa["posto"]
        ops = self.page.eval_on_selector(
            self._sel(nome), "el => Array.from(el.options).map(o => [o.value, o.text.trim()])"
        )
        return opcoes_validas(Campo(nome, "select", opcoes=[tuple(o) for o in ops]))

    def listar_postos(self) -> list[Posto]:
        if not self.form:
            self.abrir()
        ops = self._opcoes_posto()
        if len(ops) >= 3:
            return [Posto(str(v), t, separar_municipio(t)) for v, t in ops]
        meso = self.form.mapa.get("mesorregiao")
        if not meso:
            raise RuntimeError("Não encontrei a lista de postos no formulário da APAC.")
        postos: dict[str, Posto] = {}
        for mv, mt in opcoes_validas(self.form.campos[meso]):
            self.page.select_option(self._sel(meso), mv)
            try:
                self.page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            self.page.wait_for_timeout(600)
            for v, t in self._opcoes_posto():
                postos.setdefault(str(v), Posto(str(v), t, separar_municipio(t), mt, mv))
        return list(postos.values())

    def _preencher(self, nome: str, valor: str):
        c = self.form.campos.get(nome)
        sel = self._sel(nome)
        if c and c.tipo == "select":
            try:
                self.page.select_option(sel, valor, force=True, timeout=5000)
            except Exception:
                # lista escondida por plugin (ex.: "1 selecionados"): marca a opção direto
                self.page.eval_on_selector(
                    sel, "(el, v) => { Array.from(el.options).forEach(o => o.selected = (o.value == v)); "
                         "el.dispatchEvent(new Event('change', {bubbles: true})); }", valor)
        elif c and c.tipo == "radio":
            self.page.check(f'input[name="{nome}"][value="{valor}"]')
        else:
            self.page.eval_on_selector(
                sel, "(el, v) => { el.removeAttribute('readonly'); el.value = v; "
                     "el.dispatchEvent(new Event('input',{bubbles:true})); el.dispatchEvent(new Event('change',{bubbles:true})); }",
                valor,
            )

    _JS_ENVIAR = """(sel) => {
        const el = document.querySelector(sel);
        const f = el && el.form;
        const raiz = f || document;
        const cands = Array.from(raiz.querySelectorAll(
            'input[type=submit],button,input[type=button],input[type=image],a.btn,a.button'));
        const txt = b => ((b.value || '') + ' ' + (b.innerText || '') + ' ' + (b.title || '') + ' ' + (b.id || '')).toLowerCase();
        let b = cands.find(b => /pesquis|exib|consult|busc|filtr|gerar|visualiz|enviar|\\bok\\b/.test(txt(b)) && !/excel|export|limpar|imprim/.test(txt(b)));
        if (!b) b = cands.find(b => (b.type || '').toLowerCase() === 'submit');
        if (b) { b.click(); return 'botão: ' + txt(b).trim(); }
        if (f) { f.submit(); return 'form.submit'; }
        return 'nenhum botão';
    }"""

    def _tem_opcao(self, nome: str, valor: str) -> bool:
        return bool(self.page.eval_on_selector(
            self._sel(nome), "(el, v) => Array.from(el.options || []).some(o => o.value == v)", valor))

    def _esperar(self, ms=15000):
        try:
            self.page.wait_for_load_state("networkidle", timeout=ms)
        except Exception:
            pass
        self.page.wait_for_timeout(600)

    _JS_PRONTO = """() => {
        if (window.__appiac_antigo) {   // mesma página: só vale se chegou conteúdo novo por JavaScript
            const tabs = document.querySelectorAll('table').length;
            const tam = ((document.body && document.body.innerText) || '').length;
            return tabs > window.__appiac_tabs || tam > window.__appiac_tam + 300;
        }
        return document.readyState === 'complete';   // página nova (envio normal do formulário)
    }"""

    def _enviar_e_aguardar(self, seletor_posto: str):
        """
        Clica em Pesquisar e ESPERA a APAC responder. Para postos com muitos anos o servidor leva vários
        segundos (ou mais de um minuto) para montar a tabela; ler a página antes disso dá "sem tabela".
        """
        import time as _t
        self.page.evaluate("() => { window.__appiac_antigo = true; "
                           "window.__appiac_tabs = document.querySelectorAll('table').length; "
                           "window.__appiac_tam = ((document.body && document.body.innerText) || '').length; }")
        try:
            self.ultimo_envio = self.page.evaluate(self._JS_ENVIAR, seletor_posto)
        except Exception as e:  # a navegação pode começar durante o clique
            self.ultimo_envio = f"clique (navegou: {str(e)[:60]})"
        limite = _t.time() + max(180, int(self.cfg.get("tempo_limite_seg", 60)) * 3)
        while _t.time() < limite:
            try:
                self.page.wait_for_function(self._JS_PRONTO, timeout=15000)
                break
            except Exception:
                continue  # página no meio da troca ou servidor ainda calculando: espera mais
        try:
            self.page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        self.page.wait_for_timeout(400)

    def consultar(self, posto: Posto, inicio: date, fim: date, vis=None) -> str:
        if not self.form:
            self.abrir()
        else:
            self.page.goto(self.form.url_pagina, wait_until="networkidle")
        f = self.form.mapa
        meso = f.get("mesorregiao")
        if meso and posto.mesorregiao_codigo:
            self._preencher(meso, posto.mesorregiao_codigo)
            self._esperar()
        if not self._tem_opcao(f["posto"], posto.codigo) and meso:
            # posto só aparece depois de escolher a mesorregião certa
            for mv, _ in opcoes_validas(self.form.campos[meso]):
                self._preencher(meso, mv)
                self._esperar()
                if self._tem_opcao(f["posto"], posto.codigo):
                    posto.mesorregiao_codigo = mv
                    break
        vis = vis or escolher_visualizacao(self.form, self.cfg)
        if vis:
            self._preencher(*vis)
        self._preencher(f["posto"], posto.codigo)
        if "data_inicial" in f:
            self._preencher(f["data_inicial"], formatar_data(self.form, f["data_inicial"], inicio, self.cfg))
        if "data_final" in f:
            self._preencher(f["data_final"], formatar_data(self.form, f["data_final"], fim, self.cfg))
        self._enviar_e_aguardar(self._sel(f["posto"]).split(",")[0])
        # junta o conteúdo da página e de quadros internos (resultado às vezes vem num iframe)
        partes = [self.page.content()]
        for fr in self.page.frames[1:]:
            try:
                partes.append(fr.content())
            except Exception:
                pass
        return "\n".join(partes)

    def fechar(self):
        try:
            if self.browser:
                self.browser.close()
            if self.pw:
                self.pw.stop()
        except Exception:
            pass


# ----------------------------------------------------------------------------------------
# fachada usada pela interface
# ----------------------------------------------------------------------------------------
class ColetorAPAC:
    def __init__(self, cache: Cache | None = None, log: Callable[[str], None] = print):
        self.cfg = carregar_config()
        self.cache = cache or Cache()
        self.log = log
        self.motor = None
        self.estrategia = None            # (motor, visualização) que funcionou
        self.estrategia_confirmada = False
        self._codigo_atual = None
        self.vazios_seguidos = 0
        self.tentativas_extras = 0
        self.navegador_sem_sucesso = 0
        self.ultimo_motivo = ""

    def _motor(self, forcar: Optional[str] = None):
        if self.motor and (not forcar or forcar == "auto" or self.motor.nome == forcar):
            return self.motor
        if self.motor:
            self.motor.fechar()
            self.motor = None
        escolha = forcar or self.cfg.get("motor", "auto")
        if escolha in ("auto", "requests"):
            m = MotorRequests(self.cfg)
            try:
                m.abrir(self.log)
                if escolha == "requests":
                    self.motor = m
                    return m
                ops = opcoes_validas(m.form.campos[m.form.mapa["posto"]])
                if len(ops) >= 3:
                    self.log("Formulário da APAC encontrado (modo rápido).")
                    self.motor = m
                    return m
                self.log("Postos carregados por JavaScript — usando o navegador em segundo plano…")
            except Exception as e:
                if escolha == "requests":
                    raise
                self.log(f"Modo rápido indisponível: {e}\nTentando via navegador…")
        m = MotorNavegador(self.cfg)
        m.abrir(self.log)
        self.log("Formulário da APAC aberto no navegador.")
        self.motor = m
        return m

    def diagnostico(self) -> str:
        m = self._motor()
        return f"Motor: {m.nome}\n" + m.form.resumo()

    def atualizar_postos(self) -> list[Posto]:
        m = self._motor()
        try:
            postos = m.listar_postos()
        except PrecisaNavegador:
            m.fechar()
            self.motor = None
            m = self._motor("navegador")
            postos = m.listar_postos()
        self.cache.salvar_postos(postos)
        self.log(f"{len(postos)} postos encontrados na APAC.")
        return postos

    def baixar_posto(
        self,
        posto: Posto,
        ano_ini: int,
        ano_fim: int,
        progresso: Callable[[int, int, str], None] | None = None,
        cancelado: Callable[[], bool] | None = None,
        forcar: bool = False,
    ) -> pd.DataFrame:
        """Baixa ano a ano o que ainda não estiver no cache. Retorna a série mensal do cache."""
        feitos = self.cache.anos_consultados(posto.codigo)
        ano_atual = date.today().year
        anos = [a for a in range(ano_ini, ano_fim + 1)
                if forcar or a >= ano_atual or feitos.get(a) != "ok"]
        passo = max(1, int(self.cfg.get("anos_por_consulta", 1)))
        blocos = [anos[i:i + passo] for i in range(0, len(anos), passo)]
        total = len(blocos)
        if not total:
            self.log(f"{posto.nome}: todos os anos já estão no computador (cache).")
        for i, bloco in enumerate(blocos, 1):
            if cancelado and cancelado():
                self.log("Coleta cancelada.")
                break
            a0, a1 = bloco[0], bloco[-1]
            if progresso:
                progresso(i, total, f"{posto.nome}: {a0}" + (f"–{a1}" if a1 != a0 else ""))
            try:
                df = self._consultar_e_ler(posto, a0, a1)
                if not df.empty:
                    self.cache.salvar_mensal(posto.codigo, df, "APAC")
                for a in bloco:
                    status = "ok" if (not df.empty and (df["ano"] == a).any()) else "vazio"
                    self.cache.marcar_consulta(posto.codigo, a, status)
                motivo = f"  ({self.ultimo_motivo})" if df.empty and self.ultimo_motivo else ""
                self.log(f"  {a0}{'–'+str(a1) if a1!=a0 else ''}: {len(df)} meses lidos{motivo}")
                self.ultimo_motivo = ""
            except Exception as e:
                for a in bloco:
                    self.cache.marcar_consulta(posto.codigo, a, "erro")
                self.log(f"  {a0}: erro — {e}")
                # se o motor caiu, recria na próxima
                try:
                    self.motor.fechar()
                except Exception:
                    pass
                self.motor = None
            time.sleep(float(self.cfg.get("pausa_entre_consultas_seg", 1.0)))
        return self.cache.mensal(posto.codigo)

    # ------------------------------------------------------------------ estratégias
    def _ler(self, html: str, a0: int, a1: int) -> pd.DataFrame:
        df = extrair_mensal(html, ano_padrao=a0 if a0 == a1 else None, codigo_posto=self._codigo_atual,
                            traco_zero=bool(self.cfg.get("traco_como_zero", True)))
        return df[(df["ano"] >= a0) & (df["ano"] <= a1)]

    def _tentar(self, m, posto: Posto, ini: date, fim: date, vis, a0: int, a1: int) -> pd.DataFrame:
        """Uma consulta + leitura. Trata código de posto trocado e registra o motivo quando vem vazio."""
        html = m.consultar(posto, ini, fim, vis)
        df = self._ler(html, a0, a1)
        if not df.empty:
            return df
        df2, info = self._ler_sem_codigo(html, a0, a1)
        if not df2.empty and len(set(info["codigos"])) == 1:
            self.log(f"  aviso: a APAC devolveu o código {info['codigos'][0]} para o posto {posto.codigo}; usando esses dados")
            return df2
        self.ultimo_motivo = motivo_vazio(info, posto.codigo)
        self._salvar_diagnostico(f"vazio_{posto.codigo}_{a0}_{m.nome}_{vis[1] if vis else 'padrao'}.html", html,
                                 f"{self.ultimo_motivo} | envio: {getattr(m, 'ultimo_envio', '')}")
        return df

    def _consultar_e_ler(self, posto: Posto, a0: int, a1: int) -> pd.DataFrame:
        """
        Usa a forma de consulta que já funcionou. Se vier vazio, tenta as outras visualizações no modo rápido e
        depois no modo navegador (só nos primeiros postos vazios, para não deixar a coleta lenta).
        """
        ini, fim = date(a0, 1, 1), min(date(a1, 12, 31), date.today())
        self._codigo_atual = posto.codigo
        vazio = pd.DataFrame(columns=["ano", "mes", "valor", "dias"])
        if self.estrategia:
            motor_nome, vis = self.estrategia
            df = self._tentar(self._motor(motor_nome), posto, ini, fim, vis, a0, a1)
            if not df.empty:
                return df
            if self.tentativas_extras >= 6:
                return df  # posto provavelmente sem dados mesmo
            self.tentativas_extras += 1
        motores = ["requests", "navegador"] if self.cfg.get("motor", "auto") == "auto" else [self.cfg["motor"]]
        for motor_nome in motores:
            if motor_nome == "navegador" and self.navegador_sem_sucesso >= 3:
                continue
            try:
                m = self._motor(motor_nome)
                for v in opcoes_visualizacao(m.form, self.cfg):
                    if self.estrategia == (motor_nome, v):
                        continue
                    df = self._tentar(m, posto, ini, fim, v, a0, a1)
                    if not df.empty:
                        if self.estrategia:
                            self.log(f"  ✔ este posto respondeu no modo {motor_nome}, visualização {v[1] if v else '-'}")
                        else:
                            self.estrategia = (motor_nome, v)
                            self.log(f"  ✔ forma de consulta que funcionou: modo {motor_nome}, visualização {v[1] if v else '-'}")
                        return df
                if motor_nome == "navegador":
                    self.navegador_sem_sucesso += 1
            except Exception as e:
                self.log(f"  tentativa ({motor_nome}) falhou: {str(e).splitlines()[0][:160]}")
                if motor_nome == "navegador":
                    self.navegador_sem_sucesso += 1
        return vazio

    def _ler_sem_codigo(self, html: str, a0: int, a1: int):
        info = inspecionar_resposta(html)
        df = extrair_mensal(html, ano_padrao=a0 if a0 == a1 else None, codigo_posto=None,
                            traco_zero=bool(self.cfg.get("traco_como_zero", True)))
        return df[(df["ano"] >= a0) & (df["ano"] <= a1)], info

    def _salvar_diagnostico(self, nome: str, html: str, extra: str = ""):
        pasta = DADOS_DIR / "diagnostico"
        pasta.mkdir(parents=True, exist_ok=True)
        if len(list(pasta.glob("*.html"))) >= 15:
            return
        nome = re.sub(r"[^\w.\-]+", "_", nome)
        (pasta / nome).write_text((f"<!-- {extra} -->\n" if extra else "") + html, encoding="utf-8")
        if self.motor and self.motor.form:
            (pasta / "formulario_detectado.txt").write_text(self.motor.form.resumo(), encoding="utf-8")
            if self.motor.form.html:
                (pasta / "pagina_formulario.html").write_text(self.motor.form.html, encoding="utf-8")

    def fechar(self):
        if self.motor:
            self.motor.fechar()
            self.motor = None
