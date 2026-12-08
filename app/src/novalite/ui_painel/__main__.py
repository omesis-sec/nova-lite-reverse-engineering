import sys

from novalite.ui_instalador.worker import WORKER_FLAG, worker_main

if __name__ == "__main__":
    if sys.argv[1:2] == [WORKER_FLAG]:      # as administrator: writes the firmware, without any window
        sys.exit(worker_main(sys.argv[2:]) if len(sys.argv) == 6 else 64)
    from novalite.ui_painel.app import main
    sys.exit(main())
