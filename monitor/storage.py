"""Histórico local transacional. Nenhuma oferta é criada por este módulo."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript('''
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY, started_at TEXT, status TEXT, summary TEXT);
        CREATE TABLE IF NOT EXISTS observations (
            id INTEGER PRIMARY KEY, fingerprint TEXT UNIQUE, observed_at TEXT,
            comparison_key TEXT, raw TEXT, assessment TEXT);
        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY, fingerprint TEXT UNIQUE, created_at TEXT,
            observation_id INTEGER, kind TEXT, detail TEXT);
    ''')
    try:
        yield db
    finally:
        db.close()


def record_run(db, status, summary):
    with db:
        db.execute('INSERT INTO runs(started_at,status,summary) VALUES(?,?,?)',
                   (now(), status, summary))


def comparison_key(assessment):
    return json.dumps(assessment.get('comparison_key'), sort_keys=True, ensure_ascii=False)


def previous_offer(db, assessment):
    rows = db.execute('SELECT raw,assessment FROM observations WHERE comparison_key=? ORDER BY observed_at DESC,id DESC',
                      (comparison_key(assessment),)).fetchall()
    for row in rows:
        if json.loads(row['assessment']).get('eligible'):
            return json.loads(row['raw'])
    return None


def save_offer(db, raw, assessment, alert):
    # observed_at is part of observation identity; alert identity deliberately excludes it.
    serialized = json.dumps(raw, sort_keys=True, ensure_ascii=False)
    fingerprint = hashlib.sha256(serialized.encode()).hexdigest()
    created_alert = False
    with db:
        db.execute('INSERT OR IGNORE INTO observations(fingerprint,observed_at,comparison_key,raw,assessment) VALUES(?,?,?,?,?)',
                   (fingerprint, raw.get('observed_at', now()), comparison_key(assessment), serialized,
                    json.dumps(assessment, ensure_ascii=False)))
        row = db.execute('SELECT id FROM observations WHERE fingerprint=?', (fingerprint,)).fetchone()
        if alert.get('alert'):
            identity = json.dumps({'route': comparison_key(assessment), 'price': assessment.get('total_price'),
                                   'kind': alert.get('kind')}, sort_keys=True)
            alert_key = hashlib.sha256(identity.encode()).hexdigest()
            cursor = db.execute('INSERT OR IGNORE INTO alerts(fingerprint,created_at,observation_id,kind,detail) VALUES(?,?,?,?,?)',
                                (alert_key, now(), row['id'], alert.get('kind'), json.dumps(alert, ensure_ascii=False)))
            created_alert = cursor.rowcount == 1
    return created_alert


def export_state(db, config, tasks=None, automation=None):
    runs = [dict(row) for row in db.execute('SELECT * FROM runs ORDER BY id DESC LIMIT 50')]
    offers = [{'raw': json.loads(row['raw']), 'assessment': json.loads(row['assessment'])}
              for row in db.execute('SELECT raw,assessment FROM observations ORDER BY observed_at DESC,id DESC LIMIT 200')]
    alerts = [dict(row) for row in db.execute('SELECT * FROM alerts ORDER BY id DESC LIMIT 50')]
    last = runs[0]['status'] if runs else None
    status = {'outside_window': 'Aguardando abertura de inventário',
              'source_error': 'Consulta bloqueada: fonte indisponível',
              'no_verified_offers': 'Consulta sem ofertas completas verificadas',
              'success': 'Histórico atualizado com ofertas verificadas',
              'research': 'Pesquisa de fontes concluída; aguardando primeira coleta de preços'}.get(last, 'Aguardando primeira coleta de preços verificável')
    return {'config': config, 'runs': runs, 'offers': offers, 'alerts': alerts,
            'tasks': tasks or [], 'automation': automation or {},
            'monitor_status': status,
            'message': 'Nenhum preço foi inventado. Alertas exigem ida e volta completas, em BRL e para 2 adultos. '
                       'O histórico local registra observações importadas; a busca recorrente usa a automação do ChatGPT.',
            'generated_at': now()}
