import argparse
import json
import subprocess
from pathlib import Path

from .core import changes_to_dict, collect_changes, write_outputs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trs",
        description="Generate release content from Git changes.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    generate = subcommands.add_parser("generate", help="Generate a release kit")
    analyze = subcommands.add_parser("analyze", help="Analyze a Git range without writing files")
    for command in (generate, analyze):
        command.add_argument("--base", default="HEAD~1", help="Base Git revision")
        command.add_argument("--head", default="HEAD", help="Head Git revision")
        command.add_argument("--repo", type=Path, default=Path.cwd(), help="Git repository path")
    generate.add_argument("--language", choices=("zh", "en"), default="zh")
    generate.add_argument("--out", default="dist", help="Output directory")
    generate.add_argument("--version", default="Unreleased", help="Release heading in the changelog")
    analyze.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def _collect(args: argparse.Namespace):
    return collect_changes(args.base, args.head, repo=args.repo)


def main() -> int:
    args = build_parser().parse_args()
    try:
        changes = _collect(args)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
        print(f"Git analysis failed: {detail}")
        return 1

    if args.command == "analyze":
        report = changes_to_dict(changes)
        if args.format == "json":
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(
                f"{report['base']}..{report['head']}: "
                f"{report['files_changed']} files, {len(report['commits'])} commits, "
                f"+{report['insertions']}/-{report['deletions']} lines; "
                f"suggested bump: {report['suggested_bump']}"
            )
            for commit in report["commits"]:
                marker = " [BREAKING]" if commit["breaking"] else ""
                print(f"- {commit['message']}{marker}")
        return 0

    written = write_outputs(changes, Path(args.out), args.language, args.version)
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
