"""Testes com HTML sintético no formato observado no site. Rodar: python -m pytest -q"""
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import coletor  # noqa: E402

CAB = ("<tr><th>POB</th><th>Navio</th><th>Cal</th><th>LOA</th><th>Boca</th><th>DWT</th>"
       "<th>GT</th><th>M</th><th>De</th><th>BD</th><th>Canal</th><th>Para</th><th>BD</th>"
       "<th>CTB</th><th>RB</th><th>EMP.RB</th><th>Agência</th></tr>")
IMOS = {"NORDIC RIO": "9351799", "CAP SANTOS": "9400000", "MSC DOMITILLE": "9720201",
        "OUTRO": "9000000", "STENA": "9500000", "EXPERIENCE": "9638525"}


def linha(pob, navio, m, de, para, rb="2"):
    return (f"<tr><td>{pob}</td><td>{navio}<div>IMO {IMOS[navio]} | MMSI 710003840</div></td>"
            f"<td>8,40</td><td>182,47</td><td>25,20</td><td>23821</td><td>18017</td><td>{m}</td>"
            f"<td>{de}</td><td>BE</td><td></td><td>{para}</td><td>BB</td><td></td><td>{rb}</td>"
            f"<td>SAAM</td><td>WIL</td></tr>")


def pagina(*linhas_gb, linhas_sep=()):
    return ("<html><body><table>"
            "<tr><td>BAÍA DE GUANABARA</td><td>BARRA RESTRITA DESDE 28/11/2026 06:23</td></tr>"
            + CAB + "".join(linhas_gb) +
            "<tr><td>BAÍA DE SEPETIBA</td><td></td></tr>" + CAB + "".join(linhas_sep) +
            "</table></body></html>")


@pytest.fixture(autouse=True)
def arquivos(tmp_path, monkeypatch):
    for nome in ("OBS", "MANOBRAS", "ALTERACOES", "OCUPACAO", "SITUACAO", "BARRA", "INICIAIS"):
        orig = getattr(coletor, f"ARQ_{nome}")
        monkeypatch.setattr(coletor, f"ARQ_{nome}", tmp_path / orig.name)
    return tmp_path


def ler(quando, *linhas_gb):
    """Simula uma leitura em 'dd/mm hh:mm' (2026) e consolida."""
    d, h = quando.split()
    t = datetime(2026, int(d[3:5]), int(d[:2]), int(h[:2]), int(h[3:]), tzinfo=coletor.TZ)
    obs, n = coletor.extrair_manobras(pagina(*linhas_gb), t)
    assert n == 2
    coletor.acrescentar_observacoes(obs)
    return {m["id"]: m for m in coletor.consolidar(obs, t)}


def por_navio(man, navio, mov):
    return next(m for m in man.values() if m["navio"] == navio and m["movimento"] == mov)


def csv(arquivos, nome):
    return coletor.ler_csv(arquivos / nome)


# ---------------------------------------------------------------- extração
def test_extracao_e_filtro():
    t = datetime(2026, 11, 28, 18, 0, tzinfo=coletor.TZ)
    obs, _ = coletor.extrair_manobras(pagina(
        linha("28/11 17:00", "MSC DOMITILLE", "E", "TECONT3", "FUND"),
        linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PP 1"),
        linhas_sep=[linha("28/11 20:00", "OUTRO", "E", "FUND", "PP-1")]), t)
    assert [o["navio"] for o in obs] == ["NORDIC RIO"]   # Sepetiba fica de fora
    o = obs[0]
    assert o["berco_entrada"] == "PP-1" and o["berco_saida"] == ""
    assert o["imo"] == "9351799" and o["bd_para"] == "BB"
    assert o["pob_iso"].startswith("2026-11-28T19:00")


def test_todos_os_bercos(monkeypatch):
    monkeypatch.setattr(coletor, "TODOS_BERCOS", True)
    t = datetime(2026, 11, 28, 18, 0, tzinfo=coletor.TZ)
    obs, _ = coletor.extrair_manobras(pagina(
        linha("28/11 17:00", "MSC DOMITILLE", "S", "TECONT3", "BARRA")), t)
    assert obs[0]["berco_saida"] == "TECONT3" and obs[0]["berco_entrada"] == ""


# ---------------------------------------------------------------- horários
def test_vale_o_horario_mais_recente():
    ler("28/11 12:00", linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PP-1"))
    ler("28/11 12:30", linha("28/11 22:00", "NORDIC RIO", "E", "FUND", "PP-1"))  # atrasou
    man = ler("28/11 13:00", linha("28/11 16:00", "NORDIC RIO", "E", "FUND", "PP-1"))  # antecipou
    assert len(man) == 1
    m = por_navio(man, "NORDIC RIO", "E")
    assert m["pob_inicial"].startswith("2026-11-28T19:00")
    assert m["pob_final"].startswith("2026-11-28T16:00")
    assert m["n_reprogramacoes"] == "2"


def test_horario_muito_diferente_continua_mesma_manobra():
    ler("28/11 12:00", linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PP-1"))
    man = ler("28/11 12:30", linha("02/12 08:00", "NORDIC RIO", "E", "FUND", "PP-1"))
    assert len(man) == 1


def test_troca_de_berco_do_mesmo_navio(arquivos):
    ler("28/11 12:00", linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PP-1"))
    man = ler("28/11 12:30", linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PS-2"))
    assert len(man) == 1
    assert por_navio(man, "NORDIC RIO", "E")["berco_entrada"] == "PS-2"
    assert "troca de berço" in [a["tipo"] for a in csv(arquivos, "alteracoes.csv")]


# ---------------------------------------------------------------- berços
def test_entrada_e_saida_confirmam_atracacao(arquivos):
    e = linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PP-1")
    ler("28/11 18:00", e)
    ler("28/11 19:30")
    ler("28/11 20:00")                                   # entrada saiu da lista
    s = linha("30/11 08:00", "NORDIC RIO", "S", "PP-1", "BARRA")
    man = ler("29/11 10:00", s)
    assert por_navio(man, "NORDIC RIO", "E")["situacao"] == coletor.REALIZADA_CONFIRMADA
    oc = csv(arquivos, "ocupacao_bercos.csv")
    assert len(oc) == 1 and oc[0]["berco"] == "PP-1" and oc[0]["horas_atracado"] == "37.0"
    sit = {s["berco"]: s for s in csv(arquivos, "situacao_bercos.csv")}
    assert sit["PP-1"]["status"] == "ocupado" and sit["PP-1"]["navio"] == "NORDIC RIO"


def test_nova_entrada_sem_saida_e_troca_de_navio(arquivos):
    ler("28/11 10:00", linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PP-1"))
    man = ler("28/11 10:30",
              linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PP-1"),
              linha("28/11 21:00", "CAP SANTOS", "E", "FUND", "PP-1"))
    x, y = por_navio(man, "NORDIC RIO", "E"), por_navio(man, "CAP SANTOS", "E")
    assert x["situacao"] == coletor.TROCA_NAVIO and x["substituida_por"] == "CAP SANTOS"
    assert y["substitui"] == "NORDIC RIO"
    oc = csv(arquivos, "ocupacao_bercos.csv")
    assert [p["navio"] for p in oc] == ["CAP SANTOS"]    # só um navio no berço


def test_saida_que_chega_depois_corrige_a_conclusao():
    e = linha("28/11 12:00", "NORDIC RIO", "E", "FUND", "PP-1")
    ler("28/11 10:00", e); ler("28/11 11:30", e)
    ler("28/11 12:30")
    ler("28/11 13:00")                                   # NORDIC entrou
    man = ler("28/11 14:00", linha("29/11 10:00", "CAP SANTOS", "E", "FUND", "PP-1"))
    assert por_navio(man, "NORDIC RIO", "E")["situacao"] == coletor.TROCA_NAVIO
    # A saída do NORDIC é publicada depois: o histórico é recalculado
    man = ler("28/11 15:00",
              linha("29/11 08:00", "NORDIC RIO", "S", "PP-1", "BARRA"),
              linha("29/11 10:00", "CAP SANTOS", "E", "FUND", "PP-1"))
    assert por_navio(man, "NORDIC RIO", "E")["situacao"] == coletor.REALIZADA_CONFIRMADA
    assert por_navio(man, "CAP SANTOS", "E")["substitui"] == ""


def test_mudanca_entre_bercos(arquivos):
    e = linha("28/11 12:00", "NORDIC RIO", "E", "FUND", "PP-1")
    ler("28/11 10:00", e); ler("28/11 11:30", e)
    ler("28/11 12:30"); ler("28/11 13:00")
    ler("29/11 09:00", linha("29/11 10:00", "NORDIC RIO", "M", "PP-1", "PS-2"))
    oc = {p["berco"]: p for p in csv(arquivos, "ocupacao_bercos.csv")}
    assert oc["PP-1"]["saida_pob"].startswith("2026-11-29T10:00")
    assert oc["PS-2"]["entrada_pob"].startswith("2026-11-29T10:00")


def test_navio_ja_atracado_antes_da_coleta(arquivos):
    ler("28/11 10:00", linha("28/11 15:00", "STENA", "S", "PS-1", "BARRA"))
    oc = csv(arquivos, "ocupacao_bercos.csv")
    assert oc[0]["navio"] == "STENA" and "antes do início" in oc[0]["observacao"]


# ---------------------------------------------------------------- lista
def test_oscilacao_nao_encerra():
    l = linha("28/11 23:00", "NORDIC RIO", "E", "FUND", "PP-1")
    ler("28/11 18:00", l)
    man = ler("28/11 18:30")                             # sumiu 1 vez
    assert por_navio(man, "NORDIC RIO", "E")["situacao_lista"] == coletor.NA_LISTA


def test_cancelada_e_reaberta():
    l = linha("28/11 22:00", "NORDIC RIO", "E", "FUND", "PP-1")
    ler("28/11 14:00", l); ler("28/11 14:30")
    man = ler("28/11 15:00")
    assert por_navio(man, "NORDIC RIO", "E")["situacao"] == coletor.CANCELADA
    man = ler("28/11 16:00", linha("29/11 03:00", "NORDIC RIO", "E", "FUND", "PP-1"))
    assert len(man) == 1
    assert por_navio(man, "NORDIC RIO", "E")["situacao"] == coletor.PROGRAMADA


def test_virada_de_ano():
    ref = datetime(2026, 12, 31, 23, 0, tzinfo=coletor.TZ)
    assert coletor.pob_para_datetime("01/01 02:00", ref).year == 2027


def test_intervalo_longo_entre_leituras_nao_vira_cancelamento():
    # Última leitura com o navio 4h30 antes do POB; próximas leituras só depois
    s = linha("24/11 06:00", "NORDIC RIO", "S", "PP-1", "BARRA")
    ler("24/11 01:30", s)
    ler("24/11 07:00")
    man = ler("24/11 07:30")
    assert por_navio(man, "NORDIC RIO", "S")["situacao"] == coletor.REALIZADA_PROVAVEL


# ---------------------------------------------------------------- barra
def pagina_barra(status_gb):
    return ("<html><body><table>"
            f"<tr><td>BAÍA DE GUANABARA</td><td>{status_gb}</td></tr>" + CAB +
            "<tr><td>BAÍA DE SEPETIBA</td><td>BARRA ABERTA</td></tr>" + CAB +
            "</table></body></html>")


def test_interpretar_barra():
    st = coletor.interpretar_barra("BARRA RESTRITA DESDE 28/11/2026 06:23 Barra Grande restrita a 10,50m de calado.")
    assert st["situacao"] == "RESTRITA"
    assert st["desde"].startswith("2026-11-28T06:23")
    assert st["detalhes"].startswith("Barra Grande")
    assert coletor.interpretar_barra("BARRA ABERTA")["situacao"] == "ABERTA"
    assert coletor.interpretar_barra("algo novo")["situacao"] == "NÃO INFORMADA"


def test_linha_do_tempo_da_barra(arquivos):
    def le(h, status):
        t = datetime(2026, 11, 28, h, 0, tzinfo=coletor.TZ)
        areas = coletor.extrair_status_areas(pagina_barra(status))
        assert [a["area"] for a in areas] == ["BAÍA DE GUANABARA"]   # filtro de área
        return coletor.atualizar_restricoes(areas, t)

    le(10, "BARRA RESTRITA DESDE 28/11/2026 06:23 Calado máx 10,50m")
    p = le(11, "BARRA RESTRITA DESDE 28/11/2026 06:23 Calado máx 10,50m")
    assert len(p) == 1 and p[0]["n_leituras"] == "2"
    assert p[0]["inicio"].startswith("2026-11-28T06:23")
    p = le(12, "BARRA FECHADA DESDE 28/11/2026 11:40 Mau tempo")
    assert len(p) == 2
    assert p[0]["fim"].startswith("2026-11-28T11:40")
    assert p[1]["situacao"] == "FECHADA" and p[1]["inicio"].startswith("2026-11-28T11:40")
    p = le(15, "BARRA ABERTA")                                      # sem "desde"
    assert p[1]["fim"].startswith("2026-11-28T15:00")
    assert p[2]["situacao"] == "ABERTA" and p[2]["fim"] == ""


def test_status_da_barra_com_tabela_aninhada():
    # Como no site: a linha da área ENVOLVE a tabela de manobras
    html = ("<html><body><table><tr><td>BAÍA DE GUANABARA</td>"
            "<td>BARRA RESTRITA DESDE 28/11/2026 06:23 Canal Varrido fechado para saídas noturnas"
            "<table>" + CAB + linha("28/11 17:00", "MSC DOMITILLE", "E", "TECONT3", "FUND") +
            "</table></td></tr></table></body></html>")
    areas = coletor.extrair_status_areas(html)
    st = coletor.interpretar_barra(areas[0]["texto"])
    assert st["detalhes"] == "Canal Varrido fechado para saídas noturnas"
    t = datetime(2026, 11, 28, 18, 0, tzinfo=coletor.TZ)
    obs, _ = coletor.extrair_manobras(html.replace("TECONT3", "PP-1"), t)
    assert "MSC" not in obs[0]["status_area"]


def test_celula_rb_com_tabela_de_rebocadores_aninhada():
    # Como no site: a célula RB traz dentro a tabela de rebocadores
    rb = ("<table><tr><td>REBOCADOR</td><td>FAINAS 1 ATR 2 DES 3 PON 4 NAV</td></tr>"
          "<tr><td>SAAM PATAXÓ [52,81] (AZ) ⚪ ⚪ ⚪ ⚪</td></tr></table>")
    html = pagina(linha("28/11 19:00", "NORDIC RIO", "E", "FUND", "PP-1"))
    html_rb = html.replace("<td>2</td><td>SAAM</td>", f"<td>{rb}</td><td>SAAM</td>")
    assert "REBOCADOR" in html_rb
    t = datetime(2026, 11, 28, 18, 0, tzinfo=coletor.TZ)
    obs, _ = coletor.extrair_manobras(html_rb, t)
    assert obs[0]["rb"] == "" and obs[0]["emp_rb"] == "SAAM"
    assert obs[0]["imo"] == "9351799" and obs[0]["agencia"] == "WIL"
    # Sem a tabela aninhada, mas com o texto solto, também não passa
    assert coletor.texto_celula(coletor.BeautifulSoup(
        "<td>REBOCADOR FAINAS 1 ATR SAAM PATAXÓ</td>", "html.parser").td) == ""


def test_aparecer_rebocadores_nao_gera_alteracao(arquivos):
    rb = "<table><tr><td>REBOCADOR FAINAS 1 ATR</td></tr><tr><td>SAAM PATAXÓ [52,81]</td></tr></table>"
    l = linha("28/11 22:00", "NORDIC RIO", "E", "FUND", "PP-1")
    ler("28/11 10:00", l)
    ler("28/11 11:00", l.replace("<td>2</td><td>SAAM</td>", f"<td>{rb}</td><td>SAAM</td>"))
    tipos = [a["campo"] for a in csv(arquivos, "alteracoes.csv")]
    assert "rb" not in tipos


FIXTURE_RB = Path(__file__).parent / "fixtures" / "celula_rb_real.html"


def celula_real():
    return coletor.BeautifulSoup(FIXTURE_RB.read_text(encoding="utf-8"), "html.parser").td


def test_rebocadores_do_html_real():
    t = coletor.extrair_rebocadores(celula_real())
    assert [x["nome"] for x in t] == ["SAAM PATAXÓ", "SAAM PARECI", "ARTHUR", "SAAM CHILE"]
    assert t[0]["tracao"] == "52,81" and t[0]["tipo"] == "AZ"
    # status = cor do símbolo: ATR vermelho, DES verde, PON verde/vermelho, NAV vermelho
    assert t[0]["fainas"] == ["vermelho", "verde", "verde", "vermelho"]
    assert t[2]["fainas"] == ["vermelho", "verde", "vermelho", "vermelho"]
    assert not any(x["destaque"] for x in t)
    # a célula, sem a tabela de rebocadores, fica vazia (nada de CSS nem texto solto)
    assert coletor.texto_celula(celula_real()) == ""


def test_rebocadores_plano_b_por_texto():
    cel = coletor.BeautifulSoup(
        "<td>REBOCADOR FAINAS 1 ATR 2 DES 3 PON 4 NAV SAAM PATAXÓ [52,81] (AZ) ⚪ ⚪ ⚪ ⚪"
        " ARTHUR [70,68] (AZ) ⚪ ⚪ ⚪ ⚪</td>", "html.parser").td
    t = coletor.extrair_rebocadores(cel)
    assert [x["nome"] for x in t] == ["SAAM PATAXÓ", "ARTHUR"] and t[1]["tracao"] == "70,68"
    assert coletor.extrair_rebocadores(coletor.BeautifulSoup("<td></td>", "html.parser").td) == []


def test_rebocadores_na_manobra_e_alteracoes(arquivos):
    import json
    real = FIXTURE_RB.read_text(encoding="utf-8").strip()
    l = linha("28/11 22:00", "NORDIC RIO", "E", "FUND", "PP-1", rb="")
    ler("28/11 10:00", l)                                          # ainda sem rebocadores
    com = l.replace("<td></td><td>SAAM</td>", f"{real}<td>SAAM</td>")
    assert "SimboloFainaVerde" in com
    man = ler("28/11 11:00", com)
    m = por_navio(man, "NORDIC RIO", "E")
    assert m["rebocadores"] == "SAAM PATAXÓ, SAAM PARECI, ARTHUR, SAAM CHILE" and m["rb"] == ""
    assert json.loads(m["rebocadores_detalhe"])[0]["fainas"][1] == "verde"
    alt = lambda: [a for a in csv(arquivos, "alteracoes.csv") if a["campo"] == "rebocadores"]
    assert len(alt()) == 1 and alt()[0]["tipo"] == "rebocadores designados"
    # Só a cor de uma faina mudou: atualiza o detalhe, mas não vira alteração
    mudou = com.replace('<span class="dxgv SimboloFainaVermelho">', '<span class="dxgv SimboloFainaVerde">', 1)
    man = ler("28/11 11:15", mudou)
    assert json.loads(por_navio(man, "NORDIC RIO", "E")["rebocadores_detalhe"])[0]["fainas"][0] == "verde"
    assert len(alt()) == 1
    # Troca de rebocador: vira alteração
    ler("28/11 11:30", com.replace("ARTHUR", "PIONEIRO"))
    assert len(alt()) == 2 and "PIONEIRO" in alt()[1]["valor_novo"]


def test_berco_pg_normaliza_e_monitora():
    assert coletor.local("PG 1") == "PG-1"
    assert coletor.berco("pg2") == "PG-2"
    assert coletor.berco("PS-1") == "PS-1"


def test_navio_inicial_no_pg2_ocupa_ate_a_saida(arquivos, monkeypatch):
    coletor.ARQ_INICIAIS.write_text(
        "berco,navio,imo,desde\nPG-2,EXPERIENCE,9638525,2026-11-28T18:22:19-03:00\n", encoding="utf-8")
    lido = datetime(2026, 11, 29, 9, 0, tzinfo=coletor.TZ)
    ocup, sit = coletor.analisar_bercos([], lido)
    assert ocup[0]["berco"] == "PG-2" and ocup[0]["imo"] == "9638525"
    foto = [s for s in sit if s["berco"] == "PG-2"][0]
    assert foto["status"] == "ocupado" and foto["navio"] == "EXPERIENCE"


def test_saida_do_navio_inicial_fecha_periodo(arquivos):
    coletor.ARQ_INICIAIS.write_text(
        "berco,navio,imo,desde\nPG-2,EXPERIENCE,9638525,2026-11-28T18:22:19-03:00\n", encoding="utf-8")
    ler("29/11 09:00", linha("29/11 14:00", "EXPERIENCE", "S", "PG-2", "BARRA"))
    oc = [p for p in csv(arquivos, "ocupacao_bercos.csv") if p["berco"] == "PG-2"]
    assert len(oc) == 1 and oc[0]["navio"] == "EXPERIENCE"
    assert oc[0]["saida_pob"].startswith("2026-11-29T14:00") and oc[0]["entrada_pob"].startswith("2026-11-28T18:22")


@pytest.mark.parametrize("txt,esperado", [
    ("PS1", "PS-1"), ("PS 1", "PS-1"), ("ps-1", "PS-1"), ("PS–1", "PS-1"), ("P S 2", "P S 2"),
    ("PP 2", "PP-2"), ("PG1", "PG-1"), ("IR 1", "I REDONDA"), ("IR-1", "I REDONDA"), ("I REDONDA", "I REDONDA"), ("I. Redonda", "I REDONDA"), ("Ilha Redonda", "I REDONDA"), ("ic1", "I COMPRIDA"), ("IC-01", "I COMPRIDA"), ("I COMPRIDA", "I COMPRIDA"), ("I. Comprida", "I COMPRIDA"), ("Ilha Comprida", "I COMPRIDA"), ("I  COMPRIDA 1", "I COMPRIDA"),
    ("TECONT3", "TECONT3"), ("A4", "A4")])
def test_normaliza_codigo_de_berco(txt, esperado):
    assert coletor.local(txt) == esperado


def test_bercos_ilha_redonda_e_comprida_monitorados():
    assert coletor.berco("IR 1") == "I REDONDA" and coletor.berco("ILHA REDONDA") == "I REDONDA" and coletor.berco("I COMPRIDA") == "I COMPRIDA" and coletor.berco("IC1") == "I COMPRIDA"
    assert coletor.berco("TECONT3") == ""


def test_migrar_cabecalho_alinha_linhas_antigas_e_novas(tmp_path):
    import csv as _csv
    arq = tmp_path / "x.csv"
    arq.write_text("a,b\n1,2\n3,4,5\n", encoding="utf-8")          # 2ª linha já gravada com 3 campos (a,b,c)
    assert coletor.migrar_cabecalho(arq, ["a", "b", "c"]) is True
    linhas = list(_csv.reader(arq.open(encoding="utf-8")))
    assert linhas == [["a", "b", "c"], ["1", "2", ""], ["3", "4", "5"]]
    assert coletor.migrar_cabecalho(arq, ["a", "b", "c"]) is False   # idempotente


def test_acrescentar_csv_migra_antes_de_acrescentar(tmp_path):
    arq = tmp_path / "y.csv"
    arq.write_text("a,b\n1,2\n", encoding="utf-8")
    coletor.acrescentar_csv(arq, ["a", "b", "c"], [{"a": "9", "b": "8", "c": "7"}])
    assert [r["c"] for r in coletor.ler_csv(arq)] == ["", "7"]
