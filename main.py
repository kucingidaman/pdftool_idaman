import multiprocessing
import sys

if __name__ == "__main__":
    # Wajib paling awal: proses worker di build PyInstaller (Windows/macOS) berhenti di sini.
    multiprocessing.freeze_support()
    if "--selftest" in sys.argv:
        from src.selftest import run

        sys.exit(run())
    if "--guitest" in sys.argv:
        from src.guitest import run as guitest

        i = sys.argv.index("--guitest")
        sys.exit(guitest(sys.argv[i + 1] if len(sys.argv) > i + 1 else "guitest-output"))
    from src.gui import main

    sys.exit(main())
