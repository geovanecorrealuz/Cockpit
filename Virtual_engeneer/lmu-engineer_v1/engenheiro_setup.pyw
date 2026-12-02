"""Abre o Engenheiro de Setup LMU sem janela de CMD (duplo clique ou atalho)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _fatal(message: str) -> None:
    # Sem console, uma caixa de mensagem é a única forma de avisar.
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("Engenheiro de Setup LMU", message)
    except Exception:
        pass


try:
    from lmu_engineer.gui.app import log_exception, run
except ModuleNotFoundError as exc:
    _fatal(f"Falta instalar algo ({exc.name}). Rode o INSTALAR.bat de novo.")
    raise SystemExit(1)

try:
    run()
except Exception:
    log_exception()
    _fatal("O app fechou por causa de um erro. Detalhes em %APPDATA%\\EngenheiroSetupLMU\\erro.log")
    raise
