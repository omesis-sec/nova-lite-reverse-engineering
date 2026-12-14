import sys

from novalite.ui_instalador.worker import WORKER_FLAG, worker_main

if __name__ == "__main__":
    if sys.argv[1:2] == [WORKER_FLAG]:      # as administrator: writes the firmware, without any window
        sys.exit(worker_main(sys.argv[2:]) if len(sys.argv) in (6, 7) else 64)     # without the target, it refuses
    from novalite.ui_painel.app import main
    sys.exit(main())
