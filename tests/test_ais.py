import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ais_coletor as ais  # noqa: E402


def test_interpreta_posicao_e_estatico():
    pos = {"MessageType": "PositionReport",
           "MetaData": {"MMSI": 538004501, "ShipName": "EXPERIENCE ", "latitude": -22.8, "longitude": -43.1,
                        "time_utc": "2026-11-29 13:00:00.1 +0000 UTC"},
           "Message": {"PositionReport": {"Sog": 0.1, "NavigationalStatus": 5}}}
    est = {"MessageType": "ShipStaticData", "MetaData": {"MMSI": 538004501, "ShipName": "EXPERIENCE"},
           "Message": {"ShipStaticData": {"ImoNumber": 9638525, "Name": "EXPERIENCE", "MaximumStaticDraught": 12.0,
                                          "Destination": "RIO "}}}
    t, d = ais.interpretar(pos)
    assert t == "pos" and d["mmsi"] == "538004501" and d["nome"] == "EXPERIENCE" and d["sog"] == 0.1
    t, d = ais.interpretar(est)
    assert t == "static" and d["imo"] == "9638525" and d["destino"] == "RIO"
    assert ais.interpretar({"MessageType": "Outro", "MetaData": {}}) is None


def test_consolida_ultima_posicao_e_cadastro(tmp_path, monkeypatch):
    monkeypatch.setattr(ais, "ARQ_POS", tmp_path / "pos.csv")
    monkeypatch.setattr(ais, "ARQ_NAVIOS", tmp_path / "navios.csv")
    ev = [("pos", dict(mmsi="1", nome="A", lat=-22.8, lon=-43.1, sog=0.0, status_nav=5, hora_utc="x")),
          ("pos", dict(mmsi="1", nome="A", lat=-22.81, lon=-43.11, sog=0.0, status_nav=5, hora_utc="y")),
          ("static", dict(mmsi="1", imo="9638525", nome="A", calado=12.0, destino=""))]
    ais.consolidar(ev, datetime(2026, 11, 29, 10, 0, tzinfo=ais.TZ))
    pos = ais.ler(ais.ARQ_POS)
    assert len(pos) == 1 and pos[0]["lat"] == "-22.81"
    assert ais.ler(ais.ARQ_NAVIOS)[0]["imo"] == "9638525"
