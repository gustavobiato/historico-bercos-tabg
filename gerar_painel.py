"""Gera docs/index.html (painel autocontido) a partir dos CSVs em data/."""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import ais_validacao
import coletor
import estadia

RAIZ = Path(__file__).resolve().parent
TEMPLATE = RAIZ / "painel" / "template.html"
SAIDA = RAIZ / "docs" / "index.html"
MAX_ALTERACOES = 300


def main() -> None:
    obs = coletor.ler_csv(coletor.ARQ_OBS)
    situacao = coletor.ler_csv(coletor.ARQ_SITUACAO)
    manobras = coletor.ler_csv(coletor.ARQ_MANOBRAS)
    ocupacao = coletor.ler_csv(coletor.ARQ_OCUPACAO)
    alteracoes = coletor.ler_csv(coletor.ARQ_ALTERACOES)[-MAX_ALTERACOES:]
    barra = coletor.ler_csv(coletor.ARQ_BARRA)

    # Berços exibidos: os configurados + qualquer outro que apareça nos dados
    bercos = [] if coletor.TODOS_BERCOS else list(coletor.BERCOS_ORDEM)
    for m in manobras:
        for b in (m["berco_entrada"], m["berco_saida"]):
            if b and b not in bercos:
                bercos.append(b)

    agora = datetime.now(ZoneInfo("America/Sao_Paulo")).replace(microsecond=0)

    # Maré (extremos da tábua do CHM): só a janela útil ao painel (-100 d, +6 d)
    mare = []
    for arq in sorted(coletor.DIR_DADOS.glob("mare_extremos_*.csv")):
        mare += [[r["data_hora"], float(r["altura_m"]), r["tipo"]] for r in coletor.ler_csv(arq)]
    mare.sort()
    ini_m, fim_m = (agora - timedelta(days=100)).isoformat(), (agora + timedelta(days=6)).isoformat()
    idx = [i for i, r in enumerate(mare) if ini_m <= r[0] <= fim_m]
    mare = mare[max(idx[0] - 1, 0): idx[-1] + 2] if idx else []
    # Tempo e mar (Open-Meteo): últimos 7 dias, uma linha por ponto e coleta
    tempo = []
    arq_t = coletor.DIR_DADOS / "tempo_atual.csv"
    if arq_t.exists():
        corte_t = (agora - timedelta(days=7)).isoformat()
        for r in coletor.ler_csv(arq_t):
            if r["lido_em"] >= corte_t:
                tempo.append([r["lido_em"], r["ponto"]] + [r[c] for c in (
                    "temp_c", "umidade", "vento_kmh", "vento_dir", "rajada_kmh", "pressao_hpa",
                    "chuva_mm", "onda_m", "onda_per_s", "onda_dir", "corrente_kmh", "temp_mar_c")])
    chuva_obs = []
    arq_c = coletor.DIR_DADOS / "chuva_observada.csv"
    if arq_c.exists():
        corte_c = (agora - timedelta(days=7)).isoformat()
        chuva_obs = [[r["lido_em"], r["estacao"], r["hora"], r["m15"], r["h01"]]
                     for r in coletor.ler_csv(arq_c) if r["lido_em"] >= corte_c]
    vento_obs = []
    arq_v = coletor.DIR_DADOS / "vento_observado.csv"
    if arq_v.exists():
        corte_v = (agora - timedelta(days=7)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        vento_obs = [[r["estacao"], r["obs_utc"], r["dir"], r["vento_kt"], r["rajada_kt"]]
                     for r in coletor.ler_csv(arq_v) if r["obs_utc"] >= corte_v]
    prev = []
    arq_p = coletor.DIR_DADOS / "tempo_previsao.csv"
    if arq_p.exists():
        prev = [[r["ponto"], r["hora"]] + [r[c] for c in ("vento_kmh", "rajada_kmh", "chuva_mm", "onda_m", "onda_per_s", "corrente_kmh")]
                for r in coletor.ler_csv(arq_p)]
    # Validação pelo AIS (geofences definidas em data/bercos_geofence.csv)
    ais = ais_validacao.validar(situacao, agora)
    ais_per = ais_validacao.periodos_atuais()
    ais_validacao.gravar(ais, ais_per)
    est, prog = estadia.calcular(ocupacao, manobras, ais_per, coletor.ler_csv(ais_validacao.ARQ_AIS_POS),
                                 coletor.ler_csv(ais_validacao.ARQ_GEOFENCE), agora)
    estadia.gravar(est, prog)
    dados = {
        "gerado_em": agora.isoformat(),
        "inicio_coleta": obs[0]["lido_em"] if obs else "",
        "status_barra": obs[-1]["status_area"] if obs else "",
        "bercos": bercos,
        "situacao": situacao,
        "manobras": manobras,
        "ocupacao": ocupacao,
        "alteracoes": alteracoes,
        "barra": barra,
        "mare": mare,
        "tempo": tempo,
        "chuva_obs": chuva_obs,
        "vento_obs": vento_obs,
        "ais": ais,
        "ais_periodos": ais_per[-300:],
        "previsao": prev,
        "estadias": est,
        "programacao": prog,
    }
    # "<" escapado como \u003c: impede que "</script>" ou "<!--" vindos dos dados quebrem o HTML
    js = json.dumps(dados, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DADOS__*/null", js)
    SAIDA.parent.mkdir(exist_ok=True)
    SAIDA.write_text(html, encoding="utf-8")
    print(f"Painel gerado: {SAIDA.name} ({len(manobras)} manobras)")


if __name__ == "__main__":
    main()
