"""One command for the whole project: python run_all.py [--refresh] [--only STAGE ...]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
sys.argv = [sys.argv[0], "run", *sys.argv[1:]]

from evca.__main__ import main  # noqa: E402

main()
