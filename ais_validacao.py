"""Valida a situação dos berços (praticagem) contra as posições AIS.

Usa data/bercos_geofence.csv (centro + raio por berço) e data/ais_posicoes.csv.
Um navio conta como "parado no berço" se sog < 0,5 nó e estiver dentro da geofence
(se caiu em mais de uma, vale o centro mais próximo). Tudo é recalculado do zero.
"""
import math
import re
from datetime import datetime, timedelta

import coletor

ARQ_GEOFENCE = coletor.DIR_DADOS / "bercos_geofence.csv"
ARQ_AIS_POS = coletor.DIR_DADOS / "ais_posicoes.csv"
ARQ_AIS_NAVIOS = coletor.DIR_DADOS / "ais_navios.csv"
ARQ_VALIDACAO = coletor.DIR_DADOS / "ais_validacao.csv"
SOG_PARADO = 0.5            # nós
FRESCOR = timedelta(hours=6)  # leitura AIS mais velha que isto = "sem sinal recente"
CAMPOS = ["berco", "status", "navio_painel", "navio_ais", "imo_ais", "visto_em", "desde_ais", "detalhe"]


def distancia_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def norm_nome(n: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (n or "").upper())


def mesmo_navio(a: str, b: str) -> bool:
    a, b = norm_nome(a), norm_nome(b)
    return bool(a and b and (a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a))))


def berco_da_posicao(lat: float, lon: float, geofences: list[dict]) -> str | None:
    melhor, dmin = None, None
    for g in geofences:
        d = distancia_m(lat, lon, float(g["lat"]), float(g["lon"]))
        if d <= float(g["raio_m"]) and (dmin is None or d < dmin):
            melhor, dmin = g["berco"], d
    return melhor


def parados_por_berco(posicoes: list[dict], geofences: list[dict]) -> dict[str, list[dict]]:
    """berço -> leituras (ordem cronológica) de navios parados dentro da geofence."""
    saida: dict[str, list[dict]] = {}
    for p in posicoes:
        try:
            if float(p["sog"] or 99) >= SOG_PARADO:
                continue
            b = berco_da_posicao(float(p["lat"]), float(p["lon"]), geofences)
        except (ValueError, KeyError):
            continue
        if b:
            saida.setdefault(b, []).append(p)
    for v in saida.values():
        v.sort(key=lambda p: p["lido_em"])
    return saida


def validar(situacao: list[dict], agora: datetime) -> list[dict]:
    geofences = coletor.ler_csv(ARQ_GEOFENCE)
    if not geofences:
        return []
    navios = {r["mmsi"]: r for r in coletor.ler_csv(ARQ_AIS_NAVIOS)}
    parados = parados_por_berco(coletor.ler_csv(ARQ_AIS_POS), geofences)
    sit = {s["berco"]: s for s in situacao}
    saida = []
    for g in geofences:
        b = g["berco"]
        s = sit.get(b, {})
        painel = s.get("navio", "") if s.get("status") == "ocupado" else ""
        leituras = parados.get(b, [])
        ult = leituras[-1] if leituras else None
        fresco = bool(ult and coletor.dt(ult["lido_em"]) and agora - coletor.dt(ult["lido_em"]) <= FRESCOR)
        linha = dict(berco=b, navio_painel=painel, navio_ais="", imo_ais="", visto_em="", desde_ais="", detalhe="")
        if ult and fresco:
            n = navios.get(ult["mmsi"], {})
            nome = (ult.get("nome") or n.get("nome") or "").strip()
            seq = [p for p in leituras if p["mmsi"] == ult["mmsi"]]
            linha.update(navio_ais=nome, imo_ais=n.get("imo", ""), visto_em=ult["lido_em"], desde_ais=seq[0]["lido_em"])
            if not painel:
                linha.update(status="divergente", detalhe="Painel indica berço livre, mas o AIS vê um navio parado.")
            elif mesmo_navio(painel, nome):
                linha.update(status="confirmado", detalhe=f"{len(seq)} leitura(s) AIS do navio no berço.")
            else:
                linha.update(status="divergente", detalhe=f"Painel: {painel}. AIS: {nome or ult['mmsi']}.")
        elif painel:
            linha.update(status="sem sinal", detalhe="Sem leitura AIS recente de navio parado neste berço (cobertura AIS limitada).")
        else:
            linha.update(status="livre confirmado" if leituras else "sem sinal", detalhe="")
        saida.append(linha)
    return saida


def gravar(linhas: list[dict]) -> None:
    if linhas:
        coletor.gravar_csv(ARQ_VALIDACAO, CAMPOS, linhas)
