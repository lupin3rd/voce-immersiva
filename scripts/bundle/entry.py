"""Entry point dell'eseguibile congelato.

Tiene la stessa CLI dell'installazione normale: ``voce --demo``, ``--mic``, ecc.
``freeze_support()`` è la prima cosa dentro ``main()`` (vedi app/cli.py): qui non
serve altro.
"""

from app.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
