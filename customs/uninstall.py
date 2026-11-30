"""Uninstall helper for Convergent local data and removal instructions."""

import argparse
import sys
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from customs.reset import collect_reset_targets, reset_convergent, _format_size, _path_size_bytes


def uninstall_convergent(
    *,
    yes: bool = False,
    home: Optional[Path] = None,
    repo: Optional[Path] = None,
    temp_dir: Optional[Path] = None,
    input_fn: Callable[[str], str] = input,
    refresh_services: bool = True,
) -> Tuple[List[Path], List[Tuple[Path, str]]]:
    """Remove all Convergent local data and print final repo/dependency removal steps."""
    repo_dir = (repo or Path(__file__).resolve().parent.parent).resolve()
    targets = collect_reset_targets(home=home, repo=repo_dir, temp_dir=temp_dir)

    if targets:
        total_bytes = sum(_path_size_bytes(t.path) for t in targets)
        print("The following Convergent data will be permanently deleted:")
        for target in targets:
            print(f"  - [{target.category}] {target.path}")
        print(f"Total: {len(targets)} item(s), {_format_size(total_bytes)}")

        if not yes:
            try:
                answer = input_fn("\nProceed with uninstalling Convergent local data? [y/N]: ").strip().lower()
            except EOFError:
                answer = ""
            if answer not in ("y", "yes"):
                print("Uninstall cancelled.")
                return [], []

        removed, errors = reset_convergent(
            yes=True,
            home=home,
            repo=repo_dir,
            temp_dir=temp_dir,
            refresh_services=refresh_services,
        )
    else:
        print("No local Convergent cache, shortcuts, or temp data found.")
        removed, errors = [], []

    print("\nNext steps to finish uninstalling Convergent:")
    print("  1. Delete the Convergent folder itself from outside the repository:")
    print(f'     cd .. && rm -rf "{repo_dir}"')
    print("  2. (Optional) Uninstall Python packages installed by Convergent if unused elsewhere:")
    print("     python3 -m pip uninstall -y rich mcp")
    print("  3. System tools (ffmpeg, imagemagick, etc.) were left untouched.")
    return removed, errors


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Uninstall Convergent local data and show final cleanup steps.")
    parser.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt.")
    args = parser.parse_args(argv)

    _, errors = uninstall_convergent(yes=args.yes)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
