"""Point d'entrée des exécutables (interface et ligne de commande : même programme)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from morpheus.__main__ import main
    sys.exit(main() or 0)
