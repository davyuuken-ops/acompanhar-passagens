"""Painel estático do monitor, sem rede, dependências ou dados simulados."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path
from urllib.parse import urlsplit


def _text(value: object, fallback: str = "—") -> str:
    return escape(str(value if value is not None and value != "" else fallback), quote=True)


def _mapping(value: object) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _items(value: object) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _money(value: object, currency: object = "BRL") -> str:
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0:
            return "Não informado"
        formatted = f"{amount:,.2f}".replace(",", "x").replace(".", ",").replace("x", ".")
        return _text(("R$ " if currency == "BRL" else str(currency) + " ") + formatted)
    except (InvalidOperation, ValueError, TypeError):
        return "Não informado"


def _date(value: object) -> str:
    if not value:
        return "—"
    try:
        raw = str(value)
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if "T" not in raw and " " not in raw:
            return parsed.strftime("%d/%m/%Y")
        zone = parsed.strftime("%z")
        suffix = " UTC" if zone == "+0000" else (f" UTC{zone[:3]}:{zone[3:]}" if zone else " · fuso não informado")
        return parsed.strftime("%d/%m/%Y %H:%M") + suffix
    except (ValueError, TypeError):
        return _text(value)


def _link(value: object, label: str) -> str:
    url = str(value or "")
    try:
        parsed = urlsplit(url)
        valid = parsed.scheme.lower() in {"http", "https"} and bool(parsed.hostname)
        valid = valid and not parsed.username and not parsed.password
        valid = valid and not any(ord(char) < 32 for char in url)
    except ValueError:
        valid = False
    return f'<a href="{_text(url)}" rel="noopener noreferrer" target="_blank">{_text(label)} ↗</a>' if valid else _text(label)


def _first(data: Mapping, *keys: str) -> object:
    return next((data[k] for k in keys if data.get(k) is not None), None)


def _badge(value: object, completed: bool = False) -> str:
    return f'<span class="badge{" done" if completed else ""}">{_text(value)}</span>'


def render_dashboard(state: dict, output_path: str | Path) -> Path:
    """Write an escaped, standalone HTML snapshot and return its absolute path.

    Optional state keys: config, monitor_status, message, generated_at, runs,
    offers, alerts and tasks. No collection, scheduling or notifications happen
    here. ``offers`` may contain raw offer mappings or ``{raw, assessment}``.
    Only explicit ``assessment.eligible is True`` counts as a verified offer.
    """
    data = _mapping(state)
    config = _mapping(data.get("config"))
    runs = [_mapping(run) for run in _items(data.get("runs"))]
    offers = [_mapping(offer) for offer in _items(data.get("offers"))]
    alerts = [_mapping(alert) for alert in _items(data.get("alerts"))]
    tasks = [_mapping(task) for task in _items(data.get("tasks"))]
    verified = [offer for offer in offers if _mapping(offer.get("assessment")).get("eligible") is True]
    completed = sum(str(task.get("status", "")).lower() in {"done", "concluído", "concluída"} for task in tasks)
    progress = round(completed / len(tasks) * 100) if tasks else 0
    last_run = max(runs, key=lambda run: str(run.get("started_at", "")), default={})
    departures = " · ".join(_date(date) for date in _items(config.get("departure_dates"))) or "Datas ainda não registradas"
    currency = config.get("currency", "BRL")
    target = _money(config.get("target_per_person"), currency)
    status = _text(data.get("monitor_status"), "Status não informado")
    message = _text(data.get("message"), "Este painel mostra o último estado registrado. Não realiza buscas nem envia alertas por conta própria.")
    automation = _mapping(data.get("automation"))
    automation_info = ""
    if automation:
        enabled = automation.get("is_enabled")
        automation_status = "Agendamento ativado" if enabled is True else ("Agendamento pausado" if enabled is False else "Estado do agendamento não informado")
        automation_info = f'<p class=automation><strong>{automation_status}</strong> · {_text(automation.get("display_schedule"), "Horário não informado")} · {_text(_first(automation, "timezone", "default_timezone"), "Fuso não informado")}</p><p class=automation>A execução e a entrega dos avisos ocorrem na automação configurada. Este HTML é apenas uma fotografia do acompanhamento.</p>'

    offer_rows = []
    for offer in offers:
        raw = _mapping(offer.get("raw")) or offer
        assessment = _mapping(offer.get("assessment"))
        eligible = assessment.get("eligible") is True
        reasons = assessment.get("reasons", assessment.get("rejection_reasons", []))
        if isinstance(reasons, (list, tuple)):
            reason = "; ".join(str(item) for item in reasons)
        else:
            reason = str(reasons or "")
        result = "Elegível" if eligible else "Sem elegibilidade comprovada"
        if reason:
            result += " · " + reason
        route = _first(raw, "route", "itinerary", "destination", "destination_airport")
        outbound = [_mapping(segment) for segment in _items(raw.get("outbound"))]
        inbound = [_mapping(segment) for segment in _items(raw.get("return"))]
        if route is None and outbound:
            route = " → ".join(str(segment.get("origin") or "?") for segment in outbound)
            route += " → " + str(outbound[-1].get("destination") or "?")
        if isinstance(route, (list, tuple, dict)):
            route = str(route)
        price = _first(raw, "price_per_person", "per_person_price", "amount_per_person")
        if price is None:
            price = _first(assessment, "price_per_person", "per_person_price")
        source_url = _first(raw, "url", "booking_url", "source_url")
        source = str(_first(raw, "source", "provider") or "Fonte não informada")
        departure = _first(raw, "departure_date", "outbound_date") or (outbound[0].get("departure") if outbound else None)
        return_date = _first(raw, "return_date", "inbound_date") or (inbound[0].get("departure") if inbound else None)
        total_price = _first(raw, "total_price", "price_total")
        if total_price is None:
            total_price = assessment.get("total_price")
        total_label = "Total: " + _money(total_price, raw.get("currency", currency)) if total_price is not None else "Total não informado"
        if eligible and assessment.get("target_met") is True:
            result = "Dentro da meta · " + result
        offer_rows.append("<tr>"
            f"<td>{_date(_first(raw, 'observed_at', 'collected_at', 'fetched_at'))}</td>"
            f"<td>{_text(route)}<small>Ida: {_date(departure)}<br>Volta: {_date(return_date)}</small></td>"
            f"<td class=price>{_money(price, raw.get('currency', currency))}<small>por pessoa<br>{total_label}</small></td>"
            f"<td>{_badge(result, eligible)}</td><td>{_link(source_url, source)}</td></tr>")
    offers_content = ("<div class=table-wrap><table><thead><tr><th>Coleta</th><th>Viagem</th><th>Preço</th><th>Verificação</th><th>Fonte</th></tr></thead><tbody>" + "".join(offer_rows) + "</tbody></table></div>") if offer_rows else '<div class=empty><strong>Nenhuma oferta registrada</strong><p>Preços aparecerão aqui após uma coleta real. Datas sem inventário disponível não significam ausência de voos.</p></div>'

    task_rows = "".join(f'<li><div><span class=task-code>{_text(task.get("code"))}</span>{_link(task.get("url"), str(task.get("title") or "Tarefa sem título"))}</div>{_badge(task.get("status"), str(task.get("status", "")).lower() == "done")}</li>' for task in tasks)
    tasks_content = f'<ol class=tasks>{task_rows}</ol>' if tasks else '<p class=muted>Nenhuma tarefa registrada neste estado.</p>'
    run_rows = "".join(f'<tr><td>{_date(run.get("started_at"))}</td><td>{_badge(run.get("status"))}</td><td>{_text(run.get("summary"))}</td></tr>' for run in sorted(runs, key=lambda run: str(run.get("started_at", "")), reverse=True)[:30])
    runs_content = '<div class=table-wrap><table><thead><tr><th>Início</th><th>Resultado</th><th>Detalhe</th></tr></thead><tbody>' + run_rows + '</tbody></table></div>' if run_rows else '<p class=muted>Nenhuma execução registrada. O monitoramento ainda não tem evidência de consulta.</p>'
    alert_rows = "".join(f'<li><strong>{_text(_first(alert, "title", "type", "reason"), "Alerta registrado")}</strong><p>{_text(_first(alert, "message", "summary", "body"), "Sem descrição")}</p><small>{_date(_first(alert, "created_at", "sent_at", "observed_at"))} · {_text(alert.get("status"), "Entrega não informada")}</small></li>' for alert in alerts[-20:][::-1])
    alerts_content = f'<ul class=alerts>{alert_rows}</ul>' if alert_rows else '<p class=muted>Nenhum alerta registrado. Registro de alerta e entrega de notificação são etapas distintas.</p>'
    html = f'''<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Passagens para o Japão · Monitor</title>
<style>
:root{{color-scheme:light;--ink:#182522;--muted:#586763;--line:#dce5df;--accent:#126650;--paper:#fff;--ground:#f2f5f1}}*{{box-sizing:border-box}}body{{margin:0;background:var(--ground);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}}a{{color:#0b624a;text-decoration:none}}a:hover{{text-decoration:underline}}a:focus-visible{{outline:3px solid #db9b23;outline-offset:4px}}main{{max-width:1160px;margin:auto;padding:40px 24px 60px}}header{{display:flex;justify-content:space-between;gap:20px;align-items:flex-start;margin-bottom:26px}}.eyebrow{{font-size:12px;font-weight:750;text-transform:uppercase;letter-spacing:.15em;color:var(--accent);margin:0 0 8px}}h1{{font-size:clamp(26px,4vw,40px);line-height:1.15;letter-spacing:-.04em;margin:0 0 10px}}h2{{font-size:19px;letter-spacing:-.02em;margin:0 0 18px}}p{{margin:8px 0}}.muted,small{{color:var(--muted)}}.badge{{display:inline-block;white-space:normal;padding:5px 9px;border-radius:7px;background:#edf0ed;color:#35443e;font-size:12px;font-weight:650}}.done{{background:#def2e7;color:#165338}}.status{{border:1px solid #bfd3c5;background:#e8f2eb;border-radius:12px;padding:18px 22px;margin-bottom:20px}}.status p{{margin:6px 0 0}}.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:22px}}.stat,.card{{background:var(--paper);border:1px solid var(--line);border-radius:12px}}.stat{{padding:18px 20px}}.stat .value{{display:block;font-size:25px;line-height:1.25;font-weight:750;letter-spacing:-.03em;margin-top:7px}}.stat .label{{font-size:12px;color:var(--muted)}}.card{{padding:24px;margin-bottom:20px;overflow:hidden}}.split{{display:grid;grid-template-columns:1.1fr 1fr;gap:20px}}.split .card{{margin-bottom:20px}}.rules{{display:grid;grid-template-columns:100px 1fr;gap:13px 18px;margin:0}}dt{{color:var(--muted);font-size:13px}}dd{{margin:0;font-weight:550}}.table-wrap{{overflow:auto}}table{{border-collapse:collapse;width:100%;font-size:13px;text-align:left}}th{{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700;border-bottom:1px solid var(--line);padding:0 15px 12px 0}}td{{padding:15px 15px 15px 0;border-bottom:1px solid #edf1ed;vertical-align:top;min-width:110px;overflow-wrap:anywhere}}tbody tr:last-child td{{border-bottom:0}}td small{{display:block;font-size:11px;margin-top:5px;font-weight:400}}.price{{font-weight:750;white-space:nowrap}}.empty{{border:1px dashed #cbd9cf;border-radius:9px;padding:26px;background:#fafcf9}}.empty p{{color:var(--muted);max-width:670px}}.tasks,.alerts{{list-style:none;padding:0;margin:0}}.tasks li{{display:flex;justify-content:space-between;align-items:start;gap:14px;border-top:1px solid #edf1ed;padding:14px 0}}.tasks li:first-child{{border-top:0}}.task-code{{display:block;font-size:10px;color:var(--muted);letter-spacing:.07em;margin-bottom:3px}}.tasks a{{font-weight:600;font-size:13px}}.progress-track{{height:7px;background:#e7eee8;border-radius:20px;margin:10px 0 20px;overflow:hidden}}.progress-fill{{height:100%;background:var(--accent);width:{progress}%}}.alerts li{{padding:12px 0;border-bottom:1px solid var(--line)}}.alerts p{{font-size:13px}}footer{{font-size:12px;color:var(--muted);display:flex;justify-content:space-between;gap:20px}}.subhead{{display:flex;justify-content:space-between;gap:15px;align-items:baseline}}.subhead p{{font-size:12px;color:var(--muted)}}@media(max-width:800px){{.stats{{grid-template-columns:repeat(2,1fr)}}.split{{grid-template-columns:1fr}}header,footer{{display:block}}header .badge{{margin-top:10px}}main{{padding:24px 16px}}.card{{padding:20px}}}}@media(max-width:420px){{.stats{{grid-template-columns:1fr 1fr}}.stat{{padding:14px}}.stat .value{{font-size:21px}}.rules{{grid-template-columns:75px 1fr}}}}
</style></head><body><main>
<header><div><p class=eyebrow>São Paulo → Japão</p><h1>A próxima viagem,<br>pelo preço certo.</h1><p class=muted>Preços verificados, critérios claros e progresso visível.</p></div>{_badge('Painel de acompanhamento')}</header>
<section class=status aria-label="Estado do monitor"><strong>{status}</strong><p>{message}</p>{automation_info}</section>
<div class=stats><div class=stat><span class=label>Meta de ida e volta / pessoa</span><span class=value>{target}</span></div><div class=stat><span class=label>Ofertas elegíveis registradas</span><span class=value>{len(verified)}</span></div><div class=stat><span class=label>Tarefas concluídas</span><span class=value>{completed} <span class=muted>/ {len(tasks)}</span></span></div><div class=stat><span class=label>Última execução registrada</span><span class=value style="font-size:16px">{_date(last_run.get('started_at'))}</span></div></div>
<section class=card><div class=subhead><h2>Ofertas e verificações</h2><p>Sem estimativas apresentadas como cotações</p></div>{offers_content}</section>
<div class=split><section class=card><h2>Regras da busca</h2><dl class=rules><dt>Saída</dt><dd>{departures}</dd><dt>Duração</dt><dd>{_text(config.get('trip_days'))} dias</dd><dt>Passageiros</dt><dd>{_text(config.get('adults'))} adultos · econômica</dd><dt>Aeroportos</dt><dd>São Paulo → Tóquio ou Osaka</dd><dt>Conexões</dt><dd>Excluir EUA na ida e na volta</dd><dt>Queda relevante</dt><dd>{_text(config.get('drop_threshold_percent'))}% · comparação de ofertas equivalentes</dd></dl><p class=muted style="font-size:12px;margin-top:22px">Preço, bagagem, documentação de trânsito e disponibilidade precisam constar na verificação de cada oferta.</p></section><section class=card><div class=subhead><h2>Plano de entrega</h2><p>{progress}% das tarefas</p></div><div class=progress-track role=progressbar aria-label="Tarefas concluídas" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{progress}"><div class=progress-fill></div></div>{tasks_content}</section></div>
<section class=card><h2>Histórico de execuções</h2>{runs_content}</section><section class=card><h2>Alertas registrados</h2>{alerts_content}</section>
<footer><span>Uma fotografia do estado registrado. Atualize o arquivo após uma nova execução.</span><span>Gerado em {_date(data.get('generated_at'))}</span></footer>
</main></body></html>'''
    path = Path(output_path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path
