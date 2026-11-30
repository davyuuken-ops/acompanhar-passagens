"""GitHub Actions entry point; absent collectors never count as a price query.

Run: python -m monitor.github_run --output output --db data/history.sqlite3
This module does not read or print API credentials. A future collector can be
passed to run_monitor as provider(config, searches) -> list[normalized_offer].
The callback must raise on failed/partial queries; [] means a completed query
without offers. Inventory-window estimates are not evidence of availability.
"""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path

from .core import DEFAULT_CONFIG, EXCLUDED_COUNTRIES, KNOWN_COUNTRIES, assess_alert, evaluate_offer, generate_searches
from .dashboard import render_dashboard
from .storage import connect, export_state, previous_offer, record_run, save_offer


ROOT = Path(__file__).resolve().parent.parent
PROJECT_URL = "https://github.com/users/davyuuken-ops/projects/1/views/1"
BOOKING_HORIZONS = {"British Airways": 355, "Qatar Airways": 360, "Emirates": 328}


def booking_windows(config, today=None):
    """Estimate earliest date for a full return ticket at each booking horizon.

    The horizon is advisory: a route may have inventory later or not operate.
    Eligible means only that a complete ticket is within this horizon, not that
    prices have been checked or flights are available.
    """
    current = today or datetime.now(timezone.utc).date()
    if isinstance(current, datetime):
        current = current.date()
    cfg = deepcopy(DEFAULT_CONFIG)
    cfg.update(config)
    duration = cfg["trip_days"]
    if not isinstance(duration, int) or isinstance(duration, bool) or duration < 1:
        raise ValueError("trip_days deve ser inteiro positivo")
    if not isinstance(cfg["departure_dates"], list) or not cfg["departure_dates"]:
        raise ValueError("departure_dates deve conter datas")
    result = []
    for departure in cfg["departure_dates"]:
        outbound = date.fromisoformat(departure)
        inbound = outbound + timedelta(days=duration)
        for airline, horizon in BOOKING_HORIZONS.items():
            earliest = inbound - timedelta(days=horizon)
            result.append({
                "airline": airline, "horizon_days": horizon,
                "departure_date": outbound.isoformat(),
                "return_date": inbound.isoformat(),
                "earliest_round_trip_search": earliest.isoformat(),
                "within_window": outbound >= current and current >= earliest,
                "days_until_window": max(0, (earliest - current).days),
            })
    return result


def _github_metadata():
    repository = os.environ.get("GITHUB_REPOSITORY")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    run_id = os.environ.get("GITHUB_RUN_ID")
    return {
        "repository": repository,
        "repository_url": f"{server}/{repository}" if repository else None,
        "actions_url": f"{server}/{repository}/actions" if repository else None,
        "run_url": f"{server}/{repository}/actions/runs/{run_id}" if repository and run_id else None,
        "project_url": PROJECT_URL,
    }


def run_monitor(config, db_path, state_path, output_dir, *, tasks=None,
                provider=None, today=None, initial_error=False):
    """Persist one run and render state even on a recoverable source failure.

    Returns {status, exit_code, state_path, dashboard_path, summary}. Missing or
    failed collectors return 2 AFTER saving the source_error state. A complete
    query with zero eligible offers returns 0 and no_verified_offers.
    """
    cfg = deepcopy(DEFAULT_CONFIG)
    if isinstance(config, dict):
        cfg.update(config)
    else:
        initial_error = True
    output = Path(output_dir)
    state_path = Path(state_path)
    output.mkdir(parents=True, exist_ok=True)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    windows, searches = [], []
    provider_info, candidates = {}, []
    status, exit_code = "source_error", 2
    summary = "Configuração inválida; nenhuma consulta de preços foi executada."
    try:
        if initial_error:
            raise ValueError("Invalid configuration")
        windows = booking_windows(cfg, today)
        searches = generate_searches(cfg)
    except (ValueError, TypeError, KeyError, OverflowError):
        initial_error = True

    with connect(db_path) as db:
        if not initial_error:
            if not any(item["within_window"] for item in windows):
                status, exit_code = "outside_window", 0
                opening = min(item["earliest_round_trip_search"] for item in windows)
                summary = (
                    "Ida e volta completas ainda fora das janelas das companhias avaliadas. "
                    f"Primeira abertura estimada: {opening}. "
                    "Nenhuma consulta de preço foi executada; isto não comprova indisponibilidade de voos."
                )
            elif provider is None:
                summary = (
                    "Ao menos uma ida e volta já cabe na janela estimada, mas não há coletor "
                    "de preços configurado. Nenhuma consulta real foi executada."
                )
            else:
                try:
                    open_dates = {item['departure_date'] for item in windows if item['within_window']}
                    available_searches = [item for item in searches if item['departure_date'] in open_dates]
                    offers = provider(deepcopy(cfg), deepcopy(available_searches))
                    if isinstance(offers, dict):
                        payload = offers
                        if payload.get('status') not in {'disabled', 'configuration_required', 'source_error', 'quota_exhausted', 'candidates_need_review', 'no_verified_offers'}:
                            raise ValueError('Unknown provider status')
                        provider_info = {key: payload.get(key) for key in (
                            'status', 'summary', 'requests_used', 'budget_used_today',
                            'budget_day_utc', 'limitations') if key in payload}
                        candidates = payload.get('candidates', [])
                        if not isinstance(candidates, list) or not all(isinstance(item, dict) for item in candidates):
                            raise ValueError('Malformed candidate list')
                        candidates = [item for item in candidates if not any(
                            KNOWN_COUNTRIES.get(segment.get(airport)) in EXCLUDED_COUNTRIES
                            for journey in ('outbound', 'return')
                            for segment in item.get(journey, []) if isinstance(segment, dict)
                            for airport in ('origin', 'destination'))]
                        if payload.get('status') in {'disabled', 'configuration_required', 'source_error', 'quota_exhausted'}:
                            raise ValueError('Provider did not complete a verified query')
                        offers = payload.get('offers', [])
                    if not isinstance(offers, list) or not all(isinstance(offer, dict) for offer in offers):
                        raise ValueError("Provider response must be a list of offers")
                    # Assess all responses before writing to avoid marking partial
                    # imports successful after a malformed provider response.
                    assessed = [(offer, evaluate_offer(offer, cfg)) for offer in offers]
                    eligible = new_alerts = 0
                    for raw, assessment in assessed:
                        prior = previous_offer(db, assessment) if assessment["eligible"] else None
                        decision = assess_alert(raw, prior, cfg)
                        eligible += int(assessment["eligible"])
                        new_alerts += int(save_offer(db, raw, assessment, decision))
                    status = "success" if eligible else "no_verified_offers"
                    exit_code = 0
                    summary = (
                        f"Consulta concluída: {len(offers)} observações; {eligible} ofertas "
                        f"elegíveis; {new_alerts} novos alertas registrados no painel. "
                        "O registro no painel não confirma envio de notificação externa."
                    )
                    if provider_info:
                        summary = provider_info.get('summary') or summary
                except Exception:
                    # Exception messages can contain credential-bearing request
                    # URLs. Only the stable, sanitized outcome reaches artifacts.
                    summary = "Falha do coletor de preços; consulta não confirmada. Nenhuma disponibilidade foi inferida."
                    status, exit_code = "source_error", 2
        record_run(db, status, summary)
        automation = {
            "provider": "GitHub Actions",
            "is_enabled": None,
            "display_schedule": "Conforme workflow do repositório",
            "timezone": cfg.get("timezone", "America/Sao_Paulo"),
        }
        state = export_state(db, cfg, tasks or [], automation)
    state["github"] = _github_metadata()
    state["booking_windows"] = windows
    state["booking_window_note"] = "Estimativas pelas janelas publicadas; estar na janela não confirma inventário nem preço."
    state["collector_configured"] = provider is not None
    state['provider'] = provider_info or {
        'status': 'awaiting_window' if provider is not None else 'not_configured',
        'summary': 'A coleta de preços requer chave da fonte e confirmação da base de preço; a janela de venda é verificada sem chamadas pagas.'
    }
    state['candidates'] = candidates
    state["execution"] = {"status": status, "exit_code": exit_code, "summary": summary}
    state["message"] = (
        "A execução ocorre no GitHub Actions e este painel mostra o último estado persistido. "
        "Janelas de venda são estimativas; ofertas e alertas dependem de coleta real verificável. "
        "Nenhuma notificação externa é enviada por este módulo."
    )
    serialized = json.dumps(state, indent=2, ensure_ascii=False)
    state_path.write_text(serialized, encoding="utf-8")
    (output / "state.json").write_text(serialized, encoding="utf-8")
    (output / "searches.json").write_text(json.dumps(searches, indent=2, ensure_ascii=False), encoding="utf-8")
    dashboard = render_dashboard(state, output / "painel-passagens.html")
    # A workflow may replace index.html with its richer static Pages frontend.
    if not (output / "index.html").exists():
        (output / "index.html").write_text(Path(dashboard).read_text(encoding="utf-8"), encoding="utf-8")
    return {"status": status, "exit_code": exit_code, "state_path": str(state_path),
            "dashboard_path": str(dashboard), "summary": summary}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(ROOT / "config/monitor.json"))
    parser.add_argument("--db", default=str(ROOT / "data/history.sqlite3"))
    parser.add_argument("--state", default=str(ROOT / "data/state.json"))
    parser.add_argument("--output", default=str(ROOT / "output"))
    parser.add_argument("--tasks", default=str(ROOT / "config/tasks.json"))
    args = parser.parse_args(argv)
    invalid = False
    try:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config, invalid = {}, True
    try:
        tasks = json.loads(Path(args.tasks).read_text(encoding="utf-8"))
        if not isinstance(tasks, list):
            tasks = []
    except (OSError, ValueError):
        tasks = []
    provider = None
    if os.environ.get('SERPAPI_API_KEY'):
        from .serpapi_provider import collect_candidates

        def provider(cfg, searches):
            return collect_candidates(searches, Path(args.db).parent / 'provider-state.json')

    result = run_monitor(config, args.db, args.state, args.output,
                         tasks=tasks, initial_error=invalid, provider=provider)
    print(result["summary"])
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
