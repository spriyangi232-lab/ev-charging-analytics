import argparse
import logging
import sys

from evca import pipeline


def main() -> None:
    p = argparse.ArgumentParser(prog="evca", description="EV workplace charging analytics pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the pipeline")
    r.add_argument("--only", nargs="+", choices=list(pipeline.STAGES), help="run only these stages")
    r.add_argument("--refresh", action="store_true", help="re-download raw sources")
    sub.add_parser("check", help="fail if README numbers differ from results/metrics.json")
    args = p.parse_args()
    if args.cmd == "check":
        from evca import readme
        ok = readme.check()
        print("README numbers match metrics.json" if ok else "README numbers are STALE: run `python -m evca run --only report`")
        sys.exit(0 if ok else 1)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        stream=sys.stdout)
    pipeline.run(only=args.only, refresh=args.refresh)


if __name__ == "__main__":
    main()
