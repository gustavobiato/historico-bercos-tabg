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
ARQ_PERIODOS = coletor.DIR_DADOS / "ais_periodos.csv"
SOG_PARADO = 0.5            # nós
FRESCOR = timedelta(hours=6)  # leitura AIS mais velha que isto = "sem sinal recente"
CAMPOS = ["berco", "status", "navio_painel", "navio_ais", "imo_ais", "calado_ais", "visto_em", "desde_ais", "saida_ais", "detalhe"]
CAMPOS_PERIODOS = ["berco", "mmsi", "navio", "imo", "calado_ais", "antes_visto_em", "desde", "ate", "leituras", "fim", "saiu_visto_em"]


def distancia_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def norm_nome(n: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (n or "").upper())


def chave_nome(n: str) -> str:
    """Nome sem acento e sem pontuação (o AIS escreve "SAAM PATAXO"; a Praticagem, "SAAM PATAXÓ")."""
    return norm_nome(coletor.sem_acento(n or ""))


def nomes_rebocadores(manobras: list[dict]) -> set[str]:
    """Rebocadores designados em qualquer manobra (lista da Praticagem). Servem de evidência de manobra,
    mas não contam como navio no berço."""
    return {chave_nome(x) for m in manobras for x in (m.get("rebocadores") or "").split(",") if chave_nome(x)}


def sem_rebocadores(posicoes: list[dict], nomes: set[str]) -> list[dict]:
    return [p for p in posicoes if chave_nome(p.get("nome", "")) not in nomes]


def posicoes_navios() -> list[dict]:
    """Posições AIS sem os rebocadores conhecidos."""
    return sem_rebocadores(coletor.ler_csv(ARQ_AIS_POS), nomes_rebocadores(coletor.ler_csv(coletor.ARQ_MANOBRAS)))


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


def berco_parado(p: dict, geofences: list[dict]) -> str | None:
    """Berço onde a leitura mostra o navio parado (sog < 0,5 nó dentro da geofence); senão None."""
    try:
        if float(p["sog"] or 99) >= SOG_PARADO:
            return None
        return berco_da_posicao(float(p["lat"]), float(p["lon"]), geofences)
    except (ValueError, KeyError):
        return None


def periodos(posicoes: list[dict], geofences: list[dict], navios: dict) -> list[dict]:
    """Períodos em que cada navio foi visto parado num berço (recalculado do zero a cada execução).

    desde/ate = 1ª e última leitura parado (limites do que o AIS enxergou, não a hora exata);
    antes_visto_em = última leitura do navio fora do berço antes de parar (a atracação ocorreu entre as duas);
    saiu_visto_em = 1ª leitura fora do berço depois de ter sido visto parado (a saída ocorreu entre ate e esta).
    """
    por_navio: dict[str, list[dict]] = {}
    for p in posicoes:
        por_navio.setdefault(p["mmsi"], []).append(p)
    saida = []
    for mmsi, ls in por_navio.items():
        ls.sort(key=lambda p: p["lido_em"])
        n = navios.get(mmsi, {})
        atual, fora = None, ""
        for p in ls:
            b = berco_parado(p, geofences)
            if b:
                if atual and atual["berco"] == b:
                    atual["ate"] = p["lido_em"]; atual["leituras"] += 1
                    continue
                if atual:                              # foi direto de um berço a outro
                    atual.update(fim="saiu", saiu_visto_em=p["lido_em"])
                atual = dict(berco=b, mmsi=mmsi, navio=(p.get("nome") or n.get("nome") or "").strip(), imo=n.get("imo", ""),
                             calado_ais=n.get("calado", ""), antes_visto_em=fora, desde=p["lido_em"], ate=p["lido_em"],
                             leituras=1, fim="no berço", saiu_visto_em="")
                saida.append(atual)
            else:
                if atual:
                    atual.update(fim="saiu", saiu_visto_em=p["lido_em"])
                    atual = None
                fora = p["lido_em"]
    saida.sort(key=lambda r: r["desde"])
    return saida


def leitura_obsoleta(berco: str, ult: dict, per: dict | None, manobras: list[dict], navios: dict) -> str:
    """Explica por que a última leitura parada no berço já não vale (texto vazio = vale).

    1) o AIS viu o mesmo navio fora do berço depois dela; ou
    2) a Praticagem registra a saída desse navio depois dela (a leitura é anterior ao prático de saída).
    """
    hora = lambda x: coletor.dt(x).strftime("%d/%m %H:%M")  # noqa: E731
    if per and per["mmsi"] == ult["mmsi"] and per["fim"] == "saiu" and per["ate"] == ult["lido_em"]:
        return (f"O AIS viu o navio sair do berço às {hora(per['saiu_visto_em'])}; "
                f"a leitura parado de {hora(ult['lido_em'])} não vale mais.")
    nome = (ult.get("nome") or navios.get(ult["mmsi"], {}).get("nome") or "").strip()
    t_ult = coletor.dt(ult["lido_em"])
    for m in manobras:
        pob = coletor.dt(m.get("pob_final", ""))
        if m.get("berco_saida") == berco and m.get("situacao", "").startswith("realizada") and pob and t_ult \
                and pob > t_ult and mesmo_navio(m.get("navio", ""), nome):
            return (f"A última leitura parado ({hora(ult['lido_em'])}) é anterior à saída registrada pela "
                    f"Praticagem ({hora(m['pob_final'])}); ainda sem leitura posterior.")
    return ""


def validar(situacao: list[dict], agora: datetime) -> list[dict]:
    geofences = coletor.ler_csv(ARQ_GEOFENCE)
    if not geofences:
        return []
    navios = {r["mmsi"]: r for r in coletor.ler_csv(ARQ_AIS_NAVIOS)}
    posicoes = posicoes_navios()
    parados = parados_por_berco(posicoes, geofences)
    ultimo_periodo: dict[str, dict] = {}
    for per in periodos(posicoes, geofences, navios):
        ultimo_periodo[per["berco"]] = per
    sit = {s["berco"]: s for s in situacao}
    manobras = coletor.ler_csv(coletor.ARQ_MANOBRAS)
    saida = []
    for g in geofences:
        b = g["berco"]
        s = sit.get(b, {})
        painel = s.get("navio", "") if s.get("status") == "ocupado" else ""
        leituras = parados.get(b, [])
        ult = leituras[-1] if leituras else None
        fresco = bool(ult and coletor.dt(ult["lido_em"]) and agora - coletor.dt(ult["lido_em"]) <= FRESCOR)
        linha = dict(berco=b, navio_painel=painel, navio_ais="", imo_ais="", calado_ais="", visto_em="", desde_ais="", saida_ais="", detalhe="")
        per = ultimo_periodo.get(b)
        obsoleta = leitura_obsoleta(b, ult, per, manobras, navios) if ult else ""
        if obsoleta and fresco:
            fresco = False                      # a última leitura parada é anterior à saída do navio: não vale como ocupação atual
        if painel and per and per["fim"] == "saiu" and mesmo_navio(painel, per["navio"]):
            linha.update(status="saiu", navio_ais=per["navio"], imo_ais=per["imo"], calado_ais=per["calado_ais"], visto_em=per["ate"],
                         desde_ais=per["desde"], saida_ais=per["saiu_visto_em"],
                         detalhe="O AIS viu o navio fora do berço; a praticagem ainda o mantém no berço.")
        elif ult and fresco:
            n = navios.get(ult["mmsi"], {})
            nome = (ult.get("nome") or n.get("nome") or "").strip()
            seq = [p for p in leituras if p["mmsi"] == ult["mmsi"]]
            linha.update(navio_ais=nome, imo_ais=n.get("imo", ""), calado_ais=n.get("calado", ""), visto_em=ult["lido_em"], desde_ais=seq[0]["lido_em"])
            if not painel:
                linha.update(status="divergente", detalhe="Painel indica berço livre, mas o AIS vê um navio parado.")
            elif mesmo_navio(painel, nome):
                linha.update(status="confirmado", detalhe=f"{len(seq)} leitura(s) AIS do navio no berço.")
            else:
                linha.update(status="divergente", detalhe=f"Painel: {painel}. AIS: {nome or ult['mmsi']}.")
        elif painel:
            linha.update(status="sem sinal", detalhe="Sem leitura AIS recente de navio parado neste berço (cobertura AIS limitada).")
        elif obsoleta and not painel:
            visto_saindo = obsoleta.startswith("O AIS viu")
            linha.update(status="livre confirmado" if visto_saindo else "sem sinal", detalhe=obsoleta)
        else:
            linha.update(status="livre confirmado" if leituras else "sem sinal", detalhe="")
        saida.append(linha)
    return saida


def gravar(linhas: list[dict], pers: list[dict] | None = None) -> None:
    if linhas:
        coletor.gravar_csv(ARQ_VALIDACAO, CAMPOS, linhas)
    if pers is not None:
        coletor.gravar_csv(ARQ_PERIODOS, CAMPOS_PERIODOS, pers)


def periodos_atuais() -> list[dict]:
    geofences = coletor.ler_csv(ARQ_GEOFENCE)
    if not geofences:
        return []
    navios = {r["mmsi"]: r for r in coletor.ler_csv(ARQ_AIS_NAVIOS)}
    return periodos(posicoes_navios(), geofences, navios)
