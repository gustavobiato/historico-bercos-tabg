import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tempo_coletor as t  # noqa: E402


def test_hora_atual_pega_hora_cheia():
    h = {"time": ["2026-11-29T12:00", "2026-11-29T13:00"], "wave_height": [0.2, 0.3]}
    agora = datetime(2026, 11, 29, 13, 14, tzinfo=t.TZ)
    assert t.hora_atual(h, agora)["wave_height"] == 0.3
