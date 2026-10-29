"""PyInstaller entry point for the standalone pullab binary."""
import sys

from pullab.cli import main

sys.exit(main())
