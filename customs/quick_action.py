import argparse
import json
import plistlib
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Callable, List, Optional

# Add parent directory to sys.path to allow importing from customs layer
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from customs.console import console, get_char, get_input

SHORTCUTS_FILE = Path.home() / ".convergent_shortcuts.json"
SERVICES_DIR = Path.home() / "Library" / "Services"

def load_shortcuts():
    if not SHORTCUTS_FILE.exists():
        return {}
    try:
        with open(SHORTCUTS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}

def build_shell_command(convergent_dir: str, shortcut_key: str) -> str:
    escaped_dir = convergent_dir.replace("\\", "\\\\").replace('"', '\\"')
    return (
        f'CONVERGENT_DIR="{escaped_dir}"\n'
        f'SHORTCUT_KEY="{shortcut_key}"\n'
        'TMP="$(mktemp /tmp/convergent-qa-XXXXXX.command)"\n'
        '{\n'
        '  echo "#!/bin/bash"\n'
        '  echo "cd \\"$CONVERGENT_DIR\\" || exit 1"\n'
        '  printf "python3 convergent.py --shortcut %s --path" "$SHORTCUT_KEY"\n'
        '  for f in "$@"; do\n'
        '    printf " %q" "$f"\n'
        '  done\n'
        '  echo\n'
        '} > "$TMP"\n'
        'chmod +x "$TMP"\n'
        'open "$TMP"\n'
    )

def write_workflow(service_path: Path, service_name: str, convergent_dir: str, shortcut_key: str):
    service_path.mkdir(parents=True, exist_ok=True)
    contents = service_path / "Contents"
    contents.mkdir(exist_ok=True)

    info_plist = {
        "NSServices": [
            {
                "NSMenuItem": {"default": service_name},
                "NSMessage": "runWorkflowAsService",
                "NSRequiredContext": {"NSApplicationIdentifier": "com.apple.finder"},
                "NSSendFileTypes": ["public.item", "public.folder"],
            }
        ]
    }
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump(info_plist, f)

    action_uuid = str(uuid.uuid4()).upper()
    input_uuid = str(uuid.uuid4()).upper()
    output_uuid = str(uuid.uuid4()).upper()

    wflow = {
        "AMApplicationBuild": "521.1",
        "AMApplicationVersion": "2.10",
        "AMDocumentVersion": "2",
        "actions": [
            {
                "action": {
                    "AMAccepts": {
                        "Container": "List",
                        "Optional": True,
                        "Types": ["com.apple.cocoa.path"],
                    },
                    "AMActionVersion": "2.0.3",
                    "AMApplication": ["Automator"],
                    "ActionBundlePath": "/System/Library/Automator/Run Shell Script.action",
                    "ActionName": "Run Shell Script",
                    "ActionParameters": {
                        "COMMAND_STRING": build_shell_command(convergent_dir, shortcut_key),
                        "CheckedForUserDefaultShell": True,
                        "inputMethod": 1,
                        "shell": "/bin/bash",
                        "source": "",
                    },
                    "BundleIdentifier": "com.apple.RunShellScript",
                    "CFBundleVersion": "2.0.3",
                    "CanShowSelectedItemsWhenRun": False,
                    "CanShowWhenRun": True,
                    "Category": ["AMCategoryUtilities"],
                    "Class Name": "RunShellScriptAction",
                    "InputUUID": input_uuid,
                    "OutputUUID": output_uuid,
                    "UUID": action_uuid,
                    "UnlockPlugin": False,
                    "arguments": {},
                    "isViewVisible": 1,
                    "location": "309.500000:253.000000",
                    "nibPath": "/System/Library/Automator/Run Shell Script.action/Contents/Resources/English.lproj/main.nib",
                },
                "isViewVisible": 1,
            }
        ],
        "connectors": {},
        "workflowMetaData": {
            "serviceApplicationBundleID": "com.apple.finder",
            "serviceApplicationPath": "/System/Library/CoreServices/Finder.app",
            "serviceInputTypeIdentifier": "com.apple.Automator.fileSystemObject",
            "serviceOutputTypeIdentifier": "com.apple.Automator.nothing",
            "serviceProcessesInput": 0,
            "workflowTypeIdentifier": "com.apple.Automator.servicesMenu",
        },
    }
    with open(contents / "document.wflow", "wb") as f:
        plistlib.dump(wflow, f)

def register_service():
    pbs = Path("/System/Library/CoreServices/pbs")
    if pbs.exists():
        subprocess.run([str(pbs), "-update"], check=False)
    subprocess.run(["killall", "Finder"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def pick_shortcut(shortcuts, key=None, input_fn: Callable[[str], str] = get_input):
    if key:
        key = key.strip().upper()
        if key not in shortcuts:
            console.print(f"[bold red]Error: Shortcut '{key}' not found in {SHORTCUTS_FILE}[/bold red]")
            sys.exit(1)
        return key, shortcuts[key]

    if not shortcuts:
        console.print(
            "[bold red]Error: No saved shortcuts found.[/bold red]\n"
            "Run `make start`, press [bold white]+[/bold white] to create a shortcut, then run `make quick-action` again."
        )
        sys.exit(1)

    console.print("[bold yellow]Saved shortcuts:[/bold yellow]")
    keys = sorted(shortcuts.keys())
    for sym in keys:
        console.print(f"  [[bold cyan]{sym}[/bold cyan]] {shortcuts[sym]['title']}")

    while True:
        choice = input_fn("\n[bold yellow]Shortcut key to bind:[/bold yellow] ").strip().upper()
        if choice in shortcuts:
            return choice, shortcuts[choice]
        console.print(f"[bold red]Invalid key.[/bold red] Choose one of: {', '.join(keys)}")

def is_convergent_workflow(workflow_dir: Path, repo: Optional[Path] = None) -> bool:
    if workflow_dir.name.startswith("Convergent"):
        return True
    wflow_file = workflow_dir / "Contents" / "document.wflow"
    if not wflow_file.is_file():
        return False
    repo_str = str(repo.resolve()) if repo else ""
    try:
        with open(wflow_file, "rb") as f:
            data = plistlib.load(f)
        for action in data.get("actions", []):
            cmd = action.get("action", {}).get("ActionParameters", {}).get("COMMAND_STRING", "")
            if "convergent.py" in cmd or (repo_str and repo_str in cmd):
                return True
    except Exception:
        try:
            text = wflow_file.read_text(encoding="utf-8", errors="ignore")
            return "convergent.py" in text or (bool(repo_str) and repo_str in text)
        except OSError:
            pass
    return False


def discover_quick_actions(services_dir: Path = SERVICES_DIR, repo: Optional[Path] = None) -> List[Path]:
    if not services_dir.is_dir():
        return []
    return [
        wf
        for wf in sorted(services_dir.glob("*.workflow"))
        if wf.is_dir() and is_convergent_workflow(wf, repo=repo)
    ]


def add_quick_action(
    repo: Path,
    key: Optional[str] = None,
    name: Optional[str] = None,
    services_dir: Path = SERVICES_DIR,
    shortcuts_file: Path = SHORTCUTS_FILE,
    input_fn: Callable[[str], str] = get_input,
) -> Optional[Path]:
    if not shortcuts_file.exists():
        shortcuts = {}
    else:
        try:
            with open(shortcuts_file, "r", encoding="utf-8") as f:
                shortcuts = json.load(f)
        except (json.JSONDecodeError, OSError):
            shortcuts = {}

    shortcut_key, shortcut = pick_shortcut(shortcuts, key, input_fn=input_fn)
    service_name = name or f"Convergent: {shortcut['title']}"

    service_path = services_dir / f"{service_name}.workflow"
    if service_path.exists():
        answer = input_fn(f"\n[bold yellow]'{service_name}' already exists. Replace it? (y/n):[/bold yellow] ").lower()
        if answer != "y":
            console.print("[yellow]Cancelled.[/yellow]")
            return None

    write_workflow(service_path, service_name, str(repo), shortcut_key)
    register_service()

    console.print(f"\n[bold green]Successfully installed Quick Action![/bold green]")
    console.print(f"Location: [dim]{service_path}[/dim]")
    console.print(f"Shortcut key: [[bold cyan]{shortcut_key}[/bold cyan]] {shortcut['title']}")
    console.print(f"\n[bold yellow]How to use:[/bold yellow]")
    console.print(f"  In Finder, right-click file(s) or folder(s) → [bold white]{service_name}[/bold white] (or under 'Quick Actions')")
    console.print(f"\n[bold yellow]To remove later:[/bold yellow]")
    console.print("  Run `make quick-action` and choose [bold white]-[/bold white]")
    return service_path


def delete_quick_action(
    services_dir: Path = SERVICES_DIR,
    repo: Optional[Path] = None,
    input_fn: Callable[[str], str] = get_input,
) -> Optional[Path]:
    workflows = discover_quick_actions(services_dir=services_dir, repo=repo)
    if not workflows:
        console.print(f"\n[yellow]No Convergent Quick Actions found in {services_dir}.[/yellow]")
        return None

    console.print("\n[bold yellow]Installed Quick Actions:[/bold yellow]")
    for idx, wf in enumerate(workflows, start=1):
        console.print(f" [bold cyan]{idx}.[/bold cyan] {wf.stem}")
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

    if not (0 <= idx < len(workflows)):
        console.print("[bold red]Invalid selection.[/bold red]")
        return None

    target = workflows[idx]
    try:
        shutil.rmtree(target)
    except OSError as e:
        console.print(f"[bold red]Failed to delete Quick Action '{target.stem}': {e}[/bold red]")
        return None
    register_service()
    console.print(f"\n[bold green]Deleted Quick Action: {target.stem}[/bold green]")
    return target


def interactive_menu(
    repo: Path,
    services_dir: Path = SERVICES_DIR,
    shortcuts_file: Path = SHORTCUTS_FILE,
    char_fn: Callable[[str], str] = get_char,
    input_fn: Callable[[str], str] = get_input,
) -> None:
    console.print("\n[bold yellow]Finder Quick Actions[/bold yellow]")
    console.print(" [bold white]+.[/bold white] Add Quick Action")
    console.print(" [bold white]-.[/bold white] Delete Quick Action")
    console.print(" [bold white]Q.[/bold white] Quit")

    choice = char_fn("\nSelect Option: ").strip().lower()
    console.print()
    if choice == "+":
        add_quick_action(repo=repo, services_dir=services_dir, shortcuts_file=shortcuts_file, input_fn=input_fn)
    elif choice == "-":
        delete_quick_action(services_dir=services_dir, repo=repo, input_fn=input_fn)
    elif choice == "q" or not choice:
        return
    else:
        console.print("[dim]Invalid choice.[/dim]")


def main():
    parser = argparse.ArgumentParser(description="Add or delete Finder Quick Actions for Convergent shortcuts.")
    parser.add_argument("--repo", required=True, help="Absolute path to Convergent repository")
    parser.add_argument("--key", help="Shortcut key symbol (e.g. S). Prompts if omitted.")
    parser.add_argument("--name", help="Quick Action menu label. Defaults to 'Convergent: <shortcut title>'.")
    args = parser.parse_args()

    if sys.platform != "darwin":
        console.print("[bold red]Error: Finder Quick Actions are macOS only.[/bold red]")
        sys.exit(1)

    repo = Path(args.repo).resolve()
    if not (repo / "convergent.py").exists():
        console.print(f"[bold red]Error: convergent.py not found in {repo}[/bold red]")
        sys.exit(1)

    if args.key or args.name:
        add_quick_action(repo=repo, key=args.key, name=args.name)
    else:
        interactive_menu(repo=repo)


if __name__ == "__main__":
    main()
