import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import estadia as e  # noqa: E402

B = "-03:00"


def t(h, m=0, dia=29):
    return f"2026-11-{dia:02d}T{h:02d}:{m:02d}:00{B}"


PER = [dict(berco="PP-1", mmsi="1", navio="MADRE DE DEUS", imo="9492050", calado_ais="14.6", antes_visto_em=t(10, 30),
            desde=t(11, 15), ate=t(12), leituras=3, fim="saiu", saiu_visto_em=t(20, 10))]
OCUP = [dict(berco="PP-1", navio="MADRE DE DEUS", imo="9492050", entrada_pob=t(5), entrada_situacao="realizada (provável)",
             saida_pob=t(20), saida_situacao="realizada (provável)", horas_atracado="15.0")]


def test_estadia_completa_com_ais():
    r = e.estadias(OCUP, [], PER)[0]
    assert r["tempo_tipo"] == "completo" and r["horas_atracado"] == "15.0"
    assert r["manobra_entrada_min"] == "375"          # POB 05:00 -> AIS parado 11:15
    assert r["faixa_entrada_min"] == "45"             # visto fora 10:30, parado 11:15
    assert r["manobra_saida_min"] == "10"             # POB saída 20:00 -> fora 20:10
    assert r["status_ais"] == "coerente"


def test_entrada_antes_da_coleta_nao_vira_atracacao():
    o = [dict(berco="PS-1", navio="DELOS C", imo="1", entrada_pob=t(18, 22, 28), entrada_situacao="já atracado no início da coleta")]
    r = e.estadias(o, [], [])[0]
    assert r["tempo_tipo"].startswith("parcial") and "entrada antes da coleta" in r["tempo_tipo"]
    assert r["status_ais"] == "sem AIS" and r["manobra_entrada_min"] == ""


def test_ais_antes_do_pob_e_sinalizado():
    per = [dict(PER[0], desde=t(3), antes_visto_em="", saiu_visto_em="")]
    r = e.estadias(OCUP, [], per)[0]
    assert "AIS parado antes do POB de entrada" in r["status_ais"]


def test_ais_fora_da_janela_nao_e_ligado():
    per = [dict(PER[0], desde=t(10, 0, 27), saiu_visto_em=t(10, 0, 27))]      # dois dias antes
    r = e.estadias(OCUP, [], per)[0]
    assert r["status_ais"] == "sem AIS"


def test_navio_diferente_no_mesmo_berco_nao_casa():
    per = [dict(PER[0], imo="999", navio="OUTRO")]
    assert e.estadias(OCUP, [], per)[0]["status_ais"] == "sem AIS"


def test_ligacao_por_nome_quando_falta_imo():
    per = [dict(PER[0], imo="")]
    assert e.estadias([dict(OCUP[0], imo="")], [], per)[0]["manobra_entrada_min"] == "375"


MAN = [dict(id="a", navio="MADRE DE DEUS", imo="9492050", movimento="E", berco_entrada="PP-1", berco_saida="",
            situacao="realizada (provável)", pob_inicial=t(3), pob_final=t(5), n_reprogramacoes="1", saiu_da_lista_em=t(7, 45)),
       dict(id="b", navio="X", imo="2", movimento="S", berco_entrada="", berco_saida="PS-1",
            situacao="cancelada (provável)", pob_inicial=t(1), pob_final=t(1), n_reprogramacoes="0", saiu_da_lista_em=t(0, 30)),
       dict(id="c", navio="Y", imo="3", movimento="E", berco_entrada="PS-2", berco_saida="", situacao="programada",
            pob_inicial="", pob_final="", n_reprogramacoes="0", saiu_da_lista_em="")]


def test_programacao():
    r = {x["id"]: x for x in e.programacao(MAN, PER)}
    assert set(r) == {"a", "b"}                       # sem POB final não entra
    assert r["a"]["deslocamento_min"] == "120" and r["a"]["lista_apos_pob_min"] == "165"
    assert r["a"]["ais_apos_pob_min"] == "375"
    assert r["b"]["lista_apos_pob_min"] == ""         # cancelada: sair da lista não é conclusão
    assert r["b"]["deslocamento_min"] == "0"


def test_csv_gravado(tmp_path, monkeypatch):
    monkeypatch.setattr(e, "ARQ_ESTADIAS", tmp_path / "e.csv")
    monkeypatch.setattr(e, "ARQ_PROGRAMACAO", tmp_path / "p.csv")
    est, prog = e.calcular(OCUP, MAN, PER)
    e.gravar(est, prog)
    assert (tmp_path / "e.csv").read_text().startswith("berco,navio")
    assert (tmp_path / "p.csv").read_text().startswith("id,navio")


GEO = [{"berco": "PP-1", "lat": "-22.82066", "lon": "-43.15249", "raio_m": "60"}]


def pos(nome, h, m, lat, sog):
    return dict(lido_em=t(h, m), nome=nome, lat=str(lat), lon="-43.15249", sog=str(sog), mmsi="9")


MANR = dict(MAN[0], rebocadores="SAAM PATAXÓ, ARTHUR, SAAM CHILE", berco_entrada="PP-1", pob_final=t(15))


def test_rebocadores_corroboram_so_em_movimento():
    p = [pos("SAAM PATAXO", 14, 15, -22.83, 6),       # ~1 km, 6 nós, sem acento no AIS
         pos("ARTHUR", 14, 30, -22.822, 3),
         pos("SAAM CHILE", 14, 30, -22.8207, 0.1)]     # parado junto ao berço: não conta
    r = e.evidencia_rebocadores(MANR, "PP-1", e.coletor.dt(MANR["pob_final"]), p, GEO, e.coletor.dt(t(20)))
    assert r["reb_vistos"] == "2" and r["reb_status"] == "corroborada" and r["reb_designados"] == "3"
    assert r["reb_primeira"] == t(14, 15) and r["reb_ultima"] == t(14, 30)


def test_rebocador_parado_nao_corrobora():
    p = [pos("ARTHUR", 15, 0, -22.8207, 0.2), pos("SAAM CHILE", 15, 0, -22.8207, 0.0)]
    r = e.evidencia_rebocadores(MANR, "PP-1", e.coletor.dt(MANR["pob_final"]), p, GEO, e.coletor.dt(t(20)))
    assert r["reb_status"] == "sem corroboração" and r["reb_vistos"] == "0"


def test_sem_leitura_dos_rebocadores_e_cobertura():
    r = e.evidencia_rebocadores(MANR, "PP-1", e.coletor.dt(MANR["pob_final"]), [], GEO, e.coletor.dt(t(20)))
    assert r["reb_status"] == "sem leitura AIS dos rebocadores"


def test_fora_da_janela_e_manobra_futura():
    longe = [pos("ARTHUR", 10, 0, -22.83, 6)]                  # 5 h antes do POB
    assert e.evidencia_rebocadores(MANR, "PP-1", e.coletor.dt(MANR["pob_final"]), longe, GEO, e.coletor.dt(t(20)))["reb_status"] == "sem leitura AIS dos rebocadores"
    assert e.evidencia_rebocadores(MANR, "PP-1", e.coletor.dt(MANR["pob_final"]), longe, GEO, e.coletor.dt(t(12)))["reb_status"] == ""
    assert e.evidencia_rebocadores(dict(MANR, rebocadores=""), "PP-1", e.coletor.dt(MANR["pob_final"]), [], GEO, e.coletor.dt(t(20)))["reb_status"] == "sem rebocadores informados"


def test_rebocadores_fora_da_validacao_de_navio():
    import ais_validacao as v
    nomes = v.nomes_rebocadores([dict(rebocadores="SAAM PATAXÓ, ARTHUR")])
    ps = [dict(nome="SAAM PATAXO"), dict(nome="Arthur "), dict(nome="MADRE DE DEUS")]
    assert [x["nome"] for x in v.sem_rebocadores(ps, nomes)] == ["MADRE DE DEUS"]
