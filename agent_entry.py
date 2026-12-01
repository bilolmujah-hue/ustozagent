"""PyInstaller kirish nuqtasi (SinfNazorat.exe)."""
import multiprocessing
import sys

from agent.main import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
