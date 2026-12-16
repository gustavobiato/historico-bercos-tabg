"""Lê a Tábua de Marés do CHM (PDF) e gera os extremos e a maré horária interpolada.

Uso: python ferramentas/mare_tabua.py TABUA.pdf [ANO]
Saídas (em data/): mare_extremos_<ano>.csv  e  mare_horaria_<ano>.csv
Interpolação: entre dois extremos consecutivos (preamar/baixa-mar) a maré segue
meia-cosseno, h(t) = h1 + (h2-h1)*(1-cos(pi*(t-t1)/(t2-t1)))/2, que é o
comportamento harmônico padrão. Antes do 1º extremo e depois do último (bordas
do ano) usa-se a simetria em torno do extremo; essas horas ficam marcadas.
"""
import csv
import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pdfplumber

TZ = timezone(timedelta(hours=-3))                 # fuso da tábua: UTC-3
PASSO_Y = 42.2                                     # altura de cada dia na tábua
DIR = Path(__file__).resolve().parent.parent / "data"


def extrair(pdf_path: str, ano: int) -> tuple[list[tuple[datetime, float]], list[str]]:
    avisos, eventos = [], []
    with pdfplumber.open(pdf_path) as pdf:
        for p, pag in enumerate(pdf.pages):
            palavras = pag.extract_words()
            xs = sorted({round(w["x0"]) for w in palavras if w["text"] == "HORA"})
            for c, xh in enumerate(xs):
                mes = p * 4 + c // 2 + 1
                # eventos: junta caracteres da coluna por linha (alguns números vêm separados)
                linhas = defaultdict(list)
                for ch in pag.chars:
                    if xh - 3 <= ch["x0"] < xh + 50 and 108 < ch["top"] < 800 and ch["text"].strip():
                        linhas[round(ch["top"], 1)].append(ch)
                evs = []
                for top, chs in sorted(linhas.items()):
                    chs.sort(key=lambda k: k["x0"])
                    hora = "".join(k["text"] for k in chs if k["x0"] < xh + 17)
                    alt = "".join(k["text"] for k in chs if k["x0"] >= xh + 17)
                    if len(hora) == 4 and hora.isdigit() and alt:
                        evs.append((top, hora, float(alt.replace(",", "."))))
                # marcadores de dia ("01", "17"...) – ficam em outra camada de coordenadas
                marc = sorted((w["top"], int(w["text"])) for w in palavras
                              if w["text"].isdigit() and len(w["text"]) == 2
                              and xh - 22 <= w["x0"] < xh - 3 and w["top"] > 10000)
                if not marc:
                    avisos.append(f"p{p+1} col{c+1}: sem marcadores de dia")
                    continue
                for top, hora, alt in evs:
                    k = int((top - 107.7) // PASSO_Y)
                    if k >= len(marc):
                        avisos.append(f"mês {mes}: evento fora dos dias ({hora} {alt})")
                        continue
                    dia = marc[k][1]
                    try:
                        t = datetime(ano, mes, dia, int(hora[:2]), int(hora[2:]), tzinfo=TZ)
                    except ValueError:
                        avisos.append(f"data inválida {ano}-{mes}-{dia} {hora}")
                        continue
                    eventos.append((t, alt))
    eventos.sort()
    return eventos, avisos


def extrair_palavras(pdf_path: str, ano: int) -> tuple[list[tuple[datetime, float]], list[str]]:
    """Layout das tábuas de 2027: cada dia é um número de 2 dígitos + dia da semana, seguidos dos pares HORA ALT(m)
    (altura com vírgula decimal). Algumas linhas vêm com os caracteres soltos, então monta-se tudo a partir dos
    caracteres e a linha do dia é definida pelo marcador de dia (que pode estar ~2 pt abaixo da 1ª linha de eventos)."""
    import re
    from bisect import bisect_right
    avisos, eventos = [], []
    re_alt = re.compile(r"^-?\d,\d\d$")
    with pdfplumber.open(pdf_path) as pdf:
        for p, pag in enumerate(pdf.pages):
            xs = sorted({round(w["x0"]) for w in pag.extract_words() if w["text"] == "HORA"})
            for c, xh in enumerate(xs):
                mes = p * 4 + c // 2 + 1
                chars = [k for k in pag.chars if xh - 20 <= k["x0"] < xh + 46 and 108 < k["top"] < 785 and k["text"] in "0123456789,-"]
                # marcadores de dia: 2 dígitos à esquerda da coluna HORA
                lin_marc = defaultdict(list)
                for k in chars:
                    if k["x0"] < xh - 5 and k["text"].isdigit():
                        lin_marc[round(k["top"] / 2)].append(k)
                marc = sorted((min(k["top"] for k in v), int("".join(x["text"] for x in sorted(v, key=lambda x: x["x0"]))))
                              for v in lin_marc.values() if len(v) == 2)
                if not marc:
                    avisos.append(f"p{p+1} col{c+1}: sem marcadores de dia")
                    continue
                limites = [t - 4 for t, _ in marc]
                # linhas de eventos: agrupa por altura (tolerância 1,2 pt)
                ev_chars = sorted((k for k in chars if k["x0"] >= xh - 5), key=lambda k: k["top"])
                linhas, atual = [], []
                for k in ev_chars:
                    if atual and k["top"] - atual[-1]["top"] > 1.2:
                        linhas.append(atual); atual = []
                    atual.append(k)
                if atual:
                    linhas.append(atual)
                for ln in linhas:
                    ln.sort(key=lambda k: k["x0"])
                    hora = "".join(k["text"] for k in ln if k["x0"] < xh + 17)
                    alt = "".join(k["text"] for k in ln if k["x0"] >= xh + 17)
                    if not (len(hora) == 4 and hora.isdigit() and re_alt.match(alt)):
                        avisos.append(f"mês {mes}: linha ilegível {hora!r} {alt!r}")
                        continue
                    i = bisect_right(limites, ln[0]["top"]) - 1
                    if i < 0:
                        avisos.append(f"mês {mes}: evento antes do 1º dia ({hora})")
                        continue
                    try:
                        eventos.append((datetime(ano, mes, marc[i][1], int(hora[:2]), int(hora[2:]), tzinfo=TZ), float(alt.replace(",", "."))))
                    except ValueError:
                        avisos.append(f"data inválida {ano}-{mes}-{marc[i][1]} {hora}")
    eventos.sort()
    return eventos, avisos


def validar(ev: list[tuple[datetime, float]]) -> list[str]:
    av = []
    for (t1, a1), (t2, a2) in zip(ev, ev[1:]):
        if t2 <= t1:
            av.append(f"ordem/duplicado: {t1} -> {t2}")
        dur = (t2 - t1).total_seconds() / 3600
        if not 0.8 <= dur <= 9.5:
            av.append(f"intervalo suspeito de {dur:.1f} h: {t1:%d/%m %H:%M} -> {t2:%d/%m %H:%M}")
    for i in range(1, len(ev) - 1):
        d1, d2 = ev[i][1] - ev[i - 1][1], ev[i + 1][1] - ev[i][1]
        if d1 * d2 > 0:
            av.append(f"não alterna preamar/baixa-mar em {ev[i][0]:%d/%m %H:%M}")
    return av


def horaria(ev: list[tuple[datetime, float]], ano: int):
    ini = datetime(ano, 1, 1, tzinfo=TZ)
    fim = datetime(ano + 1, 1, 1, tzinfo=TZ)
    out, i, t = [], 0, ini
    while t < fim:
        while i + 1 < len(ev) - 1 and ev[i + 1][0] <= t:
            i += 1
        (t1, h1), (t2, h2) = ev[i], ev[i + 1]
        extrap = ""
        if t < ev[0][0]:                      # antes do 1º extremo: simetria
            (t1, h1), (t2, h2) = ev[0], ev[1]
            tt, extrap = t1 + (t1 - t), "extrapolada"
        elif t > ev[-1][0]:                   # depois do último: simetria
            (t1, h1), (t2, h2) = ev[-1], ev[-2]
            tt, extrap = t1 - (t - t1), "extrapolada"
        else:
            tt = t
        f = (tt - t1) / (t2 - t1)
        h = h1 + (h2 - h1) * (1 - math.cos(math.pi * f)) / 2
        out.append((t, round(h, 2), extrap))
        t += timedelta(hours=1)
    return out


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    estrito = "--estrito" in sys.argv            # sai com erro (sem gravar nada) se houver qualquer aviso ou contagem implausível
    pdf = args[0]
    ano = int(args[1]) if len(args) > 1 else 2026
    ev, avisos = extrair(pdf, ano)
    if not ev or any("sem marcadores de dia" in a for a in avisos):      # layout sem as coordenadas do modelo de 2026
        ev, avisos = extrair_palavras(pdf, ano)
    avisos += validar(ev)
    if estrito:
        # Extremos que não alternam (patamares/duplos picos que a própria tábua publica; 2026 tem 15) são só informativos
        info = [a for a in avisos if a.startswith("não alterna")]
        avisos = [a for a in avisos if not a.startswith("não alterna")]
        if len(info) > 40:
            avisos.append(f"muitos extremos sem alternância: {len(info)}")
        meses = {t.month for t, _ in ev if t.year == ano}
        if len(meses) != 12:
            avisos.append(f"meses encontrados: {sorted(meses)}")
        if not 1350 <= len(ev) <= 1600:
            avisos.append(f"quantidade implausível de extremos: {len(ev)}")
        if ev and not (-0.6 <= min(a for _, a in ev) and max(a for _, a in ev) <= 1.8):
            avisos.append("alturas fora da faixa esperada (-0,6 a 1,8 m)")
        if avisos:
            print("AVISOS (modo estrito, nada foi gravado):")
            for a in avisos[:40]:
                print(" -", a)
            sys.exit(1)
        print(f"Informativo: {len(info)} extremo(s) sem alternância preamar/baixa-mar, como publicados na tábua.")
    DIR.mkdir(exist_ok=True)
    with open(DIR / f"mare_extremos_{ano}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["data_hora", "altura_m", "tipo"])
        for i, (t, a) in enumerate(ev):
            viz = [ev[j][1] for j in (i - 1, i + 1) if 0 <= j < len(ev)]
            w.writerow([t.isoformat(), f"{a:.2f}", "preamar" if all(a > v for v in viz) else "baixa-mar"])
    hor = horaria(ev, ano)
    with open(DIR / f"mare_horaria_{ano}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["data_hora", "altura_m", "obs"])
        for t, h, x in hor:
            w.writerow([t.isoformat(), f"{h:.2f}", x])
    print(f"{len(ev)} extremos, {len(hor)} horas.")
    print("AVISOS:", len(avisos))
    for a in avisos[:40]:
        print(" -", a)


if __name__ == "__main__":
    main()
