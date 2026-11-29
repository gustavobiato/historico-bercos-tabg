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
