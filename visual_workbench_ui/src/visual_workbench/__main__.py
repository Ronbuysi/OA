# The absolute import works both with ``python -m visual_workbench`` and with
# PyInstaller, which executes this entry-point file as its frozen __main__.
from visual_workbench.app import main


if __name__ == "__main__":
    raise SystemExit(main())
