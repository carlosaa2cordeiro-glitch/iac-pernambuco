# Site IAC Pernambuco — Índice de Anomalia de Chuva (dados APAC)

Site para consultar o histórico de chuva dos postos da APAC e calcular o **IAC** dos municípios de
Pernambuco por **bacia hidrográfica**, com planilha, gráficos e testes de tendência. Qualquer pessoa
acessa por um link, sem instalar nada.

**Abas:** Resumo · Planilha · IAC · Gráficos · Estatísticas e testes · Comparar cidades · Postos da APAC · Sobre o método.
Tudo pode ser baixado: planilha Excel (com fórmulas), CSV, gráficos em PNG/ZIP e a base completa.

## Como funciona

```
 APAC (site antigo)  ──►  coletor (coletar_dados.py)  ──►  pasta dados/  ──►  site (Streamlit)
                          roda 1x por semana                postos.csv          só lê os arquivos,
                          (GitHub ou PC do laboratório)     chuva_mensal.csv.gz por isso é rápido
```

O site **não** consulta a APAC a cada visita: ele lê a base guardada no próprio projeto. Assim fica
rápido, todos usam os mesmos dados e o grupo mantém uma cópia do histórico.

---

## Publicar o site (uma vez só, ~20 min)

### 1. Encher a base de dados
No Windows, dê dois cliques em **`ATUALIZAR_DADOS_WINDOWS.bat`**. Ele baixa o histórico de todos os
postos da APAC (na primeira vez leva cerca de 30–60 min; deixe rodando). No fim, a pasta `dados` terá
`postos.csv`, `chuva_mensal.csv.gz` e `atualizado.txt`.

### 2. Colocar o projeto no GitHub
1. Crie uma conta gratuita em <https://github.com> (de preferência com o e-mail da universidade).
2. Clique em **New repository** → nome, por exemplo, `iac-pernambuco` → marque **Public** → **Create repository**.
3. Na página do repositório, clique em **uploading an existing file** e **arraste todo o conteúdo desta
   pasta** (incluindo as pastas `app`, `dados`, `.github` e `.streamlit`). Não envie a pasta `.venv`.
4. Clique em **Commit changes**.

### 3. Publicar no Streamlit (gratuito)
1. Entre em <https://share.streamlit.io> e clique em **Continue with GitHub**.
2. **Create app** → **Deploy a public app from GitHub**.
3. Repository: `seu-usuario/iac-pernambuco` · Branch: `main` · Main file path: `streamlit_app.py`.
4. Em **App URL** escolha o endereço (ex.: `iac-pernambuco.streamlit.app`) → **Deploy**.

Pronto: em 2–3 minutos o site está no ar. Compartilhe o link com o grupo.

> O plano gratuito "dorme" depois de 12 h sem visitas; o primeiro acesso do dia leva ~30 s para acordar.

---

## Manter os dados atualizados

**Automático (GitHub):** o arquivo `.github/workflows/atualizar_dados.yml` roda o coletor toda segunda-feira
e publica os dados novos; o site se atualiza sozinho. Para ativar: no repositório, aba **Actions** →
**I understand my workflows, go ahead and enable them**. Para testar na hora: **Actions → Atualizar dados da
APAC → Run workflow**.

**Se o automático falhar** (os servidores do GitHub ficam fora do Brasil e a APAC pode recusar a conexão):
rode `ATUALIZAR_DADOS_WINDOWS.bat` num computador do laboratório e envie os três arquivos da pasta `dados`
para o GitHub (**pasta dados → Add file → Upload files → Commit**). O site atualiza em 1–2 minutos.

O coletor é incremental: só busca o que ainda não tem (e o ano corrente).

---

## Editar / adaptar

| O quê | Onde |
|---|---|
| Municípios de cada bacia | `dados/bacias.csv` (abre no Excel; colunas `bacia;municipio;insercao;vertente`) |
| Endereço da página da APAC, tratamento do "-" | `config.json` |
| Cálculo do IAC, testes | `app/calculos.py` |
| Gráficos | `app/graficos.py` |
| Planilha Excel | `app/planilha.py` |
| Telas do site | `streamlit_app.py` |

Qualquer alteração enviada ao GitHub aparece no site em 1–2 minutos.

**Testar no próprio computador antes de publicar:**
```
pip install -r requirements.txt
streamlit run streamlit_app.py
```

## Páginas do site

- **Visão geral** — listras de chuva do estado (IAC médio por ano), mapa de calor por bacia e anos extremos com a fase do ENSO.
- **Município** — IAC anual, chuva anual com tendência de Sen, climatologia com a quadra chuvosa e mapa de calor mensal.
- **Bacia** — IAC de todos os municípios da bacia e ranking.
- **Clima e hidrologia** — SPI (1, 3, 6 e 12 meses), eventos de seca, concentração da chuva (PCI) e relação com El Niño/La Niña (índice RONI/ONI da NOAA).
- **Dados e planilha** — tabela mensal e a planilha Excel completa.
- **Postos** e **Método**.

## Completar um posto com outro (ex.: Inajá)

Na barra lateral, abra **Postos usados** e escolha **Posto principal + complementares**:

1. **Posto principal** — o posto cuja série você quer usar (ex.: Inajá (CHESF) (33)).
2. **Completar as falhas com** — os postos que emprestam os dados que faltam, em ordem de prioridade
   (ex.: Inajá (149)). O 1º da lista é usado primeiro; o que ele não tiver vem do 2º, e assim por diante.
3. **O que completar** — *Mês a mês* (só os meses em falha) ou *Ano inteiro* (troca o ano todo quando o principal não o tem completo).
4. **Ajustar pela razão das médias** (opcional) — multiplica o valor emprestado pela razão entre as médias anuais dos dois postos nos anos em comum (método da razão normal; precisa de 5 anos em comum).

Os valores emprestados aparecem coloridos na tabela do site e na planilha (com comentário dizendo de qual posto vieram); a coluna **Fonte dos dados** da aba IAC resume, ano a ano, de onde veio cada valor.

## A planilha Excel

Segue o modelo do projeto (planilha IAC de Arcoverde/INMET):

| Aba | Conteúdo |
|---|---|
| IAC-anual | Código, Posto, Ano, Janeiro a Dezembro, Meses com dado, SOMA, Média de jan a dez, Anomalia, IAC e Classe de intensidade; parâmetros do IAC (colunas W:X) e série crescente/decrescente (Z:AB) |
| Dados do Posto | espelho dos dados mensais com o total anual e a análise decadal |
| Gráfico IAC | gráfico de colunas do IAC anual |
| Classes, Estatísticas, Testes | frequência das classes, estatística da chuva anual (anos completos) e climatologia, Mann-Kendall/Sen/Pettitt |
| Postos | dados originais de cada posto, quando a série junta mais de um |
| Leia-me | localidade, composição da série, método e legenda de cores |

Tudo é fórmula: se corrigir um valor (números azuis) ou mudar o mínimo de meses (célula amarela X3), o resto recalcula.
O IAC usa a média dos meses com dado no ano (coluna R); com o mínimo de 12 meses isso equivale ao total anual.

## Método (resumo)
- IAC (Rooy, 1965): positivo `3(N−N̄)/(M̄−N̄)`; negativo `−3(N−N̄)/(X̄−N̄)`; M̄/X̄ = média dos 10 maiores/menores totais anuais.
- Classes (Freitas, 2005; Araújo et al., 2009): ≥ 4 extremamente úmido · 2 a 4 muito úmido · 0 a 2 úmido · 0 a −2 seco · −2 a −4 muito seco · ≤ −4 extremamente seco.
- Mann-Kendall, declividade de Sen e Pettitt (5%) sobre a chuva anual.
- "-" na tabela da APAC = nenhum dia com chuva > 0 no mês → conta como 0 mm; ano com os 12 meses em "-" fica sem dado
  (mude `traco_como_zero` no `config.json` se preferir tratar como falha).
- Cidade com vários postos: média mês a mês dos postos marcados.

## Créditos
Dados: APAC — Agência Pernambucana de Águas e Clima. Ao publicar resultados, cite a APAC como fonte.
