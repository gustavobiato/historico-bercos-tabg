# Histórico de manobras – berços do TABG (Praticagem RJ)

Coleta automática, a cada 15 minutos via GitHub Actions, das manobras publicadas em
<https://praticagem-rj.com.br/> com origem ou destino nos berços **PS-1, PS-2, PP-1 e PP-2** (Ilha d'Água) **PG-1 e PG-2** (Píer de GNL), **I REDONDA** (berço da Ilha Redonda, sem número) e **I COMPRIDA** (berço da Ilha Comprida, sem número)
(Baía de Guanabara). Os dados ficam em CSV dentro do próprio repositório.

## Arquivos gerados

| Arquivo | Conteúdo |
|---|---|
| `data/observacoes.csv` | Log bruto: cada leitura de cada manobra ligada a um berço monitorado. |
| `data/manobras.csv` | Uma linha por manobra, com a situação final, o motivo e o horário mais recente publicado. |
| `data/alteracoes.csv` | Trilha de auditoria: reprogramações, trocas de berço, saída e retorno à lista, mudanças de dados. |
| `data/ocupacao_bercos.csv` | Períodos de atracação por berço: navio, entrada, saída e horas atracado. |
| `data/restricoes_barra.csv` | Linha do tempo da barra (Baía de Guanabara): aberta, restrita ou fechada, com início, fim e detalhes publicados. |
| `data/situacao_bercos.csv` | Foto atual de cada berço: livre/ocupado, navio, saída prevista, próxima entrada. |

## Rebocadores

Para cada manobra, o coletor lê a tabela de rebocadores designados e guarda:
- `rebocadores`: nomes na ordem do site (ex.: `SAAM PATAXÓ, SAAM PARECI, ARTHUR`);
- `rebocadores_detalhe`: JSON com nome, valor entre colchetes (bollard pull, em toneladas), tipo (AZ) e o status das 4 fainas
  (ATR, DES, PON, NAV) como `verde` ou `vermelho`, a cor que o site usa. Linhas marcadas em destaque
  pelo site vêm com `destaque: true`.

A troca de rebocador gera uma alteração (`rebocadores designados`). Já a mudança de cor de uma faina
só atualiza o detalhe, para não encher a lista de alterações; o histórico fica em `observacoes.csv`.
O painel mostra os rebocadores em uma lista recolhível por manobra. O arquivo
`tests/fixtures/celula_rb_real.html` é uma amostra do HTML real do site, usada nos testes.

## Regras aplicadas (valem para qualquer berço monitorado)

**Manobras**
- A mesma manobra é reconhecida por **navio (IMO) + movimento (M) + berço**.
- Se o horário muda, **vale sempre a publicação mais recente**, tenha atrasado ou antecipado.
  `pob_inicial` guarda o primeiro horário publicado e `n_reprogramacoes` conta as mudanças.
- Se o mesmo navio e movimento aparecem com outro berço e a publicação anterior sumiu,
  é **troca de berço** da mesma manobra.
- Um navio só sai da lista após 2 leituras seguidas sem aparecer (`LEITURAS_AUSENTE`).
  Isso evita falsos encerramentos por falha momentânea do site.

**Berços: um navio por vez**
- Manobra com **Para = berço** (E, ou M vindo de outro berço) **ocupa** o berço.
  Manobra com **De = berço** (S, ou M para outro berço) **libera** o berço.
- Os eventos de cada berço são ordenados pelo POB e percorridos em sequência:
  - entrada → saída do mesmo navio: `realizada (confirmada pela saída)`;
  - **nova entrada de outro navio sem a saída do anterior**: o anterior fica
    `não realizada – troca de navio`, com `substituida_por` e `substitui` preenchidos;
  - saída sem entrada registrada antes: o navio já estava atracado quando a coleta começou.
- Uma manobra que sai da lista **antes** do POB fica `cancelada (provável)` e não ocupa o berço.
  Se voltar à lista em até 48 h, é reaberta.
- A linha do tempo é **recalculada do zero a cada execução**. Uma informação que chega
  depois (ex.: a saída do navio anterior publicada mais tarde) corrige as conclusões anteriores.

## Painel

`docs/index.html` é regenerado a cada coleta por `gerar_painel.py`, a partir de
`painel/template.html`. É um arquivo único, com os dados embutidos, e abre em qualquer
navegador, inclusive offline. Mostra:
- a situação atual de cada berço;
- a linha do tempo de ocupação (7, 30 ou 90 dias);
- indicadores do período;
- a tabela de manobras com filtros;
- as últimas alterações.

Para ter um link fixo, use GitHub Pages (Settings → Pages → Branch `main`, pasta `/docs`).
Em repositório privado, o Pages exige plano pago (Pro).

## Como colocar no ar (≈10 min)

1. Crie um repositório no GitHub (ex.: `historico-bercos-tabg`).
   - **Público** (configuração atual): minutos de Actions ilimitados e painel no GitHub Pages.
   - **Privado:** 2.000 min/mês grátis. A coleta a cada 15 min (~2.900 min/mês) não cabe; use 30 min.
2. Envie estes arquivos (pelo site: *Add file → Upload files*, arrastando a pasta inteira,
   incluindo `.github/`), ou pelo terminal:
   ```bash
   git init && git add . && git commit -m "Coletor inicial"
   git branch -M main
   git remote add origin https://github.com/SEU_USUARIO/historico-bercos-tabg.git
   git push -u origin main
   ```
3. No repositório: **Settings → Actions → General → Workflow permissions →
   "Read and write permissions"** → Save.
4. Aba **Actions → Coleta Praticagem RJ → Run workflow** para testar na hora.
   Depois disso, roda sozinho a cada 15 min.

## Ajustes

- **Berços/área:** variáveis `BERCOS` e `AREAS` em `.github/workflows/coleta.yml`.
  - `BERCOS: "*"` monitora todos os berços da área. Nesse caso, ajuste `NAO_BERCOS`
    com os códigos de locais que não são berço (fundeio, barra etc.).
  - `AREAS: ""` aceita qualquer área.
- **Frequência:** linha `cron`. O GitHub atrasa ou pula execuções em horários de pico,
  então espere intervalos irregulares. A cada 15 min (`7,22,37,52 * * * *`) só cabe
  nos minutos grátis em repositório público.

## Quando algo der errado

- Se o site mudar de layout ou bloquear o acesso, a execução fica **vermelha** e o GitHub
  manda e-mail. O HTML recebido fica no artefato `debug-pagina` da execução
  (Actions → execução → Artifacts), útil para ajustar o parser.
- Em repositórios **públicos**, o GitHub desativa agendamentos após 60 dias sem atividade
  no repositório. Se isso acontecer, reative em Actions.

## Rodar localmente

```bash
pip install -r requirements.txt pytest
python -m pytest -q      # testes com HTML de exemplo
python coletor.py        # coleta real
```

## Uso responsável

São dados públicos, lidos uma vez a cada 15 min com um User-Agent identificado. Antes de
usar o histórico em fins oficiais da Transpetro, vale confirmar com a Praticagem
(atalaiario@praticagem-rj.org.br) e com TI/Segurança.

## Navios já atracados no início da coleta

`data/ocupacoes_iniciais.csv` (`berco,navio,imo,desde`) registra, manualmente, navios que já estavam atracados quando a coleta começou (ex.: EXPERIENCE, IMO 9638525, no PG-2). O berço fica ocupado desde essa data até a saída (S) do mesmo navio ou a entrada de outro. O IMO também aparece nos cartões, no balão da linha do tempo e na tabela.

## Abas do painel

- **Painel**: situação atual, linha do tempo, manobras e alterações recentes.
- **Histórico por berço** (`#historico` na URL): todas as ocupações de cada berço desde o início da coleta, da mais recente para a mais antiga, com IMO, entrada, saída, permanência, calado, agência e situação. Filtro por berço e busca por navio/IMO.

## Piloto AIS (opcional)

`ais_coletor.py` escuta o AISStream.io por ~420 s (7 min) a cada coleta (variável `AIS_DURACAO_S`; janela maior pega mais navios, que transmitem em intervalos irregulares) e grava `data/ais_posicoes.csv` (última posição de cada navio na parte interna da Baía de Guanabara) e `data/ais_navios.csv` (MMSI → IMO, nome, calado). Só roda se existir o segredo `AISSTREAM_API_KEY` (Settings → Secrets and variables → Actions); sem ele é ignorado. Uso pessoal; a chave nunca vai no código.
- **Restrições da barra** (`#barra` na URL): todos os períodos de barra aberta/restrita/fechada, com faixa de linha do tempo, horas em cada situação (7 d, 30 d ou tudo), filtro por situação e os detalhes publicados em cada período.

## Maré (Ilha Fiscal, CHM)

`ferramentas/mare_tabua.py TABUA.pdf 2026` (use `--estrito` para só gravar se a leitura passar nas validações; o layout das tábuas de 2027, com vírgula decimal, também é reconhecido) lê a Tábua de Marés do CHM (Porto do Rio de Janeiro – Ilha Fiscal, fuso UTC−3) e gera `data/mare_extremos_2026.csv` (preamares e baixa-mares) e `data/mare_horaria_2026.csv` (altura hora a hora, em metros, referida ao nível de redução da tábua). A interpolação entre extremos consecutivos usa meia-cosseno (comportamento harmônico). As 5 horas das bordas do ano (antes do 1º e depois do último extremo) são extrapoladas por simetria e marcadas `extrapolada`. Previsão astronômica: vento e pressão podem alterar a maré real. Anos disponíveis: 2026 e 2027 (tábua do CHM com data de 20/10/2026).

No painel, a maré aparece como curva na linha do tempo (linha MARÉ; passe o mouse ou toque para ver a altura e se está enchendo ou vazando) e como resumo no topo (altura agora, tendência e próximo extremo). O `gerar_painel.py` embute só os extremos de ~100 dias atrás a 6 dias à frente; a curva é recalculada no navegador por meia-cosseno.

- **Zoom** na linha do tempo e no gráfico de maré: botões ◀ − + ▶ Restaurar, arrasto horizontal para mover e Ctrl/⌘ + roda do mouse para ampliar. A grade passa de dias para horas conforme o zoom.
- **Leitura nos gráficos**: uma barra vertical segue o mouse e mostra o horário; clique ou toque a fixa (X, Esc ou clique fora a remove). Na aba Forecast ela é sincronizada entre maré, vento e onda; na faixa da barra, mostra a situação no horário.
- **Forecast** (`#mare` na URL; antes "Maré"): curva prevista com extremos rotulados, altura hora a hora de qualquer dia e tabela de preamares/baixa-mares dos próximos 7 dias.

## Tempo e mar

A aba **Forecast** mostra vento, rajada, chuva, onda, corrente e temperatura (modelo Open-Meteo.com, CC BY 4.0) para Ilha Fiscal e Ilha d'Água, lidos a cada coleta em `data/tempo_atual.csv`, com previsão de 7 dias e as 72 h anteriores modeladas em `data/tempo_previsao.csv` (sobrescrita a cada coleta). São valores de modelo, não de sensor local. Um único filtro **Janela de exibição** no topo da aba controla maré, vento, onda e chuva: *Passado 72 h*, *Agora +24 h*, *+48 h* (padrão), *+72 h* e *Máx.* (72 h passadas + 7 dias à frente). O passado só existe a partir do que foi guardado (72 h do modelo e as leituras coletadas desde o início da coleta).

## Validação pelo AIS

`ais_validacao.py` cruza a situação dos berços com as posições AIS (`data/ais_posicoes.csv`) usando as geofences de `data/bercos_geofence.csv`. Navio parado (sog < 0,5 nó) dentro do raio conta como atracado no berço mais próximo. Cada cartão do painel mostra **AIS confirma**, **AIS diverge** (outro navio, ou berço livre com navio parado), **AIS sem sinal** (sem leitura nas últimas 6 h; a cobertura AIS é limitada) ou **AIS: livre**. O resultado fica em `data/ais_validacao.csv`. Berços sem geofence não são validados.

### Eventos e calado pelo AIS

`data/ais_periodos.csv` guarda, por berço, a primeira e a última leitura do navio parado, a última leitura fora do berço antes de parar e a primeira leitura depois que saiu (limites do que o AIS enxergou, não a hora exata). Se o AIS viu o navio sair mas a praticagem ainda o mantém no berço, o cartão mostra **AIS: saída detectada**. O cartão também mostra o **calado declarado no AIS** ao lado do calado da praticagem e destaca diferenças de 0,5 m ou mais. A aba Histórico traz a tabela "Eventos observados pelo AIS".

### Filtro por datas e exportação

Nas abas **Histórico** e **Restrições da barra**, os campos **De / Até** (ou os atalhos 7 d, 30 d, 90 d, 1 ano, Tudo) limitam as ocupações e os eventos AIS ao período: entra tudo que tocou o intervalo. Combina com o filtro de berço e a busca por navio/IMO. **Baixar CSV** exporta os registros exibidos (ocupações ou restrições da barra) (separador `;`, UTF-8 com BOM, pronto para o Excel).

## Estadia e programação

A aba **Estadia** (`#estadia` na URL) usa só dados já coletados (`estadia.py`, saídas em `data/estadias.csv` e `data/programacao.csv`) e respeita o mesmo filtro de berço e de datas, com CSV de cada tabela.

- **Estadia por navio:** permanência (POB de entrada → POB de saída); minutos entre o POB de entrada e a 1ª leitura AIS do navio parado no berço, com a faixa em que a atracação ocorreu; minutos entre o POB de saída e a 1ª leitura AIS fora do berço; e a coerência entre Praticagem e AIS.
- **Programação × realizado:** POB inicial, POB final, deslocamento (positivo = atrasou na programação), nº de reprogramações, hora em que a manobra saiu da lista da Praticagem e hora da confirmação pelo AIS.

- **Rebocadores:** os rebocadores citados nas manobras (a Praticagem os lista) ficam fora da validação de "navio no berço" (eles ficam parados perto dos píeres e seriam lidos como ocupantes) e passam a servir de evidência da manobra: conta o rebocador designado visto em movimento (≥ 2 nós) a até 3 km do berço entre 2 h antes e 2 h depois do POB. Dois rebocadores distintos (ou todos, se houver menos de dois) = *corroborada*; sem leitura AIS deles = *sem leitura* (cobertura, não evidência contra). Manobras futuras e berços sem geofence não são avaliados. O AIS não informa o tipo de embarcação nesta coleta, então um rebocador que nunca foi designado numa manobra ainda não é excluído.

Limites: a fonte não traz a hora real de início da manobra nem de atracação. Por isso não há "atraso da manobra"; os tempos AIS são **limites superiores** (a leitura é irregular) e navios já atracados antes da coleta aparecem como permanência mínima (≥). O AIS só é ligado ao evento quando é do mesmo berço e navio (IMO, ou nome na falta dele) e cai entre 6 h antes e 24 h depois do POB; "AIS incoerente" só sinaliza parado/saindo mais de 60 min antes do POB. Essas janelas são parâmetros de leitura de dados (constantes em `estadia.py`), não critérios de norma.

## Segurança

- Nenhum segredo fica no repositório: a chave do AISStream vive só no *secret* `AISSTREAM_API_KEY` e é lida por variável de ambiente.
- O painel é um HTML estático sem recursos externos, com Content-Security-Policy restritiva (sem rede, sem imagens externas), `noindex` e `no-referrer`. Todo texto vindo do site da Praticagem é escapado antes de entrar no HTML, e o JSON embutido escapa `<`.
- CSVs exportados neutralizam fórmulas (células iniciadas por `=`, `+`, `-`, `@`).
- Recomendações de configuração no GitHub: ativar *secret scanning* com *push protection* e alertas do Dependabot; proteger `main` contra *force-push* e exclusão (sem exigir PR, para o bot poder gravar); exigir aprovação para workflows de forks; manter o token do cron-job.org só com permissão *Actions: Read and write* neste repositório e com data de expiração.
