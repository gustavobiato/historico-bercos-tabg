"""Piloto: posições AIS (AISStream.io) na parte interna da Baía de Guanabara.

Roda por ~DURACAO_S segundos a cada coleta, grava as posições em
data/ais_posicoes.csv e a relação MMSI -> IMO/nome em data/ais_navios.csv.
Serve para conferir, de forma independente, quando um navio está parado
(atracado) nas coordenadas de cada berço. Sem a chave AISSTREAM_API_KEY não faz nada.
A chave NUNCA vai no código: fica em Settings > Secrets do repositório.
"""
import asyncio
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
DIR = Path(__file__).parent / "data"
ARQ_POS = DIR / "ais_posicoes.csv"
ARQ_NAVIOS = DIR / "ais_navios.csv"
URL = "wss://stream.aisstream.io/v0/stream"
# Caixa [lat, lon] de dois cantos: parte interna da Baía de Guanabara (Ilha d'Água, Píer de GNL, Ilha do Governador)
CAIXA = json.loads(os.environ.get("AIS_CAIXA", "[[-22.88,-43.27],[-22.72,-43.08]]"))
DURACAO_S = int(os.environ.get("AIS_DURACAO_S", "420"))
CAMPOS_POS = ["lido_em", "mmsi", "nome", "lat", "lon", "sog", "status_nav", "hora_utc"]
CAMPOS_NAVIOS = ["mmsi", "imo", "nome", "calado", "destino", "visto_em"]


def interpretar(msg: dict) -> tuple[str, dict] | None:
    """Converte uma mensagem do AISStream em ('pos'|'static', dados) ou None."""
    meta = msg.get("MetaData", {})
    mmsi = str(meta.get("MMSI") or "")
    if not mmsi:
        return None
    tipo = msg.get("MessageType")
    corpo = msg.get("Message", {}).get(tipo, {}) if tipo else {}
    nome = (meta.get("ShipName") or "").strip()
    if tipo == "PositionReport":
        return "pos", dict(mmsi=mmsi, nome=nome, lat=meta.get("latitude"), lon=meta.get("longitude"),
                           sog=corpo.get("Sog"), status_nav=corpo.get("NavigationalStatus"),
                           hora_utc=str(meta.get("time_utc", ""))[:19])
    if tipo == "ShipStaticData":
        imo = corpo.get("ImoNumber")
        return "static", dict(mmsi=mmsi, imo=str(imo) if imo else "", nome=(corpo.get("Name") or nome).strip(),
                              calado=corpo.get("MaximumStaticDraught", ""),
                              destino=(corpo.get("Destination") or "").strip())
    return None


def ler(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    with caminho.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def gravar(caminho: Path, campos: list[str], linhas: list[dict], acrescentar: bool) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    novo = not caminho.exists() or not acrescentar
    with caminho.open("a" if acrescentar else "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        if novo:
            w.writeheader()
        w.writerows(linhas)


def consolidar(eventos: list[tuple[str, dict]], agora: datetime) -> None:
    """Última posição de cada navio nesta rodada + cadastro MMSI->IMO atualizado."""
    ultimas: dict[str, dict] = {}
    cadastro = {r["mmsi"]: r for r in ler(ARQ_NAVIOS)}
    for tipo, d in eventos:
        if tipo == "pos" and d["lat"] is not None:
            ultimas[d["mmsi"]] = d
            if d["nome"] and d["mmsi"] not in cadastro:
                cadastro[d["mmsi"]] = dict(mmsi=d["mmsi"], imo="", nome=d["nome"], calado="", destino="")
        elif tipo == "static":
            cadastro[d["mmsi"]] = {**cadastro.get(d["mmsi"], {}), **{k: v for k, v in d.items() if v != ""}}
    iso = agora.isoformat(timespec="seconds")
    gravar(ARQ_POS, CAMPOS_POS, [{**d, "lido_em": iso} for d in ultimas.values()], acrescentar=True)
    for r in cadastro.values():
        r.setdefault("visto_em", iso)
        if r["mmsi"] in ultimas:
            r["visto_em"] = iso
    gravar(ARQ_NAVIOS, CAMPOS_NAVIOS, sorted(cadastro.values(), key=lambda r: r["mmsi"]), acrescentar=False)


async def ouvir(chave: str) -> list[tuple[str, dict]]:
    import websockets
    eventos: list[tuple[str, dict]] = []
    async with websockets.connect(URL, open_timeout=40, ping_interval=20) as ws:
        await ws.send(json.dumps({"APIKey": chave, "BoundingBoxes": [CAIXA],
                                  "FilterMessageTypes": ["PositionReport", "ShipStaticData"]}))
        fim = asyncio.get_event_loop().time() + DURACAO_S
        while (restante := fim - asyncio.get_event_loop().time()) > 0:
            try:
                bruto = await asyncio.wait_for(ws.recv(), timeout=restante)
            except asyncio.TimeoutError:
                break
            msg = json.loads(bruto)
            if "error" in msg:
                raise RuntimeError(msg["error"])
            if (r := interpretar(msg)):
                eventos.append(r)
    return eventos


def main() -> int:
    chave = os.environ.get("AISSTREAM_API_KEY", "").strip()
    if not chave:
        print("AISSTREAM_API_KEY ausente: coleta AIS ignorada.")
        return 0
    agora = datetime.now(TZ)
    eventos = None
    for tentativa in range(1, 4):         # o serviço está em beta: tenta de novo
        try:
            eventos = asyncio.run(ouvir(chave))
            break
        except Exception as e:  # piloto: nunca derruba a coleta principal
            print(f"AIS tentativa {tentativa}/3 falhou: {type(e).__name__}: {e}")
    if eventos is None:
        print("Coleta AIS ignorada nesta rodada.")
        return 0
    consolidar(eventos, agora)
    print(f"AIS: {len(eventos)} mensagens, {len({d['mmsi'] for _, d in eventos})} navios.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
