"""Entrypoint principale per accordi-bot."""

from __future__ import annotations

from accordi_bot.cli import cli


def main() -> None:
    """Avvia l'applicazione CLI accordi-bot."""
    cli()


if __name__ == "__main__":
    main()
