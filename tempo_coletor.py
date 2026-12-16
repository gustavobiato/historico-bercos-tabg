"""Tempo e mar (Open-Meteo, uso não comercial, licença CC BY 4.0) para 2 pontos da baía.

Grava a leitura "agora" em data/tempo_atual.csv (uma linha por ponto a cada coleta).
Falhas nunca derrubam a coleta principal. Crédito: Open-Meteo.com
"""
import csv
import sys
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("America/Sao_Paulo")
ARQ = Path(__file__).parent / "data" / "tempo_atual.csv"
ARQ_PREV = Path(__file__).parent / "data" / "tempo_previsao.csv"   # sobrescrito a cada coleta
CAMPOS_PREV = ["gerada_em", "ponto", "hora", "vento_kmh", "rajada_kmh", "chuva_mm", "onda_m", "onda_per_s", "corrente_kmh"]
ARQ_OBS_CHUVA = Path(__file__).parent / "data" / "chuva_observada.csv"
URL_ALERTARIO = "https://alertario.rio.rj.gov.br/upload/xml/Chuvas.xml"   # pluviômetros do Alerta Rio (Prefeitura do Rio), atualizados a cada 5 min
ESTACOES_CHUVA = ["Ilha do Governador"]                                    # estação mais próxima da Ilha d'Água (~5 km)
CAMPOS_OBS_CHUVA = ["lido_em", "estacao", "hora", "m05", "m10", "m15", "h01", "h04"]
ARQ_VENTO_OBS = Path(__file__).parent / "data" / "vento_observado.csv"
URL_METAR = "https://aviationweather.gov/api/data/metar"       # METAR/SPECI de aeroportos (NOAA Aviation Weather Center), sem chave
AEROPORTOS = ["SBRJ", "SBGL"]                                   # Santos Dumont e Galeão, os mais próximos da baía
CAMPOS_VENTO_OBS = ["estacao", "obs_utc", "dir", "vento_kt", "rajada_kt", "lido_em"]
HORAS_METAR = 72
HORAS_PREV = 168      # 7 dias à frente
HORAS_PASSADO = 72    # 3 dias para trás (modelo)
PONTOS = {"Ilha Fiscal": (-22.897, -43.165), "Ilha d'Água": (-22.805, -43.151)}
URL_TEMPO = "https://api.open-meteo.com/v1/forecast"
URL_MAR = "https://marine-api.open-meteo.com/v1/marine"
CAMPOS = ["lido_em", "ponto", "hora_modelo", "temp_c", "umidade", "vento_kmh", "vento_dir", "rajada_kmh",
          "pressao_hpa", "chuva_mm", "onda_m", "onda_per_s", "onda_dir", "corrente_kmh", "temp_mar_c"]


def hora_atual(h: dict, agora: datetime) -> dict:
    """Valores da hora cheia mais próxima, a partir de um bloco 'hourly'."""
    alvo = agora.strftime("%Y-%m-%dT%H:00")
    i = h["time"].index(alvo) if alvo in h["time"] else 0
    return {k: (v[i] if isinstance(v, list) else v) for k, v in h.items()}


def pedir(url: str, params: dict):
    """GET com tentativas e espera crescente: runners do GitHub compartilham IPs e podem tomar 429."""
    import time
    for tentativa, espera in enumerate((0, 8, 20, 45), 1):
        time.sleep(espera)
        r = requests.get(url, params=params, timeout=30, headers={"User-Agent": "historico-bercos-tabg (uso pessoal, nao comercial)"})
        if r.status_code != 429:
            r.raise_for_status()
            return r.json()
        print(f"  429 (tentativa {tentativa}/4)")
    raise RuntimeError("429 Too Many Requests persistente")


def previsao(nome: str, t: dict, m: dict | None, agora: datetime) -> list[dict]:
    """Próximas HORAS_PREV horas (a partir da hora cheia atual), unindo tempo e mar pelo horário."""
    ht = t.get("hourly") or {}
    hm = (m or {}).get("hourly") or {}
    mar = {h: i for i, h in enumerate(hm.get("time", []))}
    ini = (agora - timedelta(hours=HORAS_PASSADO)).strftime("%Y-%m-%dT%H:00")   # horas passadas (modelo)
    fim = (agora + timedelta(hours=HORAS_PREV)).strftime("%Y-%m-%dT%H:00")
    saida = []
    for i, h in enumerate(ht.get("time", [])):
        if h < ini or h >= fim:
            continue
        j = mar.get(h)
        g = lambda k: hm[k][j] if j is not None and k in hm else None
        saida.append(dict(gerada_em=agora.isoformat(), ponto=nome, hora=h, vento_kmh=ht["wind_speed_10m"][i],
                          rajada_kmh=ht["wind_gusts_10m"][i], chuva_mm=ht["precipitation"][i], onda_m=g("wave_height"),
                          onda_per_s=g("wave_period"), corrente_kmh=g("ocean_current_velocity")))
    return saida


def ler_pontos(agora: datetime) -> tuple[list[dict], list[dict]]:
    """Uma única chamada para todos os pontos (a API aceita listas de coordenadas)."""
    lat = ",".join(str(v[0]) for v in PONTOS.values())
    lon = ",".join(str(v[1]) for v in PONTOS.values())
    comum = {"latitude": lat, "longitude": lon, "timezone": "America/Sao_Paulo"}
    tempo = pedir(URL_TEMPO, {**comum, "wind_speed_unit": "kmh",
                              "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m,wind_gusts_10m,pressure_msl,precipitation",
                              "hourly": "wind_speed_10m,wind_gusts_10m,precipitation", "forecast_days": 8, "past_days": 3})
    tempo = tempo if isinstance(tempo, list) else [tempo]
    try:                                    # mar: pode não ter dado no ponto; não é fatal
        mar = pedir(URL_MAR, {**comum, "forecast_days": 8, "past_days": 3,
                              "hourly": "wave_height,wave_period,wave_direction,ocean_current_velocity,sea_surface_temperature"})
        mar = mar if isinstance(mar, list) else [mar]
    except Exception as e:
        print(f"  mar indisponível ({type(e).__name__}): {e}")
        mar = [None] * len(tempo)
    saida, prev = [], []
    for nome, t, m in zip(PONTOS, tempo, mar):
        prev += previsao(nome, t, m, agora)
        c = t["current"]
        linha = dict(lido_em=agora.isoformat(), ponto=nome, hora_modelo=c["time"], temp_c=c["temperature_2m"],
                     umidade=c["relative_humidity_2m"], vento_kmh=c["wind_speed_10m"], vento_dir=c["wind_direction_10m"],
                     rajada_kmh=c["wind_gusts_10m"], pressao_hpa=c["pressure_msl"], chuva_mm=c["precipitation"])
        if m and "hourly" in m:
            h = hora_atual(m["hourly"], agora)
            linha.update(onda_m=h.get("wave_height"), onda_per_s=h.get("wave_period"), onda_dir=h.get("wave_direction"),
                         corrente_kmh=h.get("ocean_current_velocity"), temp_mar_c=h.get("sea_surface_temperature"))
        saida.append(linha)
    return saida, prev


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn").casefold().strip()


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):       # "None", vazio
        return None


def interpretar_alertario(xml: str | bytes, agora: datetime, estacoes=None) -> list[dict]:
    """Extrai m05/m10/m15 (mm acumulados em 5/10/15 min) e h01/h04 (1 h/4 h) das estações pedidas."""
    alvo = {_sem_acento(e) for e in (estacoes or ESTACOES_CHUVA)}
    saida = []
    for e in ET.fromstring(xml).iter("estacao"):
        nome = e.get("nome", "")
        if _sem_acento(nome) not in alvo:
            continue
        c = e.find("chuvas")
        if c is None:
            continue
        saida.append(dict(lido_em=agora.isoformat(), estacao=nome, hora=c.get("hora", ""), m05=num(c.get("m05")),
                          m10=num(c.get("m10")), m15=num(c.get("m15")), h01=num(c.get("h01")), h04=num(c.get("h04"))))
    return saida


def coletar_chuva_observada(agora: datetime) -> int:
    """Chuva medida (não modelada). Falha nunca derruba a coleta."""
    import time
    linhas = []
    for tentativa in (1, 2, 3):          # o XML às vezes chega truncado/incompleto enquanto é regravado: tenta de novo
        try:
            r = requests.get(URL_ALERTARIO, timeout=30, headers={"User-Agent": "historico-bercos-tabg (uso pessoal, nao comercial)"})
            r.raise_for_status()
            linhas = interpretar_alertario(r.content, agora)
            break
        except Exception as e:
            trecho = ""
            if isinstance(e, ET.ParseError):
                trecho = f" | início da resposta: {r.content[:200]!r}"
            print(f"  Chuva observada, tentativa {tentativa}/3: {type(e).__name__}: {e}{trecho}")
            if tentativa < 3:
                time.sleep(6)
    else:
        print("Chuva observada indisponível (ignorada).")
        return 0
    if not linhas:
        print("Chuva observada: estação não encontrada no XML.")
        return 0
    novo = not ARQ_OBS_CHUVA.exists()
    with ARQ_OBS_CHUVA.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_OBS_CHUVA, extrasaction="ignore")
        if novo:
            w.writeheader()
        w.writerows(linhas)
    print(f"Chuva observada: {len(linhas)} estação(ões) gravada(s).")
    return len(linhas)


def interpretar_metar(js: list[dict], agora: datetime) -> list[dict]:
    """Vento (direção, velocidade e rajada, em nós) de cada METAR/SPECI; descarta informes sem vento."""
    saida = []
    for m in js or []:
        est, ts, kt = m.get("icaoId"), m.get("obsTime"), num(m.get("wspd"))
        if not est or ts is None or kt is None:
            continue
        d = m.get("wdir")
        saida.append(dict(estacao=est, obs_utc=datetime.fromtimestamp(int(ts), ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%MZ"),
                          dir="" if d in (None, "VRB") else d, vento_kt=kt, rajada_kt="" if m.get("wgst") is None else m.get("wgst"),
                          lido_em=agora.isoformat()))
    return saida


def coletar_vento_observado(agora: datetime) -> int:
    """Vento medido nos aeroportos próximos (para comparar com o modelo). Falha nunca derruba a coleta."""
    try:
        r = requests.get(URL_METAR, params={"ids": ",".join(AEROPORTOS), "format": "json", "hours": HORAS_METAR}, timeout=30,
                         headers={"User-Agent": "historico-bercos-tabg (uso pessoal, nao comercial)"})
        r.raise_for_status()
        novos = interpretar_metar(r.json(), agora)
    except Exception as e:
        print(f"Vento observado indisponível (ignorado): {type(e).__name__}: {e}")
        return 0
    ja = set()
    if ARQ_VENTO_OBS.exists():
        with ARQ_VENTO_OBS.open(newline="", encoding="utf-8") as f:
            ja = {(x["estacao"], x["obs_utc"]) for x in csv.DictReader(f)}
    novos = [x for x in novos if (x["estacao"], x["obs_utc"]) not in ja]
    if novos:
        novo = not ARQ_VENTO_OBS.exists()
        with ARQ_VENTO_OBS.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS_VENTO_OBS, extrasaction="ignore")
            if novo:
                w.writeheader()
            w.writerows(sorted(novos, key=lambda x: (x["obs_utc"], x["estacao"])))
    print(f"Vento observado (METAR): {len(novos)} informe(s) novo(s).")
    return len(novos)


def main() -> int:
    agora = datetime.now(TZ).replace(microsecond=0)
    try:
        linhas, prev = ler_pontos(agora)
    except Exception as e:
        print(f"Falha na coleta de tempo (ignorada): {type(e).__name__}: {e}")
        linhas, prev = [], []
    if linhas:
        ARQ.parent.mkdir(exist_ok=True)
        novo = not ARQ.exists()
        with ARQ.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS, extrasaction="ignore")
            if novo:
                w.writeheader()
            w.writerows(linhas)
        if prev:
            with ARQ_PREV.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=CAMPOS_PREV)
                w.writeheader()
                w.writerows(prev)
    print(f"Tempo: {len(linhas)} ponto(s) gravado(s).")
    coletar_chuva_observada(agora)
    coletar_vento_observado(agora)
    return 0


if __name__ == "__main__":
    sys.exit(main())
