#!/usr/bin/env bash
set -euo pipefail

# Installer locale "a prova di scemo" per accordi / accordi-bot (senza sudo, senza AI).
# Crea un virtualenv isolato in ~/.local/share/accordi-bot-venv e collega
# i comandi `accordi` e `accordi-bot` in ~/.local/bin/.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${HOME}/.local/share/accordi-bot-venv"
BIN_DIR="${HOME}/.local/bin"

if [[ "${1:-}" == "--uninstall" ]]; then
    echo "Rimozione di accordi-bot..."
    rm -f "${BIN_DIR}/accordi" "${BIN_DIR}/accordi-bot"
    rm -rf "${VENV_DIR}"
    echo "✔ Disinstallato correttamente."
    exit 0
fi

# 1. Controlla Python 3.11+
if ! command -v python3 >/dev/null 2>&1; then
    echo "✖ Errore: Python 3 non trovato."
    echo "  Su Ubuntu/Debian: sudo apt update && sudo apt install -y python3 python3-venv"
    echo "  Su macOS:         brew install python"
    exit 1
fi

PY_OK="$(python3 -c 'import sys; print(int(sys.version_info >= (3, 11)))')"
if [[ "${PY_OK}" != "1" ]]; then
    echo "✖ Errore: serve Python 3.11 o superiore (trovato: $(python3 --version))."
    exit 1
fi

# 2. Crea virtualenv isolato (controllando che python3-venv sia installato)
echo "==> Preparazione ambiente isolato in ${VENV_DIR}..."
if ! python3 -m venv "${VENV_DIR}" 2>/dev/null; then
    echo "✖ Errore: manca il modulo 'venv' di Python."
    echo "  Su Ubuntu/Debian esegui:"
    echo "    sudo apt update && sudo apt install -y python3-venv"
    echo "  Poi rilancia: ./install.sh"
    exit 1
fi

# 3. Installa il pacchetto
echo "==> Installazione di accordi-bot..."
"${VENV_DIR}/bin/pip" install --quiet --upgrade pip
"${VENV_DIR}/bin/pip" install --quiet --upgrade "${SCRIPT_DIR}"

# 4. Collega i comandi in ~/.local/bin
mkdir -p "${BIN_DIR}"
ln -sf "${VENV_DIR}/bin/accordi" "${BIN_DIR}/accordi"
ln -sf "${VENV_DIR}/bin/accordi-bot" "${BIN_DIR}/accordi-bot"

echo ""
echo "✔ Installazione completata!"
echo "  Comandi pronti: accordi  /  accordi-bot"

# 5. Verifica PATH e suggerisce fix se ~/.local/bin non è nel PATH
if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    echo ""
    echo "⚠ Attenzione: ${BIN_DIR} non è ancora nel tuo PATH."
    echo "  Esegui questi due comandi una sola volta:"
    echo "    echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.bashrc"
    echo "    source ~/.bashrc"
fi

echo ""
echo "Prova subito:"
echo "  accordi \"Emozioni Battisti\""
echo "  accordi \"Emozioni Battisti\" -f pdf -k FA"
