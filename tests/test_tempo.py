import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tempo_coletor as t  # noqa: E402


def test_hora_atual_pega_hora_cheia():
    h = {"time": ["2026-11-29T12:00", "2026-11-29T13:00"], "wave_height": [0.2, 0.3]}
    agora = datetime(2026, 11, 29, 13, 14, tzinfo=t.TZ)
    assert t.hora_atual(h, agora)["wave_height"] == 0.3


def test_previsao_une_tempo_e_mar_e_corta_passado():
    agora = datetime(2026, 11, 29, 13, 14, tzinfo=t.TZ)
    tempo = {"hourly": {"time": ["2026-11-29T12:00", "2026-11-29T13:00", "2026-11-29T14:00"],
                        "wind_speed_10m": [1, 2, 3], "wind_gusts_10m": [4, 5, 6], "precipitation": [0, 0.1, 0.2]}}
    mar = {"hourly": {"time": ["2026-11-29T13:00", "2026-11-29T14:00"], "wave_height": [0.5, 0.6]}}
    r = t.previsao("X", tempo, mar, agora)
    assert [x["hora"] for x in r] == ["2026-11-29T12:00", "2026-11-29T13:00", "2026-11-29T14:00"]
    assert r[2]["vento_kmh"] == 3 and r[2]["onda_m"] == 0.6 and r[0]["corrente_kmh"] is None and r[0]["onda_m"] is None


def test_previsao_sem_mar():
    agora = datetime(2026, 11, 29, 13, 0, tzinfo=t.TZ)
    tempo = {"hourly": {"time": ["2026-11-29T13:00"], "wind_speed_10m": [1], "wind_gusts_10m": [2], "precipitation": [0]}}
    assert t.previsao("X", tempo, None, agora)[0]["onda_m"] is None


def test_previsao_descarta_alem_de_72h_passadas_e_7d_futuros():
    agora = datetime(2026, 11, 29, 13, 0, tzinfo=t.TZ)
    horas = ["2026-11-26T12:00", "2026-11-26T13:00", "2026-12-06T12:00", "2026-12-06T13:00"]
    tempo = {"hourly": {"time": horas, "wind_speed_10m": [1] * 4, "wind_gusts_10m": [1] * 4, "precipitation": [0] * 4}}
    assert [x["hora"] for x in t.previsao("X", tempo, None, agora)] == ["2026-11-26T13:00", "2026-12-06T12:00"]


XML_ALERTARIO = """<?xml version="1.0" encoding="UTF-8"?>
<estacoes hora="2026-12-16T17:53:02">
  <estacao id="8" nome="Ilha do Governador" type="plv">
    <localizacao bacia="Baía de Guanabara" latitude="-22.818056" longitude="-43.210278"/>
    <chuvas hora="2026-12-16T17:50:00" m05="0.4" m10="0.8" m15="1.0" h01="16.8" h04="19.0" h24="21.8" h96="23.6" mes="126.0"/>
  </estacao>
  <estacao id="11" nome="Irajá" type="met">
    <localizacao bacia="Baía de Guanabara" latitude="-22.826944" longitude="-43.336944"/>
    <chuvas hora="2026-12-16T17:50:00" m05="1.2" m10="2.6" m15="2.8" h01="12.4" h04="14.2" h24="17.2" h96="22.0" mes="88.4"/>
  </estacao>
</estacoes>"""


def test_interpreta_chuva_observada_alertario():
    import tempo_coletor as t
    agora = t.datetime(2026, 12, 16, 17, 55, tzinfo=t.TZ)
    r = t.interpretar_alertario(XML_ALERTARIO, agora)
    assert len(r) == 1 and r[0]["estacao"] == "Ilha do Governador"
    assert r[0]["m15"] == 1.0 and r[0]["h01"] == 16.8 and r[0]["hora"] == "2026-12-16T17:50:00"
    assert [x["estacao"] for x in t.interpretar_alertario(XML_ALERTARIO, agora, ["IRAJA"])] == ["Irajá"]   # sem acento/caixa


def test_chuva_observada_aceita_valor_ausente():
    import tempo_coletor as t
    xml = XML_ALERTARIO.replace('m15="1.0"', 'm15="None"')
    assert t.interpretar_alertario(xml, t.datetime(2026, 12, 16, tzinfo=t.TZ))[0]["m15"] is None


def test_interpreta_metar_json():
    import tempo_coletor as t
    agora = t.datetime(2026, 12, 16, 18, 30, tzinfo=t.TZ)
    js = [{"icaoId": "SBRJ", "obsTime": 1797444000, "wdir": 200, "wspd": 22, "wgst": None},
          {"icaoId": "SBGL", "obsTime": 1797444000, "wdir": "VRB", "wspd": 3, "wgst": 15},
          {"icaoId": "SBGL", "obsTime": 1797447600, "wdir": 100, "wspd": None}]
    r = t.interpretar_metar(js, agora)
    assert [x["estacao"] for x in r] == ["SBRJ", "SBGL"]
    assert r[0]["obs_utc"] == "2026-12-16T18:00Z"
    assert r[0]["vento_kt"] == 22.0 and r[0]["dir"] == 200 and r[0]["rajada_kt"] == ""
    assert r[1]["dir"] == "" and r[1]["rajada_kt"] == 15
