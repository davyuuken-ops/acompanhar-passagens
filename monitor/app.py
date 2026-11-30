"""CLI: python -m monitor.app --help. Sem credenciais nem dependências externas."""
import argparse
import json
from pathlib import Path
from .core import generate_searches, evaluate_offer, assess_alert
from .storage import connect, record_run, previous_offer, save_offer, export_state
from .dashboard import render_dashboard

ROOT = Path(__file__).resolve().parent.parent


def load_json(path, default=None):
    return json.loads(Path(path).read_text(encoding='utf-8')) if Path(path).exists() else default


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(ROOT / 'config/monitor.json'))
    parser.add_argument('--db', default=str(ROOT / 'data/history.sqlite3'))
    parser.add_argument('--output', default=str(ROOT / 'output'))
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('searches', help='Gerar combinações de busca; não consultar preços')
    sub.add_parser('dashboard', help='Atualizar painel a partir do histórico local')
    log = sub.add_parser('record-run', help='Registrar o resultado real de uma consulta/pesquisa')
    log.add_argument('--status', required=True, choices=['outside_window', 'no_verified_offers', 'success', 'source_error', 'research'])
    log.add_argument('--summary', required=True)
    ingest = sub.add_parser('ingest', help='Importar ofertas completas verificadas em JSON; não é coletor')
    ingest.add_argument('input')
    args = parser.parse_args(argv)
    config = load_json(args.config)
    if not isinstance(config, dict):
        parser.error('Arquivo de configuração não encontrado ou inválido')
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    if args.command == 'searches':
        searches = generate_searches(config)
        (out / 'searches.json').write_text(json.dumps(searches, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f'{len(searches)} combinações geradas. Nenhuma consulta de preço foi realizada.')
        return
    with connect(args.db) as db:
        if args.command == 'record-run':
            record_run(db, args.status, args.summary)
        if args.command == 'ingest':
            payload = load_json(args.input)
            offers = payload.get('offers') if isinstance(payload, dict) else payload
            if not isinstance(offers, list) or not all(isinstance(item, dict) for item in offers):
                parser.error('Esperado array de ofertas ou objeto {"offers": [...]}')
            eligible = new_alerts = 0
            for raw in offers:
                result = evaluate_offer(raw, config)
                prior = previous_offer(db, result) if result.get('eligible') else None
                alert = assess_alert(raw, prior, config)
                eligible += bool(result.get('eligible'))
                new_alerts += save_offer(db, raw, result, alert)
            record_run(db, 'success' if eligible else 'no_verified_offers',
                       f'{len(offers)} observações importadas; {eligible} elegíveis; {new_alerts} novos alertas locais.')
            print(f'{eligible} ofertas elegíveis; {new_alerts} novos alertas locais. A importação não envia notificações.')
        state = export_state(db, config, load_json(ROOT / 'config/tasks.json', []),
                             load_json(ROOT / 'config/automation.json', {}))
    (out / 'state.json').write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding='utf-8')
    render_dashboard(state, out / 'painel-passagens.html')
    print(out / 'painel-passagens.html')


if __name__ == '__main__':
    main()
