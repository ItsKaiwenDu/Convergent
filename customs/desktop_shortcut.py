"""Interactive manager for Convergent desktop (.command) launcher shortcuts."""

import argparse
import json
import os
import stat
import sys
from pathlib import Path
from typing import Callable, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from customs.console import console, get_char, get_input

LAUNCHERS_FILE = Path.home() / ".convergent_launchers.json"


def _load_tracked_launchers(launchers_file: Path = LAUNCHERS_FILE) -> List[str]:
    if not launchers_file.exists():
        return []
    try:
        data = json.loads(launchers_file.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(item) for item in data]
    except (json.JSONDecodeError, OSError):
        pass
    return []


def _save_tracked_launchers(paths: List[str], launchers_file: Path = LAUNCHERS_FILE) -> None:
    deduped = list(dict.fromkeys(paths))
    if not deduped:
        try:
            if launchers_file.exists():
                launchers_file.unlink()
        except OSError:
            pass
        return
    launchers_file.write_text(json.dumps(deduped, indent=2), encoding="utf-8")


def is_convergent_launcher(path: Path, repo: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size > 4096:
            return False
        content = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return (f'cd "{repo}"' in content or f'cd "{repo.resolve()}"' in content) and "make start" in content


def discover_desktop_shortcuts(
    repo: Path,
    home: Optional[Path] = None,
    launchers_file: Optional[Path] = None,
) -> List[Path]:
    """Find Convergent .command shortcuts on Desktop and tracked custom paths."""
    home_dir = home or Path.home()
    tracker = launchers_file or (home_dir / ".convergent_launchers.json")
    repo_resolved = repo.resolve()

    found: List[Path] = []
    seen = set()

    desktop_dir = home_dir / "Desktop"
    if desktop_dir.is_dir():
        for candidate in sorted(desktop_dir.glob("*.command")):
            if is_convergent_launcher(candidate, repo_resolved):
                key = str(candidate.resolve())
                if key not in seen:
                    seen.add(key)
                    found.append(candidate)

    for raw in _load_tracked_launchers(tracker):
        candidate = Path(raw)
        if candidate.exists() and is_convergent_launcher(candidate, repo_resolved):
            key = str(candidate.resolve())
            if key not in seen:
                seen.add(key)
                found.append(candidate)

    return found


def create_desktop_shortcut(
    repo: Path,
    dest_dir: Path,
    name: str,
    launchers_file: Optional[Path] = None,
) -> Path:
    """Write an executable .command launcher script and track it."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    clean_name = name[:-8] if name.endswith(".command") else name
    dest_path = dest_dir / f"{clean_name}.command"
    repo_resolved = repo.resolve()

    script = f'#!/bin/bash\ncd "{repo_resolved}"\nmake start\n'
    dest_path.write_text(script, encoding="utf-8")
    current_mode = dest_path.stat().st_mode
    dest_path.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    tracker = launchers_file or LAUNCHERS_FILE
    tracked = _load_tracked_launchers(tracker)
    tracked.append(str(dest_path.resolve()))
    _save_tracked_launchers(tracked, tracker)
    return dest_path


def delete_desktop_shortcut(
    shortcut_path: Path,
    launchers_file: Optional[Path] = None,
) -> bool:
    """Delete a .command launcher file and remove it from tracking."""
    resolved_str = str(shortcut_path.resolve()) if shortcut_path.exists() else str(shortcut_path)
    removed = False
    try:
        if shortcut_path.exists():
            shortcut_path.unlink()
            removed = True
    except OSError:
        removed = False

    tracker = launchers_file or LAUNCHERS_FILE
    tracked = _load_tracked_launchers(tracker)
    remaining = [p for p in tracked if p != resolved_str and p != str(shortcut_path)]
    if len(remaining) != len(tracked):
        _save_tracked_launchers(remaining, tracker)
    return removed


def add_shortcut_flow(
    repo: Path,
    home: Optional[Path] = None,
    launchers_file: Optional[Path] = None,
    input_fn: Callable[[str], str] = get_input,
) -> Optional[Path]:
    home_dir = home or Path.home()
    default_dir = home_dir / "Desktop"
    raw_dir = input_fn(f"\nPath (default: ~/Desktop): ").strip()
    dest_dir = Path(os.path.expanduser(raw_dir)) if raw_dir else default_dir

    raw_name = input_fn("Name (default: Convergent): ").strip()
    shortcut_name = raw_name or "Convergent"

    dest_path = create_desktop_shortcut(
        repo=repo,
        dest_dir=dest_dir,
        name=shortcut_name,
        launchers_file=launchers_file or (home_dir / ".convergent_launchers.json"),
    )
    console.print(f"\n[bold green]Done! Created {dest_path}[/bold green]")
    return dest_path


def delete_shortcut_flow(
    repo: Path,
    home: Optional[Path] = None,
    launchers_file: Optional[Path] = None,
    input_fn: Callable[[str], str] = get_input,
) -> Optional[Path]:
    home_dir = home or Path.home()
    tracker = launchers_file or (home_dir / ".convergent_launchers.json")
    shortcuts = discover_desktop_shortcuts(repo=repo, home=home_dir, launchers_file=tracker)

    if not shortcuts:
        console.print("\n[yellow]No Convergent desktop shortcuts found.[/yellow]")
        return None

    console.print("\n[bold yellow]Installed Desktop Shortcuts:[/bold yellow]")
    for idx, path in enumerate(shortcuts, start=1):
        console.print(f" [bold cyan]{idx}.[/bold cyan] {path.stem} [dim]({path})[/dim]")
    console.print(" [bold white]C.[/bold white] Cancel")

    choice = input_fn("\nSelect # to delete (or 'C' to cancel): ").strip()
    if not choice or choice.lower() == "c":
        console.print("[dim]Cancelled.[/dim]")
        return None

    try:
        idx = int(choice) - 1
    except ValueError:
        console.print("[bold red]Invalid selection.[/bold red]")
        return None

    if not (0 <= idx < len(shortcuts)):
        console.print("[bold red]Invalid selection.[/bold red]")
        return None

    target = shortcuts[idx]
    if delete_desktop_shortcut(target, launchers_file=tracker):
        console.print(f"\n[bold green]Deleted desktop shortcut: {target}[/bold green]")
        return target

    console.print(f"\n[bold red]Could not delete {target}[/bold red]")
    return None


def interactive_menu(
    repo: Path,
    home: Optional[Path] = None,
    launchers_file: Optional[Path] = None,
    char_fn: Callable[[str], str] = get_char,
    input_fn: Callable[[str], str] = get_input,
) -> None:
    console.print("\n[bold yellow]Desktop Shortcuts[/bold yellow]")
    console.print(" [bold white]+.[/bold white] Add Desktop Shortcut")
    console.print(" [bold white]-.[/bold white] Delete Desktop Shortcut")
    console.print(" [bold white]Q.[/bold white] Quit")

    choice = char_fn("\nSelect Option: ").strip().lower()
    console.print()
    if choice == "+":
        add_shortcut_flow(repo=repo, home=home, launchers_file=launchers_file, input_fn=input_fn)
    elif choice == "-":
        delete_shortcut_flow(repo=repo, home=home, launchers_file=launchers_file, input_fn=input_fn)
    elif choice == "q" or not choice:
        return
    else:
        console.print("[dim]Invalid choice.[/dim]")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Add or delete Convergent desktop shortcuts.")
    parser.add_argument("--repo", required=True, help="Absolute path to Convergent repository")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    if not (repo / "convergent.py").exists():
        console.print(f"[bold red]Error: convergent.py not found in {repo}[/bold red]")
        return 1

    interactive_menu(repo=repo)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
