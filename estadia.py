"""Indicadores de estadia e de programação, derivados dos dados já coletados.

Nada aqui vem de fonte nova: usa data/ocupacao_bercos.csv, data/manobras.csv e os
períodos de AIS (ais_validacao.periodos).  Saídas: data/estadias.csv e
data/programacao.csv (recalculados do zero a cada execução).

Limites que o leitor precisa conhecer (o painel repete o aviso):
- O horário da Praticagem (POB) é o da manobra programada/reprogramada, não o da atracação.
- O AIS é lido de tempos em tempos; "atracou em" é a 1ª leitura do navio parado no berço, ou seja,
  um limite superior da hora real. A faixa de incerteza vem de `antes_visto_em`.
- Não existe, nas fontes, a hora real de início da manobra; por isso não se calcula "atraso da
  manobra", e sim o deslocamento da programação (POB inicial x POB final) e o tempo até o AIS confirmar.
"""

from datetime import datetime, timedelta
from pathlib import Path

import ais_validacao
import coletor

DIR_DADOS = coletor.DIR_DADOS
ARQ_ESTADIAS = DIR_DADOS / "estadias.csv"
ARQ_PROGRAMACAO = DIR_DADOS / "programacao.csv"

# Janela, em torno do POB, em que um período de AIS é aceito como o mesmo evento.
JANELA_ANTES = timedelta(hours=6)
JANELA_DEPOIS = timedelta(hours=24)
# Evidência por rebocadores: designado na manobra, visto em movimento (>= REB_SOG nós) a até REB_RAIO_M do berço,
# entre POB - 2 h e POB + 2 h. Parado perto do berço não conta: eles ficam fundeados/amarrados ali.
REB_ANTES, REB_DEPOIS = timedelta(hours=2), timedelta(hours=2)
REB_RAIO_M = 3000
REB_SOG = 2.0
REB_MINIMO = 2          # nº de rebocadores distintos vistos para considerar a manobra corroborada
# Só para sinalizar inconsistência entre fontes: AIS parado/saindo antes do POB por mais que isto.
TOLERANCIA_AIS = timedelta(minutes=60)

CAMPOS_ESTADIAS = [
    "berco", "navio", "imo", "entrada_pob", "saida_pob", "horas_atracado", "tempo_tipo",
    "ais_atracou_em", "ais_antes_visto_em", "manobra_entrada_min", "faixa_entrada_min",
    "ais_saiu_em", "manobra_saida_min", "status_ais",
]
CAMPOS_PROGRAMACAO = [
    "id", "navio", "imo", "movimento", "berco", "situacao", "pob_inicial", "pob_final",
    "deslocamento_min", "n_reprogramacoes", "saiu_da_lista_em", "lista_apos_pob_min",
    "ais_evento_em", "ais_apos_pob_min",
    "reb_designados", "reb_vistos", "reb_primeira", "reb_ultima", "reb_status",
]


def _min(a: datetime | None, b: datetime | None) -> str:
    """Minutos (b - a) como texto inteiro; vazio se faltar um dos lados."""
    if a is None or b is None:
        return ""
    return str(round((b - a).total_seconds() / 60))


def _mesmo_navio(imo: str, navio: str, p: dict) -> bool:
    if imo and p.get("imo"):
        return imo == p["imo"]
    return ais_validacao.mesmo_navio(navio, p.get("navio", ""))


def periodo_entrada(berco: str, imo: str, navio: str, pob: datetime | None, periodos: list[dict]) -> dict | None:
    """Período AIS em que o navio ficou parado no berço, logo depois do POB de entrada."""
    if pob is None:
        return None
    cand = []
    for p in periodos:
        d = coletor.dt(p["desde"])
        if p["berco"] == berco and d and _mesmo_navio(imo, navio, p) and pob - JANELA_ANTES <= d <= pob + JANELA_DEPOIS:
            cand.append((abs(d - pob), p))
    return min(cand, key=lambda c: c[0])[1] if cand else None


def periodo_saida(berco: str, imo: str, navio: str, pob: datetime | None, periodos: list[dict]) -> dict | None:
    """Período AIS que terminou (navio visto fora do berço) logo depois do POB de saída."""
    if pob is None:
        return None
    cand = []
    for p in periodos:
        s = coletor.dt(p.get("saiu_visto_em", ""))
        if p["berco"] == berco and p.get("fim") == "saiu" and s and _mesmo_navio(imo, navio, p) \
                and pob - JANELA_ANTES <= s <= pob + JANELA_DEPOIS:
            cand.append((abs(s - pob), p))
    return min(cand, key=lambda c: c[0])[1] if cand else None


def tempo_tipo(o: dict) -> str:
    """Quão confiável é a permanência: completo, parcial (um dos limites não é do POB) ou em andamento."""
    ent, sai = o.get("entrada_pob", ""), o.get("saida_pob", "")
    if not ent and not sai:
        return ""
    if ent and not sai:
        return "parcial (em andamento)" if "já atracado" not in o.get("entrada_situacao", "") else "parcial (em andamento, entrada antes da coleta)"
    if not ent:
        return "parcial (entrada antes da coleta)"
    if "já atracado" in o.get("entrada_situacao", ""):
        return "parcial (entrada antes da coleta)"
    if "não registrada" in o.get("saida_situacao", ""):
        return "parcial (saída não registrada)"
    return "completo"


def estadias(ocupacao: list[dict], manobras: list[dict], periodos: list[dict]) -> list[dict]:
    saida = []
    for o in ocupacao:
        ent_pob, sai_pob = coletor.dt(o.get("entrada_pob", "")), coletor.dt(o.get("saida_pob", ""))
        tipo = tempo_tipo(o)
        linha = {c: "" for c in CAMPOS_ESTADIAS}
        linha.update(berco=o["berco"], navio=o["navio"], imo=o.get("imo", ""), entrada_pob=o.get("entrada_pob", ""),
                     saida_pob=o.get("saida_pob", ""), tempo_tipo=tipo)
        if tipo:
            if ent_pob and sai_pob:
                linha["horas_atracado"] = f"{(sai_pob - ent_pob).total_seconds() / 3600:.1f}"
        entrada_real = ent_pob if "antes da coleta" not in tipo and "já atracado" not in o.get("entrada_situacao", "") else None
        pe = periodo_entrada(o["berco"], o.get("imo", ""), o["navio"], entrada_real, periodos)
        ps = periodo_saida(o["berco"], o.get("imo", ""), o["navio"], sai_pob, periodos)
        status = []
        if pe:
            d, antes = coletor.dt(pe["desde"]), coletor.dt(pe.get("antes_visto_em", ""))
            linha.update(ais_atracou_em=pe["desde"], ais_antes_visto_em=pe.get("antes_visto_em", ""),
                         manobra_entrada_min=_min(entrada_real, d), faixa_entrada_min=_min(antes, d))
            if d < entrada_real - TOLERANCIA_AIS:
                status.append("AIS parado antes do POB de entrada")
        if ps:
            s = coletor.dt(ps["saiu_visto_em"])
            linha.update(ais_saiu_em=ps["saiu_visto_em"], manobra_saida_min=_min(sai_pob, s))
            if s < sai_pob - TOLERANCIA_AIS:
                status.append("AIS fora do berço antes do POB de saída")
        if status:
            linha["status_ais"] = "; ".join(status)
        elif pe or ps:
            linha["status_ais"] = "coerente"
        else:
            linha["status_ais"] = "sem AIS"
        saida.append(linha)
    saida.sort(key=lambda r: r["entrada_pob"] or r["saida_pob"], reverse=True)
    return saida


def evidencia_rebocadores(m: dict, berco: str, pob: datetime, posicoes: list[dict], geofences: list[dict],
                          agora: datetime | None) -> dict:
    """Rebocadores designados na manobra que o AIS viu em movimento junto ao berço perto do POB."""
    nomes = [x.strip() for x in (m.get("rebocadores") or "").split(",") if x.strip()]
    r = dict(reb_designados=str(len(nomes)), reb_vistos="", reb_primeira="", reb_ultima="", reb_status="")
    geo = next((g for g in geofences if g["berco"] == berco), None)
    if agora is not None and pob > agora:
        return r                                   # manobra futura: ainda não há o que corroborar
    if not nomes:
        r["reb_status"] = "sem rebocadores informados"
        return r
    if geo is None:
        r["reb_status"] = "berço sem geofence"
        return r
    chaves = {ais_validacao.chave_nome(n): n for n in nomes}
    vistos, leituras, lidos = set(), [], 0
    for p in posicoes:
        k = ais_validacao.chave_nome(p.get("nome", ""))
        d = coletor.dt(p["lido_em"])
        if k not in chaves or d is None or not (pob - REB_ANTES <= d <= pob + REB_DEPOIS):
            continue
        lidos += 1
        try:
            sog = float(p["sog"] or 0)
            dist = ais_validacao.distancia_m(float(p["lat"]), float(p["lon"]), float(geo["lat"]), float(geo["lon"]))
        except (ValueError, KeyError):
            continue
        if sog >= REB_SOG and dist <= REB_RAIO_M:
            vistos.add(k)
            leituras.append(p["lido_em"])
    r["reb_vistos"] = str(len(vistos))
    if leituras:
        r["reb_primeira"], r["reb_ultima"] = min(leituras), max(leituras)
    if not lidos:
        r["reb_status"] = "sem leitura AIS dos rebocadores"      # cobertura, não evidência contra
        return r
    r["reb_status"] = "corroborada" if len(vistos) >= min(REB_MINIMO, len(nomes)) else "sem corroboração"
    return r


def programacao(manobras: list[dict], periodos: list[dict], posicoes: list[dict] | None = None,
                geofences: list[dict] | None = None, agora: datetime | None = None) -> list[dict]:
    saida = []
    for m in manobras:
        ini, fim = coletor.dt(m.get("pob_inicial", "")), coletor.dt(m.get("pob_final", ""))
        if fim is None:
            continue
        berco = m["berco_entrada"] if m["movimento"] == "E" else m["berco_saida"]
        lista = coletor.dt(m.get("saiu_da_lista_em", ""))
        realizada = m["situacao"].startswith("realizada")
        if m["movimento"] == "E":
            p = periodo_entrada(berco, m["imo"], m["navio"], fim, periodos)
            ais = coletor.dt(p["desde"]) if p else None
        else:
            p = periodo_saida(berco, m["imo"], m["navio"], fim, periodos)
            ais = coletor.dt(p["saiu_visto_em"]) if p else None
        saida.append(dict(
            id=m["id"], navio=m["navio"], imo=m["imo"], movimento=m["movimento"], berco=berco, situacao=m["situacao"],
            pob_inicial=m.get("pob_inicial", ""), pob_final=m["pob_final"],
            deslocamento_min=_min(ini, fim), n_reprogramacoes=m.get("n_reprogramacoes", "0"),
            saiu_da_lista_em=m.get("saiu_da_lista_em", "") if realizada else "",
            lista_apos_pob_min=_min(fim, lista) if realizada else "",
            ais_evento_em=ais.isoformat() if ais else "", ais_apos_pob_min=_min(fim, ais),
            **evidencia_rebocadores(m, berco, fim, posicoes or [], geofences or [], agora)))
    saida.sort(key=lambda r: r["pob_final"], reverse=True)
    return saida


def gravar(est: list[dict], prog: list[dict]) -> None:
    coletor.gravar_csv(ARQ_ESTADIAS, CAMPOS_ESTADIAS, est)
    coletor.gravar_csv(ARQ_PROGRAMACAO, CAMPOS_PROGRAMACAO, prog)


def calcular(ocupacao: list[dict], manobras: list[dict], periodos: list[dict], posicoes: list[dict] | None = None,
             geofences: list[dict] | None = None, agora: datetime | None = None) -> tuple[list[dict], list[dict]]:
    return estadias(ocupacao, manobras, periodos), programacao(manobras, periodos, posicoes, geofences, agora)
