import argparse
import subprocess
from pathlib import Path

from .core import collect_changes, write_outputs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trs",
        description="Generate release content from Git changes.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    generate = subcommands.add_parser("generate", help="Generate a release kit")
    generate.add_argument("--base", default="HEAD~1", help="Base Git revision")
    generate.add_argument("--head", default="HEAD", help="Head Git revision")
    generate.add_argument("--language", choices=("zh", "en"), default="zh")
    generate.add_argument("--out", default="dist", help="Output directory")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "generate":
        try:
            changes = collect_changes(args.base, args.head)
        except subprocess.CalledProcessError as exc:
            print(f"Git command failed: {exc.stderr.strip() or exc}")
            return 1
        written = write_outputs(changes, Path(args.out), args.language)
        for path in written:
            print(path)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
