"""Empacota o painel web sem incluir credenciais ou arquivos do computador."""
import json
import shutil
from pathlib import Path


def build(root=None):
    root = Path(root or Path(__file__).resolve().parent.parent)
    source = root / 'web'
    out = root / 'output'
    out.mkdir(parents=True, exist_ok=True)
    for filename in ('index.html', 'app.js', 'styles.css'):
        shutil.copyfile(source / filename, out / filename)
    state_path = root / 'data/state.json'
    state = json.loads(state_path.read_text(encoding='utf-8'))
    # O site não precisa do identificador de conversa nem do agendamento antigo.
    state.pop('automation', None)
    state['github'] = {
        'repository_url': 'https://github.com/davyuuken-ops/acompanhar-passagens',
        'actions_url': 'https://github.com/davyuuken-ops/acompanhar-passagens/actions',
        'project_url': 'https://github.com/users/davyuuken-ops/projects/1/views/1'
    }
    (out / 'data').mkdir(exist_ok=True)
    (out / 'data/state.json').write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding='utf-8')
    (out / '.nojekyll').write_text('', encoding='utf-8')
    print(f'Painel web preparado em {out}; {len(state.get("offers", []))} ofertas verificadas registradas.')


if __name__ == '__main__':
    build()
