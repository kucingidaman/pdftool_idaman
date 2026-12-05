import multiprocessing
import sys

if __name__ == "__main__":
    # Wajib paling awal: proses worker di build PyInstaller (Windows/macOS) berhenti di sini.
    multiprocessing.freeze_support()
    if "--selftest" in sys.argv:
        from src.selftest import run

        sys.exit(run())
    from src.gui import main

    sys.exit(main())
