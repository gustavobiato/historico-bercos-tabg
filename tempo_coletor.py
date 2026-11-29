"""Tempo e mar (Open-Meteo, uso não comercial, licença CC BY 4.0) para 2 pontos da baía.

Grava a leitura "agora" em data/tempo_atual.csv (uma linha por ponto a cada coleta).
Falhas nunca derrubam a coleta principal. Crédito: Open-Meteo.com
"""
import csv
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("America/Sao_Paulo")
ARQ = Path(__file__).parent / "data" / "tempo_atual.csv"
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


def ler_ponto(lat: float, lon: float, agora: datetime) -> dict:
    r = requests.get(URL_TEMPO, params={
        "latitude": lat, "longitude": lon, "timezone": "America/Sao_Paulo", "wind_speed_unit": "kmh",
        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m,wind_gusts_10m,pressure_msl,precipitation"},
        timeout=30)
    r.raise_for_status()
    c = r.json()["current"]
    linha = dict(hora_modelo=c["time"], temp_c=c["temperature_2m"], umidade=c["relative_humidity_2m"],
                 vento_kmh=c["wind_speed_10m"], vento_dir=c["wind_direction_10m"], rajada_kmh=c["wind_gusts_10m"],
                 pressao_hpa=c["pressure_msl"], chuva_mm=c["precipitation"])
    try:                                    # mar: pode não ter dado no ponto; não é fatal
        m = requests.get(URL_MAR, params={
            "latitude": lat, "longitude": lon, "timezone": "America/Sao_Paulo", "forecast_days": 1,
            "hourly": "wave_height,wave_period,wave_direction,ocean_current_velocity,sea_surface_temperature"}, timeout=30)
        m.raise_for_status()
        h = hora_atual(m.json()["hourly"], agora)
        linha.update(onda_m=h.get("wave_height"), onda_per_s=h.get("wave_period"), onda_dir=h.get("wave_direction"),
                     corrente_kmh=h.get("ocean_current_velocity"), temp_mar_c=h.get("sea_surface_temperature"))
    except Exception as e:
        print(f"  mar indisponível ({type(e).__name__}): {e}")
    return linha


def main() -> int:
    agora = datetime.now(TZ).replace(microsecond=0)
    linhas = []
    for nome, (lat, lon) in PONTOS.items():
        try:
            linhas.append({"lido_em": agora.isoformat(), "ponto": nome, **ler_ponto(lat, lon, agora)})
        except Exception as e:
            print(f"Falha em {nome} (ignorada): {type(e).__name__}: {e}")
    if linhas:
        ARQ.parent.mkdir(exist_ok=True)
        novo = not ARQ.exists()
        with ARQ.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS, extrasaction="ignore")
            if novo:
                w.writeheader()
            w.writerows(linhas)
    print(f"Tempo: {len(linhas)} ponto(s) gravado(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
