#!/usr/bin/env bash
# Validação local completa no notebook antes de enviar ao homelab.
# Não acessa a câmera, não altera systemd e nunca imprime segredos do .env.

set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

cd -- "$(dirname -- "$0")/.."

echo "=== 1/4 Verificando sintaxe dos scripts shell ==="
for script in scripts/*.sh; do
    bash -n "$script"
    echo "OK: $script"
done

echo ""
echo "=== 2/4 Verificando sintaxe do código Python ==="
python3 -IB -c 'import ast, pathlib; ast.parse(pathlib.Path("src/gravador.py").read_text(encoding="utf-8"))'
echo "OK: src/gravador.py"

echo ""
echo "=== 3/4 Verificando configuração local (.env) ==="
if [[ ! -f .env ]]; then
    echo "Aviso: arquivo .env não encontrado. Copie .env.example para .env se quiser usar URLCAMERA localmente."
else
    python3 -IB - <<'PY'
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("cam", Path("src/gravador.py"))
cam = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cam)

url = cam.load_env_url(Path(".env"))
if url is None:
    print("Info: .env encontrado, mas URLCAMERA ainda está vazio (preencha manualmente quando for testar com a câmera).")
else:
    cam.check(url)
    print("OK: .env encontrado e formato de URLCAMERA válido (valor mantido oculto).")
PY
fi

echo ""
echo "=== 4/4 Executando suíte de testes (Python + scripts) ==="
python3 -IB -m unittest discover -s tests -v

echo ""
echo "Validação concluída com sucesso."
