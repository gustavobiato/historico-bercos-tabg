"""
Coletor de manobras da Praticagem RJ e histórico de ocupação de berços.

A cada execução:
  1. baixa https://praticagem-rj.com.br/ e lê as tabelas de manobras de cada área;
  2. guarda as manobras que saem de (De) ou entram em (Para) um berço monitorado;
  3. acrescenta a leitura em data/observacoes.csv (log bruto);
  4. atualiza data/manobras.csv (uma linha por manobra; vale sempre o horário
     mais recente publicado) e registra cada mudança em data/alteracoes.csv;
  5. reconstrói a linha do tempo de cada berço (um navio por vez) e gera
     data/ocupacao_bercos.csv (períodos de atracação) e data/situacao_bercos.csv
     (foto atual de cada berço).

Regras de berço (aplicadas a qualquer berço monitorado):
  - Só um navio atracado por berço por vez.
  - Manobra com Para = berço (E, ou M vindo de outro berço) ocupa o berço;
    manobra com De = berço (S, ou M para outro berço) libera o berço.
  - Se aparece uma nova entrada no berço sem a saída do navio anterior antes,
    o navio anterior provavelmente não entrou (troca de navio).

Se a página não puder ser lida ou o layout mudar, salva o HTML em debug/ e
termina com erro para o GitHub Actions avisar por e-mail.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------- configuração
URL = os.environ.get("PRATICAGEM_URL", "https://praticagem-rj.com.br/")
# Lista de berços monitorados, ou "*" para todos os berços da(s) área(s).
_BERCOS = os.environ.get("BERCOS", "PP-1,PP-2,PS-1,PS-2,I REDONDA,I COMPRIDA,PG-1,PG-2").strip()
TODOS_BERCOS = _BERCOS == "*"
BERCOS_ORDEM = [] if TODOS_BERCOS else [b.strip().upper() for b in _BERCOS.split(",") if b.strip()]
BERCOS_ALVO = set(BERCOS_ORDEM)
# Locais que NÃO são berço (usado só com BERCOS="*"). Ajuste conforme os
# códigos que aparecerem no site.
NAO_BERCOS = {s.strip().upper() for s in os.environ.get(
    "NAO_BERCOS", "FUND,FUNDEIO,FUNDEADOURO,BARRA,MAR,AREA,ESPERA").split(",")}
# Área(s) do site a considerar. Vazio = todas.
AREAS_ALVO = [a.strip() for a in
              os.environ.get("AREAS", "GUANABARA").split(",") if a.strip()]

# Leituras seguidas sem a manobra na página para considerá-la fora da lista
# (evita falso "sumiu" por oscilação momentânea do site).
LEITURAS_AUSENTE_PARA_ENCERRAR = int(os.environ.get("LEITURAS_AUSENTE", "2"))
# Saiu da lista a partir de (POB - tolerância) => realizada; antes => cancelada.
TOLERANCIA_REALIZADA = timedelta(hours=1)
# Manobra que saiu da lista ANTES do POB e volta em até este prazo é reaberta.
JANELA_REABERTURA = timedelta(hours=48)
# Mesma manobra publicada com berço diferente (troca de berço do mesmo navio).
JANELA_TROCA_BERCO = timedelta(hours=48)
# Liga manobra cancelada ao navio que entrou no mesmo berço com POB próximo.
JANELA_SUBSTITUICAO = timedelta(hours=12)

NA_LISTA, FORA_DA_LISTA = "na lista", "saiu da lista"
PROGRAMADA = "programada"
REALIZADA_PROVAVEL = "realizada (provável)"
REALIZADA_CONFIRMADA = "realizada (confirmada pela saída)"
CANCELADA = "cancelada (provável)"
TROCA_NAVIO = "não realizada – troca de navio"

TZ = ZoneInfo("America/Sao_Paulo")
RAIZ = Path(__file__).resolve().parent
DIR_DADOS = RAIZ / "data"
DIR_DEBUG = RAIZ / "debug"
ARQ_OBS = DIR_DADOS / "observacoes.csv"
ARQ_MANOBRAS = DIR_DADOS / "manobras.csv"
ARQ_ALTERACOES = DIR_DADOS / "alteracoes.csv"
ARQ_OCUPACAO = DIR_DADOS / "ocupacao_bercos.csv"
ARQ_SITUACAO = DIR_DADOS / "situacao_bercos.csv"
ARQ_BARRA = DIR_DADOS / "restricoes_barra.csv"
# Navios já atracados quando a coleta começou (informado manualmente): berco,navio,imo,desde
ARQ_INICIAIS = DIR_DADOS / "ocupacoes_iniciais.csv"

USER_AGENT = ("Mozilla/5.0 (compatible; historico-bercos-tabg/1.0; "
              "coleta a cada 15 min para registro histórico)")

MAPA_COLUNAS = {
    "POB": "pob", "NAVIO": "navio", "CAL": "cal", "LOA": "loa",
    "BOCA": "boca", "DWT": "dwt", "GT": "gt", "M": "movimento",
    "DE": "de", "BD_DE": "bd_de", "CANAL": "canal", "PARA": "para",
    "BD_PARA": "bd_para", "CTB": "ctb", "RB": "rb", "EMP.RB": "emp_rb",
    "AGENCIA": "agencia",
}

CAMPOS_OBS = ["lido_em", "area", "status_area", "pob", "pob_iso", "navio",
              "imo", "mmsi", "movimento", "de", "bd_de", "canal", "para",
              "bd_para", "berco_saida", "berco_entrada", "cal", "loa", "boca",
              "dwt", "gt", "ctb", "rb", "emp_rb", "agencia", "rebocadores",
              "rebocadores_detalhe"]

CAMPOS_MANOBRAS = ["id", "situacao", "motivo", "situacao_lista", "navio",
                   "imo", "mmsi", "movimento", "de", "para", "berco_saida",
                   "berco_entrada", "pob_inicial", "pob_final",
                   "n_reprogramacoes", "primeira_leitura", "ultima_leitura",
                   "n_leituras", "leituras_ausente", "saiu_da_lista_em",
                   "substituida_por", "substitui", "cal", "loa", "boca",
                   "dwt", "gt", "rb", "emp_rb", "agencia", "rebocadores",
                   "rebocadores_detalhe"]

CAMPOS_ALTERACOES = ["lido_em", "id", "navio", "movimento", "tipo", "campo",
                     "valor_anterior", "valor_novo"]

CAMPOS_OCUPACAO = ["berco", "navio", "imo", "entrada_pob", "entrada_situacao",
                   "saida_pob", "saida_situacao", "horas_atracado",
                   "id_entrada", "id_saida", "observacao"]

# Um período por combinação situação + "desde" + detalhes publicada pelo site.
CAMPOS_BARRA = ["area", "situacao", "desde", "detalhes", "inicio", "fim",
                "primeira_leitura", "ultima_leitura", "n_leituras"]

CAMPOS_SITUACAO = ["atualizado_em", "berco", "status", "navio", "desde",
                   "saida_prevista", "proxima_entrada_navio",
                   "proxima_entrada_pob"]

CAMPOS_MONITORADOS = ["pob_final", "navio", "de", "para", "cal", "rb",
                      "emp_rb", "agencia", "rebocadores"]

RE_POB = re.compile(r"^\s*(\d{2})/(\d{2})\s+(\d{2}):(\d{2})")
RE_IMO = re.compile(r"IMO\D{0,5}(\d{7})")
RE_MMSI = re.compile(r"MMSI\D{0,5}(\d{9})")
# Código de berço: 2-3 letras + número, com ou sem espaço/hífen ("PS1", "PS 1", "PS-1", "ir 1")
RE_BERCO = re.compile(r"^([A-Z]{2,3})\s*[-–—_.]?\s*0*(\d{1,2})$")
RE_BARRA = re.compile(r"BARRA\s+(ABERTA|RESTRITA|FECHADA)"
                      r"(?:\s+DESDE\s+(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2}))?\s*(.*)",
                      re.I | re.S)
RE_AREA = re.compile(r"^(BA[IÍ]A D[EO] [A-ZÀ-Ú]+|PORTO D[OEA]S? [A-ZÀ-Ú0-9 \-]+?)"
                     r"(?=\s+(?:BARRA|NENHUMA|$)|$)")


# ---------------------------------------------------------------- utilidades
def sem_acento(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", txt or "")
                   if unicodedata.category(c) != "Mn")


def limpa(txt: str) -> str:
    return re.sub(r"\s+", " ", txt or "").strip()


def agora() -> datetime:
    return datetime.now(TZ).replace(microsecond=0)


def dt(txt: str) -> datetime | None:
    return datetime.fromisoformat(txt) if txt else None


def pob_para_datetime(pob: str, ref: datetime) -> datetime | None:
    """'28/11 17:00' -> datetime, inferindo o ano pela data de leitura."""
    m = RE_POB.match(pob or "")
    if not m:
        return None
    dia, mes, hh, mm = map(int, m.groups())
    try:
        d = datetime(ref.year, mes, dia, hh, mm, tzinfo=TZ)
    except ValueError:
        return None
    if d - ref > timedelta(days=180):
        d = d.replace(year=ref.year - 1)
    elif ref - d > timedelta(days=180):
        d = d.replace(year=ref.year + 1)
    return d


# Berços das ilhas não têm número: "I COMPRIDA" e "I REDONDA". Os códigos antigos
# (IC-1, IR-1) e "ILHA ..." continuam aceitos como apelidos.
BERCO_I_COMPRIDA = "I COMPRIDA"
BERCO_I_REDONDA = "I REDONDA"
RE_I_COMPRIDA = re.compile(r"^(?:I(?:LHA)?\.?\s*COMPRIDA(?:\s*-?\s*\d+)?|IC\s*-?\s*0*1)$")
RE_I_REDONDA = re.compile(r"^(?:I(?:LHA)?\.?\s*REDONDA(?:\s*-?\s*\d+)?|IR\s*-?\s*0*1)$")


def local(txt: str) -> str:
    """Normaliza o código de um local: 'PP 1'/'pp1' -> 'PP-1'; 'I. Comprida' -> 'I COMPRIDA'; 'IR-1'/'Ilha Redonda' -> 'I REDONDA'."""
    t = sem_acento(limpa(txt)).upper()
    if RE_I_COMPRIDA.match(t):
        return BERCO_I_COMPRIDA
    if RE_I_REDONDA.match(t):
        return BERCO_I_REDONDA
    m = RE_BERCO.match(t)
    return f"{m.group(1)}-{m.group(2)}" if m else t


def berco(txt: str) -> str:
    """Retorna o código do berço se o local for um berço monitorado; senão ''."""
    b = local(txt)
    if not b:
        return ""
    if TODOS_BERCOS:
        return "" if any(b == n or b.startswith(n + " ") for n in NAO_BERCOS) else b
    return b if b in BERCOS_ALVO else ""


def texto_com_atributos(tag) -> str:
    partes = [tag.get_text(" ")]
    for t in [tag, *tag.find_all(True)]:
        for k, v in t.attrs.items():
            if k == "title" or k.startswith("data-"):
                partes.append(" ".join(v) if isinstance(v, list) else str(v))
    return limpa(" ".join(partes))


def texto_proprio(tr) -> str:
    """Texto da linha SEM as tabelas aninhadas dentro dela.

    No site, a linha de cabeçalho de cada área envolve a tabela de manobras;
    sem isso o status da barra viria com todos os navios da área junto.
    """
    copia = BeautifulSoup(str(tr), "html.parser")
    for t in copia.find_all("table"):
        t.decompose()
    texto = limpa(copia.get_text(" "))
    # Segurança extra: corta no cabeçalho da tabela de manobras, se vier junto
    return re.split(r"\s+POB\s+Navio\b", texto, maxsplit=1)[0].strip()


def texto_celula(cel) -> str:
    """Texto de uma célula SEM tabelas aninhadas.

    Algumas células (ex.: RB) trazem dentro uma tabela com os rebocadores
    designados, suas tração e bolinhas de status. Isso não pertence aos dados
    da manobra e, se entrasse, geraria falsas 'alterações'.
    """
    copia = BeautifulSoup(str(cel), "html.parser")
    for t in copia.find_all("table"):
        t.decompose()
    texto = limpa(copia.get_text(" "))
    # Segurança extra, caso a estrutura mude: corta no início da lista de reboque
    return re.split(r"\s*REBOCADOR\s+FAINAS\b", texto, maxsplit=1)[0].strip()


RE_CAB_REB = re.compile(r"^\s*REBOCADOR\s+FAINAS(?:\s+\d\s+[A-ZÇÃ]{2,4})*\s*", re.I)
RE_REB = re.compile(r"(?P<nome>[^\[\]()]+?)\s*\[(?P<tracao>\d+(?:[.,]\d+)?)\]\s*"
                    r"(?:\((?P<tipo>[^)]*)\))?\s*(?P<status>(?:[^\w\s\[\]()][\ufe0f\u200d]*\s*)*)")
RE_SIMBOLO = re.compile(r"[^\w\s\[\]()][\ufe0f\u200d]*")
FAINAS = ["ATR", "DES", "PON", "NAV"]


RE_NOME_REB = re.compile(r"(?P<nome>[^\[\]()]+?)\s*\[(?P<tracao>\d+(?:[.,]\d+)?)\]\s*"
                         r"(?:\((?P<tipo>[^)]*)\))?")


def cor_faina(td) -> str:
    """Cor do status da faina, definida no site por classe CSS (o símbolo é o mesmo)."""
    classes = " ".join(
        c for el in [td, *td.find_all(True)] for c in (el.get("class") or [])).lower()
    if "verde" in classes:
        return "verde"
    if "vermelho" in classes:
        return "vermelho"
    return ""


def extrair_rebocadores(cel) -> list[dict]:
    """Rebocadores designados, a partir da tabela aninhada na célula RB.

    Cada linha da tabela do site: 'SAAM PATAXÓ [52,81] (AZ)' + 4 células de
    faina (1 ATR, 2 DES, 3 PON, 4 NAV), cujo status é a COR do símbolo
    (classes SimboloFainaVerde / SimboloFainaVermelho). Linhas com a classe
    'linhaVermelha' são destacadas pelo site.
    """
    saida = []
    for tr in cel.find_all("tr"):
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 2:
            continue
        m = RE_NOME_REB.match(limpa(tds[0].get_text(" ")))
        if not m or not limpa(m.group("nome")):
            continue
        classes_tr = " ".join(tr.get("class") or []).lower()
        saida.append(dict(
            nome=limpa(m.group("nome")), tracao=m.group("tracao"),
            tipo=limpa(m.group("tipo") or ""),
            fainas=[cor_faina(td) for td in tds[1:1 + len(FAINAS)]],
            destaque="vermelha" in classes_tr, titulo=limpa(tr.get("title") or "")))
    return saida or extrair_rebocadores_por_texto(cel)


def extrair_rebocadores_por_texto(cel) -> list[dict]:
    """Plano B, se a estrutura de tabela do site mudar: lê o texto corrido
    ('SAAM PATAXÓ [52,81] (AZ) ⚪ ⚪ ⚪ ⚪ ...'). Sem as cores, o status das
    fainas fica vazio."""
    texto = RE_CAB_REB.sub("", limpa(cel.get_text(" ")))
    saida = []
    for m in RE_REB.finditer(texto):
        nome = limpa(m.group("nome"))
        if nome:
            saida.append(dict(nome=nome, tracao=m.group("tracao"),
                              tipo=limpa(m.group("tipo") or ""),
                              fainas=[""] * len(FAINAS), destaque=False, titulo=""))
    return saida


def nomes_cabecalho(cels) -> list[str]:
    nomes, anterior = [], ""
    for c in cels:
        n = sem_acento(limpa(c.get_text(" "))).upper()
        if n == "BD" and anterior in ("DE", "PARA"):
            n = f"BD_{anterior}"
        nomes.append(n)
        if n in ("DE", "PARA"):
            anterior = n
    return nomes


def nome_navio(txt: str) -> str:
    """Remove a ficha e o nome repetido: 'RIO GRANDE RIO GRANDE IMO ...' -> 'RIO GRANDE'."""
    nome = re.split(r"\s+IMO\b", limpa(txt))[0].strip()
    m = re.fullmatch(r"(.+?)\s+\1", nome)
    return m.group(1) if m else nome


def chave_navio(r: dict) -> str:
    return r.get("imo") or sem_acento(r.get("navio", "")).upper()


def inc(r: dict, campo: str) -> None:
    r[campo] = str(int(r.get(campo) or 0) + 1)


# ---------------------------------------------------------------- leitura
def baixar_pagina() -> str:
    resp = requests.get(URL, headers={"User-Agent": USER_AGENT}, timeout=60)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or resp.encoding
    return resp.text


def extrair_manobras(html: str, lido_em: datetime) -> tuple[list[dict], int]:
    """Retorna (manobras ligadas a berços monitorados, nº de tabelas lidas)."""
    soup = BeautifulSoup(html, "html.parser")
    area, status_area, cabecalho = None, "", None
    n_cabecalhos, resultado = 0, []

    for tr in soup.find_all("tr"):
        cels = tr.find_all(["td", "th"], recursive=False)
        if not cels:
            continue
        primeira = limpa(cels[0].get_text(" "))
        texto_linha = limpa(tr.get_text(" "))

        m_area = RE_AREA.match(texto_linha.upper())
        if m_area and not RE_POB.match(primeira):
            area = limpa(m_area.group(1))
            status_area = limpa(texto_proprio(tr)[len(m_area.group(1)):])
            cabecalho = None
            continue

        nomes = nomes_cabecalho(cels)
        if "POB" in nomes and "NAVIO" in nomes:
            cabecalho = nomes
            n_cabecalhos += 1
            continue

        if cabecalho is None or not RE_POB.match(primeira):
            continue
        if AREAS_ALVO and area and not any(
                sem_acento(a).upper() in sem_acento(area).upper() for a in AREAS_ALVO):
            continue

        reg = {c: "" for c in CAMPOS_OBS}
        for nome, cel in zip(cabecalho, cels):
            if col := MAPA_COLUNAS.get(nome):
                reg[col] = texto_celula(cel)
                if col == "rb" and cel.find("table"):
                    tugs = extrair_rebocadores(cel)
                    reg["rebocadores"] = ", ".join(t["nome"] for t in tugs)
                    reg["rebocadores_detalhe"] = (
                        json.dumps(tugs, ensure_ascii=False) if tugs else "")
        completo = texto_com_atributos(tr)
        reg["navio"] = nome_navio(reg["navio"])
        if m := RE_IMO.search(completo):
            reg["imo"] = m.group(1)
        if m := RE_MMSI.search(completo):
            reg["mmsi"] = m.group(1)
        reg["movimento"] = reg["movimento"].upper()

        reg["berco_saida"], reg["berco_entrada"] = berco(reg["de"]), berco(reg["para"])
        if not (reg["berco_saida"] or reg["berco_entrada"]):
            continue

        # Registro das células brutas no log da execução (diagnóstico de layout)
        print("CELULAS:", " | ".join(f"{n}={texto_celula(c)[:40]}"
                                     for n, c in zip(cabecalho, cels)))
        pob = pob_para_datetime(reg["pob"], lido_em)
        reg.update(lido_em=lido_em.isoformat(), area=area or "",
                   status_area=status_area, pob_iso=pob.isoformat() if pob else "")
        resultado.append(reg)

    return resultado, n_cabecalhos


# ---------------------------------------------------------------- arquivos
def ler_csv(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    with caminho.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def gravar_csv(caminho: Path, campos: list[str], linhas: list[dict]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(linhas)


def migrar_cabecalho(caminho: Path, campos: list[str]) -> bool:
    """Se o cabeçalho do arquivo ficou para trás (campo novo no código), reescreve o arquivo alinhado.

    Linhas com o nº de colunas do código foram gravadas na ordem de `campos`; as antigas são
    mapeadas pelos nomes do cabeçalho velho. Retorna True se reescreveu.
    """
    if not caminho.exists():
        return False
    with caminho.open(newline="", encoding="utf-8") as f:
        leitor = csv.reader(f)
        cab = next(leitor, None)
        antigas = list(leitor)
    if cab is None or cab == campos:
        return False
    novas = []
    for r in antigas:
        if len(r) == len(campos):
            novas.append(r)
        else:
            d = dict(zip(cab, r))
            novas.append([d.get(c, "") for c in campos])
    with caminho.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(campos)
        w.writerows(novas)
    return True


def acrescentar_csv(caminho: Path, campos: list[str], linhas: list[dict]) -> None:
    if not linhas:
        return
    migrar_cabecalho(caminho, campos)
    novo = not caminho.exists()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore", restval="")
        if novo:
            w.writeheader()
        w.writerows(linhas)


def acrescentar_observacoes(obs: list[dict]) -> None:
    acrescentar_csv(ARQ_OBS, CAMPOS_OBS, obs)


# ---------------------------------------------------------------- manobras
def pode_reabrir(m: dict, lido_em: datetime) -> bool:
    """Manobra fora da lista volta a valer se saiu ANTES do POB (foi retirada,
    não realizada) e reaparece dentro da janela."""
    if m["situacao_lista"] == NA_LISTA:
        return True
    return (saiu_antes_do_pob(m)
            and lido_em - dt(m["ultima_leitura"]) <= JANELA_REABERTURA)


def saiu_antes_do_pob(m: dict) -> bool:
    """Já estava fora da lista numa leitura feita antes de (POB - tolerância).

    Usa a primeira leitura SEM a manobra (e não a última COM ela): se o GitHub
    atrasar ou pular execuções, a manobra não é tomada por cancelada só porque
    houve um intervalo grande entre leituras.
    """
    pob, saiu = dt(m["pob_final"]), dt(m["saiu_da_lista_em"])
    return pob is not None and saiu is not None and saiu < pob - TOLERANCIA_REALIZADA


def mesma_manobra(m: dict, o: dict) -> bool:
    return (chave_navio(m) == chave_navio(o) and m["movimento"] == o["movimento"]
            and m["berco_saida"] == o["berco_saida"]
            and m["berco_entrada"] == o["berco_entrada"])


def atualizar_manobras(obs: list[dict], lido_em: datetime) -> tuple[list[dict], list[dict]]:
    manobras = ler_csv(ARQ_MANOBRAS)
    alteracoes: list[dict] = []
    vistos: set = set()

    def registra(m, tipo, campo="", antes="", depois=""):
        alteracoes.append(dict(lido_em=lido_em.isoformat(), id=m["id"],
                               navio=m["navio"], movimento=m["movimento"],
                               tipo=tipo, campo=campo,
                               valor_anterior=antes, valor_novo=depois))

    def disponiveis():
        return [m for m in manobras if m["id"] not in vistos and pode_reabrir(m, lido_em)]

    pendentes = []
    # 1ª passada: mesmo navio + movimento + berço. Vale o horário mais recente
    # publicado, qualquer que seja a diferença (atrasou ou antecipou).
    for o in obs:
        alvo = next((m for m in disponiveis() if mesma_manobra(m, o)), None)
        (pendentes.append(o) if alvo is None else aplicar(alvo, o, registra, vistos))

    # 2ª passada: mesmo navio + movimento com berço diferente, cuja publicação
    # anterior não apareceu mais => troca de berço do mesmo navio.
    for o in pendentes:
        pob_o = dt(o["pob_iso"])
        alvo = next((m for m in disponiveis()
                     if chave_navio(m) == chave_navio(o)
                     and m["movimento"] == o["movimento"]
                     and (not pob_o or not m["pob_final"]
                          or abs(dt(m["pob_final"]) - pob_o) <= JANELA_TROCA_BERCO)), None)
        if alvo is None:
            alvo = {c: "" for c in CAMPOS_MANOBRAS}
            alvo.update(id=f"{chave_navio(o)}_{o['movimento']}_"
                           f"{(o['pob_iso'] or o['lido_em'])[:16]}",
                        pob_inicial=o["pob_iso"], primeira_leitura=o["lido_em"],
                        n_reprogramacoes="0", n_leituras="0")
            manobras.append(alvo)
            registra(alvo | {"navio": o["navio"], "movimento": o["movimento"]},
                     "nova manobra", "pob_final", "", o["pob_iso"])
        else:
            registra(alvo, "troca de berço", "berco",
                     f"{alvo['berco_saida']}→{alvo['berco_entrada']}",
                     f"{o['berco_saida']}→{o['berco_entrada']}")
        aplicar(alvo, o, registra, vistos)

    # Manobras na lista que não apareceram nesta leitura
    for m in manobras:
        if m["situacao_lista"] != NA_LISTA or m["id"] in vistos:
            continue
        inc(m, "leituras_ausente")
        if m["leituras_ausente"] == "1":
            m["saiu_da_lista_em"] = lido_em.isoformat()
        if int(m["leituras_ausente"]) >= LEITURAS_AUSENTE_PARA_ENCERRAR:
            m["situacao_lista"] = FORA_DA_LISTA
            registra(m, "saiu da lista", "situacao_lista", NA_LISTA, FORA_DA_LISTA)

    return manobras, alteracoes


def aplicar(alvo: dict, o: dict, registra, vistos: set) -> None:
    """Copia a observação para a manobra registrando o que mudou."""
    if alvo.get("situacao_lista") == FORA_DA_LISTA:
        registra(alvo, "voltou à lista", "situacao_lista", FORA_DA_LISTA, NA_LISTA)
    novo = dict(o, pob_final=o["pob_iso"])
    for c in CAMPOS_MONITORADOS:
        antes, depois = alvo.get(c, ""), novo.get(c, "")
        primeira_vez = alvo.get("n_leituras", "0") == "0"
        if primeira_vez or not depois or antes == depois:
            continue
        if c in ("de", "para") and local(antes) == local(depois):
            continue
        if c == "pob_final":
            inc(alvo, "n_reprogramacoes")
            tipo = ("reprogramação (adiada)" if dt(depois) > dt(antes)
                    else "reprogramação (antecipada)")
        elif c == "navio":
            tipo = "correção do nome do navio"
        elif c == "rebocadores":
            tipo = "rebocadores designados"
        elif c in ("de", "para"):
            continue                       # já registrado como troca de berço
        else:
            tipo = "alteração de dado"
        registra(alvo, tipo, c, antes, depois)
    for c in ("navio", "imo", "mmsi", "movimento", "de", "para", "berco_saida",
              "berco_entrada", "cal", "loa", "boca", "dwt", "gt", "rb",
              "emp_rb", "agencia", "rebocadores", "rebocadores_detalhe"):
        if o.get(c) or c in ("berco_saida", "berco_entrada"):
            alvo[c] = o.get(c, "")
    if o["pob_iso"]:
        alvo["pob_final"] = o["pob_iso"]   # vale sempre a publicação mais recente
    alvo.update(situacao_lista=NA_LISTA, leituras_ausente="0",
                saiu_da_lista_em="", ultima_leitura=o["lido_em"])
    inc(alvo, "n_leituras")
    vistos.add(alvo["id"])


# ---------------------------------------------------------------- berços
def situacao_base(m: dict) -> str:
    if m["situacao_lista"] == NA_LISTA:
        return PROGRAMADA
    return CANCELADA if saiu_antes_do_pob(m) else REALIZADA_PROVAVEL


def analisar_bercos(manobras: list[dict], lido_em: datetime) -> tuple[list[dict], list[dict]]:
    """Reconstrói a linha do tempo de cada berço a partir de todo o histórico.

    Recalculado do zero a cada execução: se uma informação nova chegar
    (ex.: a saída de um navio), as conclusões anteriores são corrigidas.
    """
    for m in manobras:
        m.update(situacao=situacao_base(m), motivo="", substituida_por="", substitui="")

    eventos: dict[str, list] = {}
    for m in manobras:
        pob = dt(m["pob_final"])
        if pob is None or m["situacao"] == CANCELADA:
            continue
        if m["berco_saida"]:
            eventos.setdefault(m["berco_saida"], []).append((pob, 0, "S", m))
        if m["berco_entrada"]:
            eventos.setdefault(m["berco_entrada"], []).append((pob, 1, "E", m))

    iniciais = {local(r["berco"]): r for r in ler_csv(ARQ_INICIAIS) if r.get("berco")}

    ocupacao, situacao = [], []
    for b in sorted(set(eventos) | set(iniciais)):
        ocupante = None                      # manobra de entrada do navio no berço
        periodos = []
        if b in iniciais:                    # navio já atracado no início da coleta
            ini = iniciais[b]
            ocupante = dict(navio=ini["navio"], imo=ini.get("imo", ""), situacao=REALIZADA_CONFIRMADA,
                            id="", _inicial=True)
            periodos.append(dict(berco=b, navio=ini["navio"], imo=ini.get("imo", ""),
                                 entrada_pob=ini["desde"], entrada_situacao="já atracado no início da coleta",
                                 observacao="já atracado quando a coleta começou (informado)"))
        for pob, _, tipo, m in sorted(eventos.get(b, []), key=lambda e: (e[0], e[1])):
            if tipo == "E":
                if ocupante and ocupante.get("_inicial") and chave_navio(ocupante) != chave_navio(m):
                    # O atracado inicial deixou o berço sem a saída ter sido lida.
                    periodos[-1].update(saida_pob=m["pob_final"], saida_situacao="saída não registrada")
                    ocupante = None
                if ocupante and chave_navio(ocupante) != chave_navio(m):
                    # Nova entrada sem saída do anterior => anterior não entrou.
                    ocupante.update(situacao=TROCA_NAVIO, substituida_por=m["navio"],
                                    motivo=f"nova entrada de {m['navio']} no {b} "
                                           f"sem saída de {ocupante['navio']}")
                    m["substitui"] = ocupante["navio"]
                    periodos.pop()
                elif ocupante:
                    ocupante.update(situacao=TROCA_NAVIO,
                                    motivo="entrada repetida do mesmo navio; vale a mais recente")
                    periodos.pop()
                ocupante = m
                periodos.append(dict(berco=b, navio=m["navio"], imo=m["imo"],
                                     entrada_pob=m["pob_final"], id_entrada=m["id"],
                                     entrada_situacao=m["situacao"]))
            else:  # saída
                if ocupante and chave_navio(ocupante) == chave_navio(m):
                    if ocupante["situacao"] == REALIZADA_PROVAVEL:
                        ocupante["situacao"] = REALIZADA_CONFIRMADA
                    p = periodos[-1]
                    if not ocupante.get("_inicial"):
                        p["entrada_situacao"] = ocupante["situacao"]
                elif ocupante is None:
                    p = dict(berco=b, navio=m["navio"], imo=m["imo"],
                             observacao="já estava atracado antes do início da coleta")
                    periodos.append(p)
                elif ocupante.get("_inicial"):
                    periodos[-1].update(saida_pob=m["pob_final"], saida_situacao="saída não registrada")
                    p = dict(berco=b, navio=m["navio"], imo=m["imo"],
                             observacao="já estava atracado; entrada não registrada")
                    periodos.append(p)
                else:
                    # Sai um navio diferente do esperado: o esperado não entrou.
                    ocupante.update(situacao=TROCA_NAVIO,
                                    motivo=f"saída de {m['navio']} do {b} com "
                                           f"{ocupante['navio']} previsto no berço")
                    periodos.pop()
                    p = dict(berco=b, navio=m["navio"], imo=m["imo"],
                             observacao="já estava atracado; entrada não registrada")
                    periodos.append(p)
                p.update(saida_pob=m["pob_final"], saida_situacao=m["situacao"],
                         id_saida=m["id"])
                if p.get("entrada_pob"):
                    horas = (dt(p["saida_pob"]) - dt(p["entrada_pob"])).total_seconds() / 3600
                    p["horas_atracado"] = f"{horas:.1f}"
                ocupante = None
        ocupacao += periodos
        situacao.append(foto_berco(b, periodos, lido_em))

    # Liga cada manobra cancelada ao navio que entrou no mesmo berço depois
    for m in manobras:
        if m["situacao"] != CANCELADA or not m["berco_entrada"] or not m["pob_final"]:
            continue
        cands = [n for n in manobras
                 if n is not m and n["berco_entrada"] == m["berco_entrada"]
                 and n["situacao"] != CANCELADA and chave_navio(n) != chave_navio(m)
                 and n["pob_final"]
                 and abs(dt(n["pob_final"]) - dt(m["pob_final"])) <= JANELA_SUBSTITUICAO]
        if cands:
            n = min(cands, key=lambda n: abs(dt(n["pob_final"]) - dt(m["pob_final"])))
            m["substituida_por"] = n["navio"]
            n["substitui"] = n["substitui"] or m["navio"]
            m["motivo"] = f"saiu da lista antes do POB; {n['navio']} programado no lugar"

    return ocupacao, situacao


def foto_berco(b: str, periodos: list[dict], lido_em: datetime) -> dict:
    foto = dict(atualizado_em=lido_em.isoformat(), berco=b, status="livre")
    for p in periodos:
        ent = dt(p.get("entrada_pob", ""))
        sai = dt(p.get("saida_pob", ""))
        if (ent is None or ent <= lido_em) and (sai is None or sai > lido_em):
            foto.update(status="ocupado", navio=p["navio"], desde=p.get("entrada_pob", ""),
                        saida_prevista=p.get("saida_pob", ""))
        elif ent and ent > lido_em and not foto.get("proxima_entrada_navio"):
            foto.update(proxima_entrada_navio=p["navio"], proxima_entrada_pob=p["entrada_pob"])
    return foto


# ---------------------------------------------------------------- principal
def consolidar(obs: list[dict], lido_em: datetime) -> list[dict]:
    manobras, alteracoes = atualizar_manobras(obs, lido_em)
    ocupacao, situacao = analisar_bercos(manobras, lido_em)
    manobras.sort(key=lambda m: m["pob_final"] or m["primeira_leitura"])
    gravar_csv(ARQ_MANOBRAS, CAMPOS_MANOBRAS, manobras)
    acrescentar_csv(ARQ_ALTERACOES, CAMPOS_ALTERACOES, alteracoes)
    gravar_csv(ARQ_OCUPACAO, CAMPOS_OCUPACAO, ocupacao)
    gravar_csv(ARQ_SITUACAO, CAMPOS_SITUACAO, situacao)
    return manobras


# ---------------------------------------------------------------- barra
def extrair_status_areas(html: str) -> list[dict]:
    """Linha de status de cada área: 'BARRA RESTRITA DESDE 28/11/2026 06:23 ...'."""
    soup = BeautifulSoup(html, "html.parser")
    por_area: dict[str, str] = {}
    for tr in soup.find_all("tr"):
        cels = tr.find_all(["td", "th"], recursive=False)
        if not cels or RE_POB.match(limpa(cels[0].get_text(" "))):
            continue
        texto = texto_proprio(tr)
        m = RE_AREA.match(texto.upper())
        if not m:
            continue
        area = limpa(m.group(1))
        if AREAS_ALVO and not any(sem_acento(a).upper() in sem_acento(area).upper()
                                  for a in AREAS_ALVO):
            continue
        status = limpa(texto[len(m.group(1)):])
        # Se a área aparecer em mais de uma linha (aninhamento), fica a mais enxuta
        if area not in por_area or (status and len(status) < len(por_area[area])):
            por_area[area] = status
    return [dict(area=a, texto=t) for a, t in por_area.items()]


def interpretar_barra(texto: str) -> dict:
    """'BARRA RESTRITA DESDE 28/11/2026 06:23 Detalhes...' -> situação, desde, detalhes."""
    m = RE_BARRA.search(texto or "")
    if not m:
        return dict(situacao="NÃO INFORMADA", desde="", detalhes=limpa(texto))
    desde = ""
    if m.group(2):
        try:
            desde = datetime.strptime(f"{m.group(2)} {m.group(3)}", "%d/%m/%Y %H:%M") \
                .replace(tzinfo=TZ).isoformat()
        except ValueError:
            pass
    return dict(situacao=m.group(1).upper(), desde=desde, detalhes=limpa(m.group(4)))


def atualizar_restricoes(areas: list[dict], lido_em: datetime) -> list[dict]:
    periodos = ler_csv(ARQ_BARRA)
    agora_iso = lido_em.isoformat()
    for a in areas:
        st = interpretar_barra(a["texto"])
        abertos = [p for p in periodos if p["area"] == a["area"] and not p["fim"]]
        atual = abertos[-1] if abertos else None
        if atual and (atual["situacao"], atual["desde"], atual["detalhes"]) == \
                (st["situacao"], st["desde"], st["detalhes"]):
            atual["ultima_leitura"] = agora_iso
            inc(atual, "n_leituras")
            continue
        # Mudou: encerra o período anterior e abre um novo.
        # Início = "desde" publicado pelo site, se for posterior ao período anterior;
        # caso contrário, o momento desta leitura.
        inicio = agora_iso
        if st["desde"] and (not atual or st["desde"] > atual["inicio"]) and st["desde"] <= agora_iso:
            inicio = st["desde"]
        if atual:
            atual["fim"] = inicio if inicio > atual["inicio"] else agora_iso
        periodos.append(dict(area=a["area"], **st, inicio=inicio, fim="",
                             primeira_leitura=agora_iso, ultima_leitura=agora_iso,
                             n_leituras="1"))
    gravar_csv(ARQ_BARRA, CAMPOS_BARRA, periodos)
    return periodos


def salvar_debug(html: str, motivo: str) -> None:
    DIR_DEBUG.mkdir(exist_ok=True)
    (DIR_DEBUG / "ultima_pagina.html").write_text(html, encoding="utf-8")
    (DIR_DEBUG / "motivo.txt").write_text(motivo, encoding="utf-8")


def main() -> int:
    lido_em = agora()
    try:
        html = baixar_pagina()
    except requests.RequestException as e:
        print(f"ERRO ao baixar a página: {e}", file=sys.stderr)
        return 1

    obs, n_cab = extrair_manobras(html, lido_em)
    if n_cab == 0:
        salvar_debug(html, "Nenhum cabeçalho de tabela (POB/Navio) encontrado.")
        print("ERRO: layout não reconhecido. HTML salvo em debug/.", file=sys.stderr)
        return 1

    atualizar_restricoes(extrair_status_areas(html), lido_em)
    acrescentar_observacoes(obs)
    manobras = consolidar(obs, lido_em)
    print(f"{lido_em:%d/%m/%Y %H:%M} | tabelas: {n_cab} | manobras lidas: {len(obs)} | "
          f"total no histórico: {len(manobras)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
