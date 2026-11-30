/* Standalone, read-only dashboard. The scheduled collector publishes data/state.json. */
'use strict';

(() => {
  const BOARD_URL = 'https://github.com/users/davyuuken-ops/projects/1/views/1';
  const ACTIONS_URL = 'https://github.com/davyuuken-ops/acompanhar-passagens/actions';
  const TIMEZONE = 'America/Sao_Paulo';
  const POLL_MS = 60_000;
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => Array.from(document.querySelectorAll(selector));
  const asObject = (value) => value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  const asArray = (value) => Array.isArray(value) ? value : [];
  const number = (value) => value !== null && value !== '' && typeof value !== 'boolean' && Number.isFinite(Number(value)) ? Number(value) : null;
  const plain = (value, fallback = '—') => value === null || value === undefined || value === '' ? fallback : String(value);
  const money = (value) => number(value) === null ? '—' : new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Number(value));
  const put = (selector, text) => { const element = $(selector); if (element) element.textContent = plain(text); };
  let currentState = null;
  let selectedDestination = 'all';
  let isLoading = false;
  let filterInitialized = false;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = plain(text, '');
    return node;
  }

  function safeURL(value) {
    try {
      const url = new URL(String(value));
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return null;
      return url.href;
    } catch (_) { return null; }
  }

  function link(value, text, className) {
    const url = safeURL(value);
    if (!url) return element('span', className, text);
    const anchor = element('a', className, text);
    anchor.href = url;
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    return anchor;
  }

  function dateValue(value) {
    if (!value) return null;
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? null : parsed;
  }

  function formatDate(value, options = {}) {
    const parsed = dateValue(value);
    if (!parsed) return plain(value);
    const isDateOnly = /^\d{4}-\d{2}-\d{2}$/.test(String(value));
    return new Intl.DateTimeFormat('pt-BR', { timeZone: isDateOnly ? 'UTC' : TIMEZONE, day: '2-digit', month: '2-digit', ...(options.year ? {year: 'numeric'} : {}), ...(options.time && !isDateOnly ? {hour: '2-digit', minute: '2-digit'} : {}) }).format(parsed);
  }

  function timeSort(a, b) { return (dateValue(b.started_at)?.getTime() || 0) - (dateValue(a.started_at)?.getTime() || 0); }
  function offerParts(offer) {
    const record = asObject(offer);
    const raw = asObject(record.raw && typeof record.raw === 'object' ? record.raw : record);
    const assessment = asObject(record.assessment);
    const outbound = asArray(raw.outbound).map(asObject);
    const inbound = asArray(raw.return).map(asObject);
    return {raw, assessment, destination: assessment.destination || outbound.at(-1)?.destination || raw.destination, departure: assessment.departure_date || raw.departure_date || outbound[0]?.departure, returnDate: assessment.return_date || raw.return_date || inbound[0]?.departure, price: number(assessment.price_per_person ?? raw.price_per_person), total: number(assessment.total_price ?? raw.total_price), outbound, inbound};
  }

  function cityName(destination) {
    if (['HND', 'NRT'].includes(destination)) return 'Tóquio';
    if (['KIX', 'ITM', 'UKB'].includes(destination)) return 'Osaka';
    return plain(destination, 'Destino não informado');
  }

  function routeLabel(segments) { return segments.length ? [segments[0].origin, ...segments.map(segment => segment.destination)].filter(Boolean).join(' → ') : 'Trechos não informados'; }

  function emptyState(icon, title, message) {
    const empty = element('div', 'empty-state');
    const graphic = element('div', 'empty-icon', icon);
    graphic.setAttribute('aria-hidden', 'true');
    empty.append(graphic, element('h3', '', title), element('p', '', message));
    return empty;
  }

  function badge(text, style = '') { return element('span', 'pill ' + style, text); }

  function statusLabel(value) {
    return ({outside_window: 'Datas ainda não abertas', success: 'Consulta concluída', completed: 'Concluída', no_offers: 'Sem ofertas elegíveis', error: 'Falha na consulta', failed: 'Falha na consulta', blocked: 'Acesso à fonte bloqueado', pending: 'Pendente', no_verified_offers: 'Sem cotações verificadas'})[value] || plain(value, 'Não informado');
  }

  function setSync(kind, message) {
    const target = $('#sync-status');
    const dot = element('span', 'sync-dot ' + (kind || ''));
    dot.setAttribute('aria-hidden', 'true');
    target.replaceChildren(dot, document.createTextNode(message));
  }

  function renderHeader(state) {
    const config = asObject(state.config);
    const runs = asArray(state.runs).map(asObject).sort(timeSort);
    const latest = runs[0] || {};
    const tasks = asArray(state.tasks).map(asObject).filter(task => !String(task.code || '').includes('EPIC'));
    const done = tasks.filter(task => String(task.status).toLowerCase() === 'done').length;
    const departures = asArray(config.departure_dates);
    put('#departure-label', departures.length ? departures.map(date => formatDate(date)).join(' · ') : 'Datas não informadas');
    put('#duration-label', config.trip_days ? `${config.trip_days} dias` : 'Não informada');
    put('#travelers-label', config.adults ? `${config.adults} adultos · econômica` : 'Não informado');
    put('#target-value', money(config.target_per_person));
    put('#last-run', latest.started_at ? formatDate(latest.started_at, {time: true}) : 'Ainda não executou');
    put('#last-run-note', latest.started_at ? 'Horário de Brasília · ' + statusLabel(latest.status) : 'Aguardando a primeira execução');
    put('#progress-value', `${done} de ${tasks.length}`);
    put('#progress-note', `${tasks.length ? Math.round(done / tasks.length * 100) : 0}% das tarefas concluídas`);
    const verified = asArray(state.offers).map(offerParts).filter(offer => offer.assessment.eligible === true && offer.raw.currency === 'BRL' && offer.price !== null);
    const best = verified.length ? Math.min(...verified.map(offer => offer.price)) : null;
    put('#best-price', best === null ? 'Ainda sem cotação' : money(best));
    $('#best-price').classList.toggle('date-value', best === null);
    put('#best-price-note', best === null ? 'Nenhuma oferta completa verificada' : 'Menor registro elegível · por pessoa');
    const outside = latest.status === 'outside_window' || state.monitor_status === 'outside_window';
    const title = outside ? 'As datas da volta ainda estão fora da janela de venda' : (state.monitor_status || 'Acompanhamento em preparação');
    put('#window-title', title);
    put('#window-message', outside ? 'A viagem precisa de ida e volta disponíveis. A abertura depende de cada companhia; isso não significa que os voos não existam.' : (state.message || latest.summary || 'Ainda não há uma execução registrada neste painel.'));
    put('#window-badge', outside ? 'AGUARDANDO ABERTURA' : latest.status === 'error' ? 'ATENÇÃO' : 'ACOMPANHANDO');
    const automation = asObject(state.automation);
    const github = asObject(state.github);
    const schedule = state.schedule_description || automation.display_schedule || state.collection_schedule;
    const provider = asObject(state.provider);
    const providerSummary = provider.summary ? `Fonte: ${provider.summary}` : '';
    const scheduleSummary = schedule ? `Rotina: ${plain(schedule)}. Os dados são publicados após a execução.` : 'Atualizar recarrega os dados publicados; não inicia uma consulta de preços.';
    put('#schedule-note', [providerSummary,scheduleSummary].filter(Boolean).join(' '));
    const unavailable = ['not_configured','missing_key','missing_api_key','disabled','unavailable','blocked','error'].includes(provider.status);
    if (unavailable) {
      put('#window-badge', 'FONTE INDISPONÍVEL');
      if (!outside) { put('#window-title','A coleta de preços precisa de configuração'); put('#window-message',provider.summary || 'A fonte de preços ainda não está configurada. As execuções registram esse estado, sem produzir cotações.'); }
    }
    put('#generated-at', state.generated_at ? `Estado publicado em ${formatDate(state.generated_at, {time:true,year:true})} · Brasília` : 'Horário de publicação não informado');
    const board = safeURL(github.project_url || state.board_url || BOARD_URL);
    if (board) $('#board-link').href = board;
    const actions = safeURL(github.actions_url || state.actions_url || (github.repository_url ? github.repository_url.replace(/\/$/, '') + '/actions' : ACTIONS_URL));
    $('#actions-link').hidden = !actions;
    if (actions) $('#actions-link').href = actions;
    if (!filterInitialized) { $('#price-ceiling').value = ''; filterInitialized = true; }
    renderProject(state, tasks, done);
  }

  function renderOffers(state) {
    const config = asObject(state.config);
    const ceiling = number($('#price-ceiling').value);
    const targetOnly = $('#target-only').checked;
    const allVerified = asArray(state.offers).map(offerParts).filter(offer => offer.assessment.eligible === true && offer.raw.currency === 'BRL' && offer.price !== null);
    let offers = allVerified.filter(offer => {
      const cityMatches = selectedDestination === 'all' || cityName(offer.destination) === (selectedDestination === 'tokyo' ? 'Tóquio' : 'Osaka');
      return cityMatches && (ceiling === null || offer.price <= ceiling) && (!targetOnly || offer.assessment.target_met === true);
    }).sort((a,b) => a.price - b.price);
    const seen = new Set();
    offers = offers.filter(offer => { const key = `${offer.assessment.comparison_key || offer.raw.url}|${offer.price}`; if (seen.has(key)) return false; seen.add(key); return true; });
    put('#offer-count', `${offers.length} ${offers.length === 1 ? 'oferta' : 'ofertas'}`);
    const container = $('#offers-container');
    if (!offers.length) {
      const hasFilters = selectedDestination !== 'all' || ceiling !== null || targetOnly;
      const empty = emptyState('✈', allVerified.length && hasFilters ? 'Nenhuma oferta com esses filtros' : 'A melhor oportunidade ainda está por vir.', allVerified.length && hasFilters ? 'Experimente outro destino ou aumente o preço máximo para ver as ofertas registradas.' : 'Assim que houver uma cotação completa e elegível, ela aparece aqui. Nada de preços estimados ou ofertas fora das regras.');
      if (hasFilters) { const clear = element('button', 'button', 'Limpar filtros'); clear.type = 'button'; clear.addEventListener('click', clearFilters); empty.append(clear); }
      container.replaceChildren(empty);
      return;
    }
    const list = element('ul', 'offer-list');
    offers.slice(0, 50).forEach(offer => {
      const row = element('li', 'offer-row');
      const destination = element('div', 'offer-destination', cityName(offer.destination));
      destination.append(element('small', '', `${formatDate(offer.departure)} → ${formatDate(offer.returnDate)} · ${config.trip_days || '—'} dias`));
      const detail = element('div', 'offer-detail');
      detail.append(element('strong', '', routeLabel(offer.outbound)), element('span', '', `Volta: ${routeLabel(offer.inbound)}`), element('small', '', plain(offer.raw.baggage_summary, 'Bagagem não informada')));
      const price = element('div', 'offer-price');
      price.append(element('strong', '', money(offer.price)), element('small', '', `por pessoa · total ${money(offer.total)}`));
      if (offer.assessment.target_met === true) price.append(badge('DENTRO DA META', 'success'));
      price.append(link(offer.raw.url, 'Conferir oferta ↗'));
      row.append(destination, detail, price);
      list.append(row);
    });
    container.replaceChildren(list);
  }

  function clearFilters() {
    selectedDestination = 'all'; $('#price-ceiling').value = ''; $('#target-only').checked = false;
    $$('[data-destination]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.destination === 'all')));
    if (currentState) renderOffers(currentState);
  }

  function renderCandidates(state) {
    const candidates = asArray(state.candidates).map(asObject);
    $('#candidates-section').hidden = !candidates.length;
    put('#candidate-count',`${candidates.length} ${candidates.length===1?'candidato':'candidatos'}`);
    if (!candidates.length) { $('#candidates-container').replaceChildren(); return; }
    const rows = candidates.map(candidate => {
      const search = asObject(candidate.search);
      const price = element('div');
      const currency = candidate.currency || search.currency;
      price.append(element('strong','price',currency==='BRL'?money(candidate.quoted_price):`${plain(candidate.currency)} ${plain(candidate.quoted_price)}`));
      price.append(element('small','',`Base informada: ${plain(candidate.price_basis,'não informada')}`));
      if (number(candidate.candidate_total_price)!==null) price.append(element('small','',`Total candidato: ${currency==='BRL'?money(candidate.candidate_total_price):plain(candidate.candidate_total_price)+' '+plain(currency)}`));
      const review = element('div'); review.append(badge('PRECISA DE VERIFICAÇÃO'));
      const reasons = asArray(candidate.review_required);
      review.append(element('small','',reasons.length?reasons.join('; '):'Conferir todos os trechos, taxas, passageiros e condições.'));
      return [`${cityName(search.destination)} · ${formatDate(search.departure_date)} → ${formatDate(search.return_date)}`,price,review,link(candidate.url,plain(candidate.source,'Abrir fonte')+' ↗')];
    });
    $('#candidates-container').replaceChildren(table(['Viagem pesquisada','Preço informado pela fonte','Revisão pendente','Fonte'],rows));
  }

  function renderChart(state) {
    const byDay = new Map();
    asArray(state.offers).map(offerParts).forEach(offer => {
      if (offer.assessment.eligible !== true || offer.raw.currency !== 'BRL' || offer.price === null) return;
      const observed = dateValue(offer.raw.observed_at);
      if (!observed) return;
      const key = new Intl.DateTimeFormat('sv-SE', {timeZone:TIMEZONE}).format(observed);
      byDay.set(key, Math.min(byDay.get(key) ?? Infinity, offer.price));
    });
    const points = Array.from(byDay.entries()).sort(([a],[b]) => a.localeCompare(b));
    const target = $('#price-chart');
    if (points.length < 2) { target.replaceChildren(emptyState('⌁', 'O histórico começa com a primeira cotação.', 'O gráfico aparece com preços verificados em pelo menos dois dias de coleta.')); return; }
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg'); svg.setAttribute('viewBox', '0 0 600 210'); svg.setAttribute('role', 'img');
    const title = document.createElementNS(ns, 'title'); title.textContent = 'Menores preços registrados por dia: ' + points.map(([day,price]) => `${formatDate(day)}: ${money(price)}`).join('; '); svg.append(title);
    const prices = points.map(([,price]) => price); const min = Math.max(0, Math.min(...prices) * .9); const max = Math.max(...prices) * 1.1 || 1;
    const coords = points.map(([,price], index) => [55 + index / (points.length - 1) * 520, 165 - (price - min) / (max - min) * 140]);
    [0,.5,1].forEach(fraction => { const line = document.createElementNS(ns, 'line'); const y = 165-fraction*140; Object.entries({x1:55,y1:y,x2:575,y2:y,stroke:'#e8ede2','stroke-dasharray':'4 5'}).forEach(([key,value]) => line.setAttribute(key,String(value))); svg.append(line); const label=document.createElementNS(ns,'text'); label.textContent=new Intl.NumberFormat('pt-BR',{notation:'compact'}).format(min+fraction*(max-min)); Object.entries({x:42,y:y+4,'text-anchor':'end',fill:'#8c987e','font-size':11}).forEach(([key,value])=>label.setAttribute(key,String(value))); svg.append(label); });
    const path=document.createElementNS(ns,'polyline'); Object.entries({points:coords.map(point=>point.join(',')).join(' '),fill:'none',stroke:'#287955','stroke-width':2.5,'stroke-linejoin':'round'}).forEach(([key,value])=>path.setAttribute(key,String(value))); svg.append(path);
    [0,points.length-1].forEach(index=>{const text=document.createElementNS(ns,'text');text.textContent=formatDate(points[index][0]);Object.entries({x:coords[index][0],y:195,'text-anchor':index===0?'start':'end',fill:'#8c987e','font-size':11}).forEach(([key,value])=>text.setAttribute(key,String(value)));svg.append(text);});
    const wrapper=element('div','chart-container');wrapper.append(svg,element('p','chart-note','Menor oferta elegível por dia, considerando todos os destinos. Isso não representa queda de um mesmo itinerário.'));target.replaceChildren(wrapper);
  }

  function renderAlerts(state) {
    const offers = new Map(asArray(state.offers).map(offer => [String(offer.id || offer.raw?.id || ''), offerParts(offer)]));
    const alerts = asArray(state.alerts).map(asObject).filter(alert => {
      const nested = asObject(alert.assessment || alert.decision);
      const matching = offers.get(String(alert.offer_id || ''));
      return nested.eligible === true || matching?.assessment.eligible === true || alert.verified === true;
    }).slice(-10).reverse();
    const container=$('#alerts-container');
    if (!alerts.length) {container.replaceChildren(emptyState('♧','Nenhum alerta de oportunidade ainda.','Você verá aqui ofertas no preço-alvo ou quedas verificadas. Sem dados completos, sem falso alarme.'));return;}
    const list=element('ul','alert-list');
    alerts.forEach(alert=>{const item=element('li');item.append(element('strong','',alert.title || (alert.kind === 'drop' ? 'Queda relevante de preço' : 'Oferta no preço-alvo')),element('p','',alert.message || alert.summary || alert.body || 'Consulte os detalhes da oferta vinculada.'),element('small','',`${formatDate(alert.created_at || alert.sent_at,{time:true,year:true})} · ${plain(alert.status,'Entrega não informada')}`));list.append(item);});container.replaceChildren(list);
  }

  function table(headers, rows) {
    const wrap=element('div','table-wrap');const tableNode=element('table');const head=element('thead');const tr=element('tr');headers.forEach(text=>tr.append(element('th','',text)));head.append(tr);const body=element('tbody');rows.forEach(cells=>{const row=element('tr');cells.forEach(content=>{const td=element('td');if(content instanceof Node)td.append(content);else td.textContent=plain(content);row.append(td);});body.append(row);});tableNode.append(head,body);wrap.append(tableNode);return wrap;
  }

  function renderHistory(state) {
    const runs=asArray(state.runs).map(asObject).sort(timeSort);put('#run-count',`${runs.length} ${runs.length===1?'execução':'execuções'}`);
    $('#runs-container').replaceChildren(runs.length ? table(['Quando · Brasília','Resultado','Detalhes'],runs.map(run=>[formatDate(run.started_at,{time:true,year:true}),badge(statusLabel(run.status),['error','failed','blocked'].includes(run.status)?'error':'neutral'),run.summary])) : emptyState('◷','Nenhuma execução registrada.','Quando a rotina rodar, o resultado será publicado aqui.'));
    const offers=asArray(state.offers).map(offerParts).reverse();
    $('#raw-offers-container').replaceChildren(offers.length?table(['Coleta','Viagem','Preço / pessoa','Validação','Fonte'],offers.map(offer=>{const validation=element('div');validation.append(badge(offer.assessment.eligible===true?'ELEGÍVEL':'NÃO VALIDADA',offer.assessment.eligible===true?'success':'neutral'));const reasons=asArray(offer.assessment.reasons);if(reasons.length)validation.append(element('small','',reasons.join('; ')));return [formatDate(offer.raw.observed_at,{time:true,year:true}),`${cityName(offer.destination)} · ${formatDate(offer.departure)}`,money(offer.price),validation,link(offer.raw.url,plain(offer.raw.source,'Fonte não informada'))];})):emptyState('◇','Nenhuma cotação recebida.','Uma consulta sem inventário disponível também fica registrada no histórico de execuções.'));
  }

  function renderProject(state,tasks,done) {
    const percent=tasks.length?Math.round(done/tasks.length*100):0;
    put('#project-summary',`${done} de ${tasks.length} tarefas concluídas. O status reflete entregas registradas, não tempo estimado.`);$('#project-progress').value=percent;put('#project-percent',`${percent}%`);
    const container=$('#tasks-container');const grid=element('div','task-grid');tasks.forEach(task=>{const card=element('article','task-card');const body=element('div','task-body');body.append(element('h3','',task.title),badge(task.status,String(task.status).toLowerCase()==='done'?'success':'neutral'),link(task.url,'Ver tarefa no GitHub ↗'));card.append(element('span','task-number',task.code),body);grid.append(card);});container.replaceChildren(grid);
    put('#drop-rule',`Queda relevante: a partir de ${plain(asObject(state.config).drop_threshold_percent)}%, comparando as mesmas datas, trechos, passageiros, cabine, bagagem e condições.`);
  }

  function render(state) {renderHeader(state);renderOffers(state);renderCandidates(state);renderChart(state);renderAlerts(state);renderHistory(state);}

  async function loadState(manual=false) {
    if(isLoading)return;isLoading=true;$('#refresh-button').disabled=true;setSync('loading',manual?'Atualizando dados':'Carregando dados');
    const controller=new AbortController();const timeout=setTimeout(()=>controller.abort(),15000);
    try {
      const url=new URL('data/state.json',document.baseURI);url.searchParams.set('_',String(Date.now()));
      const response=await fetch(url,{cache:'no-store',signal:controller.signal});
      if(!response.ok)throw new Error(`HTTP ${response.status}`);
      const result=await response.json();
      if(!result || typeof result!=='object' || Array.isArray(result) || !result.config)throw new Error('Estado inválido');
      currentState=result;render(result);$('#load-error').hidden=true;setSync('',`Dados atualizados às ${new Intl.DateTimeFormat('pt-BR',{timeZone:TIMEZONE,hour:'2-digit',minute:'2-digit'}).format(new Date())}`);
    } catch(error) {
      setSync('error','Não foi possível atualizar');$('#load-error').hidden=false;$('#load-error').textContent=currentState?'Não conseguimos buscar a atualização. Os dados anteriores continuam visíveis; tente novamente em instantes.':'O estado do monitor ainda não está disponível. Verifique a publicação da rotina e tente Atualizar. Nenhuma cotação foi inventada.';
      if(!currentState){$('#offers-container').replaceChildren(emptyState('↻','Aguardando os dados do monitor.','Use Atualizar para tentar carregar a versão publicada.'));$('#price-chart').replaceChildren(emptyState('⌁','Histórico ainda não disponível.','Os dados aparecem depois de uma coleta real.'));$('#alerts-container').replaceChildren(emptyState('♧','Sem dados de alertas.','Aguardando o estado publicado pelo monitor.'));}
    } finally {clearTimeout(timeout);isLoading=false;$('#refresh-button').disabled=false;}
  }

  function activateTab(name,focus=false){$$('[data-tab]').forEach(button=>{const active=button.dataset.tab===name;button.classList.toggle('active',active);button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1;if(active&&focus)button.focus();});$$('.tab-panel').forEach(panel=>panel.hidden=panel.id!==`panel-${name}`);}
  $$('[data-tab]').forEach((button,index)=>{button.addEventListener('click',()=>activateTab(button.dataset.tab));button.addEventListener('keydown',event=>{const tabs=$$('[data-tab]');let next=null;if(event.key==='ArrowRight'||event.key==='ArrowDown')next=(index+1)%tabs.length;if(event.key==='ArrowLeft'||event.key==='ArrowUp')next=(index-1+tabs.length)%tabs.length;if(event.key==='Home')next=0;if(event.key==='End')next=tabs.length-1;if(next!==null){event.preventDefault();activateTab(tabs[next].dataset.tab,true);}});});
  $$('[data-destination]').forEach(button=>button.addEventListener('click',()=>{selectedDestination=button.dataset.destination;$$('[data-destination]').forEach(other=>other.setAttribute('aria-pressed',String(other===button)));if(currentState)renderOffers(currentState);}));
  $('#price-ceiling').addEventListener('input',()=>{if(currentState)renderOffers(currentState);});$('#target-only').addEventListener('change',()=>{if(currentState)renderOffers(currentState);});$('#refresh-button').addEventListener('click',()=>loadState(true));
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)loadState();});
  setInterval(()=>{if(!document.hidden)loadState();},POLL_MS);loadState();
})();
