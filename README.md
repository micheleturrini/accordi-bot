# 🎸 accordi-bot (`accordi`)

Scarica gli accordi da [accordiespartiti.it](https://www.accordiespartiti.it/), trasponili nella tonalità che vuoi e stampali in **PDF e DOCX** in **una singola facciata A4**, con gli accordi **perfettamente allineati** sopra le sillabe giuste.

- **100% locale, zero AI, zero account, zero chiavi API**
- **1 sola facciata A4** (salvo brani eccezionalmente lunghi): niente giri di pagina sul leggio
- **Trasposizione precisa**: scegli la tonalità (`-k FA`) o i semitoni (`-t +2`), con diesis/bemolli corretti e allineamento preservato
- **Stampabile in bianco e nero**: font monospaziato pulito, zero sfondi colorati

---

## ⚡ Installazione in 2 comandi (Linux / macOS)

Apri il terminale e copia-incolla:

```bash
git clone https://github.com/micheleturrini/accordi-bot.git
cd accordi-bot && ./install.sh
```

Fatto! Non serve `sudo` e non sporca il Python di sistema (installa tutto in un ambiente isolato e crea il comando `accordi`).

> **Su Windows (PowerShell)** o se preferisci `pip` / `pipx`:
> ```bash
> pip install git+https://github.com/micheleturrini/accordi-bot.git
> # oppure con pipx:
> pipx install git+https://github.com/micheleturrini/accordi-bot.git
> ```

---

## 🎵 Come si usa (in 30 secondi)

Puoi lanciare `accordi` **da qualsiasi cartella** del terminale:

```bash
# 1. Cerca un brano per titolo/artista (crea PDF + DOCX nella cartella ./output)
accordi "Emozioni Battisti"

# 2. Oppure incolla direttamente il link da accordiespartiti.it
accordi https://www.accordiespartiti.it/accordi/italiani/battisti-lucio/emozioni-2/

# 3. Scarica SOLO il PDF e salvalo sulla Scrivania
accordi "Emozioni Battisti" -f pdf -o ~/Scrivania

# 4. Trasponi automaticamente nella tonalità che preferisci (es. FA, SOL, LA, MIm, SIb)
accordi "Emozioni Battisti" -k FA

# 5. Oppure trasponi di un numero preciso di semitoni (+2, -3, ecc.)
accordi "Verbum Panis" -t +2
```

Quando ci sono più risultati nella ricerca, il programma mostra una tabella numerata e ti chiede semplicemente di premere il numero del brano scelto.

---

## 📋 Riepilogo comandi

| Cosa vuoi fare | Comando |
|---|---|
| Cercare e scaricare PDF + DOCX | `accordi "Titolo Artista"` |
| Scaricare da URL diretto | `accordi https://www.accordiespartiti.it/...` |
| Solo PDF (`pdf`) o solo Word (`docx`) | `accordi "Titolo" -f pdf` |
| Scegliere la cartella di salvataggio | `accordi "Titolo" -o ~/Documenti/Accordi` |
| Trasporre a una tonalità | `accordi "Titolo" -k FA` |
| Trasporre di N semitoni | `accordi "Titolo" -t -2` |
| Rimuovere eventuale capotasto | `accordi "Titolo" --no-capo` |
| Riscaricare ignorando la cache locale | `accordi "Titolo" --no-cache` |
| Vedere l'aiuto completo | `accordi --help` |

---

## 🔧 Risoluzione problemi comuni

- **`accordi: comando non trovato` dopo l'installazione**
  Esegui una sola volta:
  ```bash
  echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc && source ~/.bashrc
  ```
  *(Se usi `zsh` su macOS/Linux, sostituisci `~/.bashrc` con `~/.zshrc`.)*
- **Errore `python3-venv` mancante su Ubuntu/Debian**
  ```bash
  sudo apt update && sudo apt install -y python3-venv
  ./install.sh
  ```
- **Come aggiornare all'ultima versione**
  ```bash
  cd accordi-bot && git pull && ./install.sh
  ```
- **Come disinstallare**
  ```bash
  cd accordi-bot && ./install.sh --uninstall
  ```

---

## 🛠️ Sviluppo e test (offline, zero rete)

```bash
cd accordi-bot
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v
```

---

## ⚖️ Nota etica e legale

Questo strumento è pensato **esclusivamente per uso personale e di studio**.
Rispetta `robots.txt` e i Termini di Servizio di `accordiespartiti.it`, limita le richieste a max 1 al secondo con cache locale in `~/.cache/accordi_bot/` e non aggira eventuali blocchi di accesso. **Non ridistribuire** i testi o gli accordi scaricati.

Licenza del codice: [MIT](LICENSE).
