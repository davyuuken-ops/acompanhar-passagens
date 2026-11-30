# Acompanhar passagens

Painel web para acompanhar passagens São Paulo–Japão, com histórico e execução pelo **GitHub Actions**. A aplicação não depende do computador pessoal nem de uma conversa do ChatGPT.

## Como funciona

1. O workflow `.github/workflows/monitor.yml` roda diariamente às **09h17 de Brasília** (12h17 UTC), em alterações relevantes e por execução manual na aba Actions. O GitHub pode atrasar agendamentos.
2. O runner verifica as janelas de venda, consulta a fonte configurada quando houver datas pesquisáveis e registra o resultado.
3. O histórico fica em `data/history.sqlite3`; `data/state.json` alimenta o painel web. Cada execução persiste os arquivos no próprio repositório.
4. O frontend em `web/` mostra o estado real, histórico, filtros e progresso. Publicação no GitHub Pages só ocorre com a variável `PAGES_ENABLED=true` e o Pages configurado.

## Regras da viagem

- 2 adultos, econômica, GRU/CGH/VCP para HND/NRT/KIX.
- Ida em 22/11/2027; alternativas somente 23 ou 24/11/2027, nunca antes.
- Retorno decolando do Japão 22 dias após a ida: 14, 15 ou 16/12/2027. Essa convenção é configurável e não representa 22 dias completos no Japão.
- Meta ida e volta: R$ 7.200 por pessoa / R$ 14.400 para o casal, em BRL com taxas.
- Excluir Estados Unidos em todos os trechos, incluindo a volta.
- Queda relevante: 10% entre ofertas equivalentes (datas, horários, itinerário, classe, passageiros, bagagem e condições).
- Setembro/outubro são apenas comparação exploratória; sem alertas de compra para datas anteriores a 22/11.

## Estado e limitações

Em 30/11/2026 as voltas estão a 379–381 dias, fora das janelas publicadas das companhias avaliadas. Não há oferta real completa registrada. Datas fora da janela não significam inexistência de voos.

| Fonte | Janela | Abertura estimada para retorno em 14/12/2027 |
| --- | --- | --- |
| Qatar | 360 dias, varia por sistema | aproximadamente 19/12/2026 |
| British Airways | 355 dias | 24/12/2026 |
| Emirates | 328 dias | 20/01/2027 |

As aberturas são cálculos, não garantias. Fontes: [Qatar](https://www.qatarairways.com/tradeportal/en/bookingnticketing/Penalties-and-Charges.html), [BA](https://www.britishairways.com/content/en/ca/information/help/faq/booking/how-early-can-book-flights-and-holidays), [Emirates](https://www.emirates.com/us/english/help/faq-topics/booking-with-emirates/).

Quando as datas abrirem, a coleta requer fonte configurada. Sem fonte ou diante de erro, o workflow registra o bloqueio e falha de forma visível, preservando o painel. Nenhum preço é gerado por estimativa.

O adaptador opcional SerpApi usa `SERPAPI_API_KEY` nos Secrets do repositório e `SERPAPI_PRICE_BASIS` nas Variables (`per_person` ou `total`, após confirmar a semântica na consulta real). É um serviço terceiro e exige conta; não foi criada conta nem contratada API. Dados incompletos aparecem como candidatos pendentes, nunca como ofertas verificadas. Orçamento padrão: até 8 requisições/dia, com rotação de buscas e controle em `data/provider-state.json`; isso não garante gratuidade do serviço.

## Publicar o painel

Nesta conta, o GitHub informou que Pages exige repositório público ou upgrade. **Não tornar público sem decisão do proprietário:** código, configuração e histórico incluem datas e critérios da viagem.

Depois da decisão de visibilidade:

1. Em Settings → Pages, selecionar GitHub Actions como fonte.
2. Em Settings → Secrets and variables → Actions → Variables, definir `PAGES_ENABLED=true`.
3. Em Actions, executar `Monitor e painel de passagens`.

O URL aparece no job de deploy após publicação bem-sucedida. O painel relê os dados a cada 60 segundos enquanto aberto; novos preços dependem de uma nova coleta pelo workflow.

## Desenvolver e verificar

Python 3.10+ e Node para conferir sintaxe JS; nenhuma dependência Python externa.

```powershell
python -m unittest discover -s tests -v
python -m monitor.github_run
python scripts/build_web.py
node --check web/app.js
python -m http.server 8765 --directory output
```

Abrir http://localhost:8765 para prévia local. `python -m monitor.app ingest ofertas-verificadas.json` aceita ofertas completas segundo o contrato em `monitor/core.py`; a importação registra alertas no painel, sem enviar mensagens externas.

## Estrutura

- `monitor/core.py`: regras e decisões de alerta.
- `monitor/storage.py`: histórico SQLite e deduplicação.
- `monitor/github_run.py`: execução no GitHub e estado de falhas.
- `monitor/serpapi_provider.py`: fonte opcional de candidatos, sem credenciais no código.
- `web/`: aplicação web consumindo `data/state.json`.
- `scripts/build_web.py`: pacote estático sem configurações da conversa.
- `.github/workflows/monitor.yml`: testes, execução, persistência e publicação.

[Repositório](https://github.com/davyuuken-ops/acompanhar-passagens) · [Execuções](https://github.com/davyuuken-ops/acompanhar-passagens/actions) · [Quadro](https://github.com/users/davyuuken-ops/projects/1/views/1)

