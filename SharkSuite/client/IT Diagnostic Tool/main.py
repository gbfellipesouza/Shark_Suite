"""Ponto de entrada do IT Diagnostic Tool."""

from __future__ import annotations

import sys


def main() -> int:
    from src.ui.app import DiagnosticApp

    app = DiagnosticApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
