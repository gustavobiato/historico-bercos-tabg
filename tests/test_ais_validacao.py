import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ais_validacao as v  # noqa: E402
import coletor  # noqa: E402

TZ = coletor.TZ if hasattr(coletor, "TZ") else None
GEO = [{"berco": "PS-1", "lat": "-22.80535", "lon": "-43.15069", "raio_m": "60"},
       {"berco": "PS-2", "lat": "-22.80518", "lon": "-43.15126", "raio_m": "60"}]


def test_distancia_aprox():
    assert 100 < v.distancia_m(-22.80, -43.15, -22.801, -43.15) < 120


def test_geofence_pega_o_mais_proximo():
    assert v.berco_da_posicao(-22.80518, -43.15126, GEO) == "PS-2"
    assert v.berco_da_posicao(-22.80535, -43.15069, GEO) == "PS-1"
    assert v.berco_da_posicao(-22.82, -43.15, GEO) is None


def test_nome_equivalente():
    assert v.mesmo_navio("DELOS C", "DELOS C")
    assert v.mesmo_navio("TARUCA", "Taruca ")
    assert not v.mesmo_navio("TARUCA", "DELOS C")
    assert not v.mesmo_navio("", "DELOS C")


def test_parados_ignora_navio_em_movimento():
    pos = [{"lido_em": "2026-11-29T10:00:00-03:00", "mmsi": "1", "nome": "A", "lat": "-22.80518", "lon": "-43.15126", "sog": "0"},
           {"lido_em": "2026-11-29T10:15:00-03:00", "mmsi": "2", "nome": "B", "lat": "-22.80518", "lon": "-43.15126", "sog": "3.2"}]
    r = v.parados_por_berco(pos, GEO)
    assert [p["mmsi"] for p in r["PS-2"]] == ["1"]


def _rodar(monkeypatch, tmp_path, situacao, posicoes, navios=()):
    import csv
    def grava(nome, campos, linhas):
        with (tmp_path / nome).open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=campos); w.writeheader(); w.writerows(linhas)
    grava("g.csv", ["berco", "lat", "lon", "raio_m", "fonte"], [{**g, "fonte": ""} for g in GEO])
    grava("p.csv", ["lido_em", "mmsi", "nome", "lat", "lon", "sog", "status_nav", "hora_utc"], [{**p, "status_nav": "5", "hora_utc": ""} for p in posicoes])
    grava("n.csv", ["mmsi", "imo", "nome", "calado", "destino", "visto_em"], list(navios))
    monkeypatch.setattr(v, "ARQ_GEOFENCE", tmp_path / "g.csv")
    monkeypatch.setattr(v, "ARQ_AIS_POS", tmp_path / "p.csv")
    monkeypatch.setattr(v, "ARQ_AIS_NAVIOS", tmp_path / "n.csv")
    agora = datetime(2026, 11, 29, 13, 0, tzinfo=coletor.TZ)
    return {r["berco"]: r for r in v.validar(situacao, agora)}


def _p(mmsi, nome, h="12:00", lat="-22.80518", lon="-43.15126"):
    return {"lido_em": f"2026-11-29T{h}:00-03:00", "mmsi": mmsi, "nome": nome, "lat": lat, "lon": lon, "sog": "0"}


def test_confirmado(monkeypatch, tmp_path):
    r = _rodar(monkeypatch, tmp_path, [{"berco": "PS-2", "status": "ocupado", "navio": "TARUCA"}], [_p("9", "TARUCA")])
    assert r["PS-2"]["status"] == "confirmado"


def test_divergente_outro_navio(monkeypatch, tmp_path):
    r = _rodar(monkeypatch, tmp_path, [{"berco": "PS-2", "status": "ocupado", "navio": "TARUCA"}], [_p("9", "OUTRO NAVIO")])
    assert r["PS-2"]["status"] == "divergente"


def test_divergente_painel_livre(monkeypatch, tmp_path):
    r = _rodar(monkeypatch, tmp_path, [{"berco": "PS-2", "status": "livre"}], [_p("9", "TARUCA")])
    assert r["PS-2"]["status"] == "divergente"


def test_sem_sinal_quando_leitura_antiga(monkeypatch, tmp_path):
    r = _rodar(monkeypatch, tmp_path, [{"berco": "PS-1", "status": "ocupado", "navio": "DELOS C"}],
               [_p("9", "DELOS C", h="03:00", lat="-22.80535", lon="-43.15069")])
    assert r["PS-1"]["status"] == "sem sinal"


def test_nome_vem_de_ais_navios_se_posicao_sem_nome(monkeypatch, tmp_path):
    r = _rodar(monkeypatch, tmp_path, [{"berco": "PS-2", "status": "ocupado", "navio": "TARUCA"}], [_p("9", "")],
               [{"mmsi": "9", "imo": "9331402", "nome": "TARUCA", "calado": "", "destino": "", "visto_em": ""}])
    assert r["PS-2"]["status"] == "confirmado" and r["PS-2"]["imo_ais"] == "9331402"


def test_periodos_atracacao_e_saida():
    pos = [_p("9", "TARUCA", "08:00", "-22.80000", "-43.15000") | {"sog": "6"},
           _p("9", "TARUCA", "09:00"), _p("9", "TARUCA", "10:00"),
           _p("9", "TARUCA", "12:00", "-22.80100", "-43.15100") | {"sog": "4"}]
    r = v.periodos(pos, GEO, {"9": {"imo": "9331402", "nome": "TARUCA", "calado": "8.5"}})
    assert len(r) == 1
    p = r[0]
    assert (p["berco"], p["leituras"], p["fim"]) == ("PS-2", 2, "saiu")
    assert p["antes_visto_em"].endswith("08:00:00-03:00") and p["desde"].endswith("09:00:00-03:00")
    assert p["ate"].endswith("10:00:00-03:00") and p["saiu_visto_em"].endswith("12:00:00-03:00")


def test_periodo_em_andamento():
    r = v.periodos([_p("9", "TARUCA", "09:00"), _p("9", "TARUCA", "10:00")], GEO, {})
    assert r[0]["fim"] == "no berço" and r[0]["saiu_visto_em"] == ""


def test_status_saiu_quando_ais_ve_navio_deixar_o_berco(monkeypatch, tmp_path):
    pos = [_p("9", "TARUCA", "09:00"), _p("9", "TARUCA", "10:00"), _p("9", "TARUCA", "12:00", "-22.80100", "-43.15100") | {"sog": "4"}]
    r = _rodar(monkeypatch, tmp_path, [{"berco": "PS-2", "status": "ocupado", "navio": "TARUCA"}], pos)
    assert r["PS-2"]["status"] == "saiu" and r["PS-2"]["saida_ais"].endswith("12:00:00-03:00")
