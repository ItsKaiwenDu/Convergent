import json
import os
import time
from pathlib import Path
from customs.console import get_choice, prompt_destination
from customs.file_process import is_ignored_system_file

SHORTCUTS_FILE = Path.home() / ".convergent_shortcuts.json"
MENU_LABEL_WIDTH = 14
CONVERT_MENU_KEYS = [("3", "2"), ("4", "3"), ("5", "4"), ("6", "5")]
TARGET_KEYS = [
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "!", "@", "#", "$", "%", "^", "&", "*", "(", ")",
    "-", "=", "_", "+", "[", "]", "{", "}", ";", ":",
    ",", ".", "<", ">", "/", "?", "~", "`"
]
COMPRESS_FORMATS = [
    ("1", "7Z"),
    ("2", "RAR"),
    ("3", "TAR.BZ2"),
    ("4", "TAR.GZ"),
    ("5", "TAR.XZ"),
    ("6", "ZIP"),
]

def load_shortcuts():
    if SHORTCUTS_FILE.exists():
        try:
            with open(SHORTCUTS_FILE, 'r') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_shortcuts(shortcuts):
    with open(SHORTCUTS_FILE, 'w') as f:
        json.dump(shortcuts, f, indent=4)

def get_menu_entries(conv):
    entries = [
        {"key": "0", "label": "Combine:", "exts": "docx, gif, mp3, mp4, pdf, pptx, txt", "operation": "combine"},
        {"key": "1", "label": "Split:", "exts": "docx, gif, mp3, mp4, pdf, pptx", "operation": "split"},
        {"key": "2", "label": "Resize:", "exts": "mp4, mov, jpg, png, heic, pdf", "operation": "resize"},
    ]
    for key, cat_id in CONVERT_MENU_KEYS:
        cat = conv.categories[cat_id]
        entries.append({
            "key": key,
            "label": f"{cat['name']}:",
            "exts": ", ".join(cat["extensions"]).lower(),
            "operation": "convert",
            "category_id": cat_id,
        })
    entries.extend([
        {"key": "7", "label": "Compress:", "exts": "7z, rar, tar.(gz/bz2/xz), zip", "operation": "compress"},
        {"key": "8", "label": "Decompress:", "exts": "7z, rar, tar.(gz/bz2/xz), zip", "operation": "decompress"},
        {"key": "9", "label": "OCR:", "exts": "jpg, png, heic, webp, pdf", "operation": "ocr"},
        {"key": "*", "label": "STT:", "exts": "mp3, wav, m4a, flac, mp4, mov", "operation": "stt"},
    ])
    return entries

def get_menu_entry(conv, key):
    for entry in get_menu_entries(conv):
        if entry["key"] == key:
            return entry
    return None

def print_source_menu(console, conv, title):
    console.print(title)
    for entry in get_menu_entries(conv):
        console.print(
            f" [bold cyan]{entry['key']}.[/bold cyan] "
            f"{entry['label'].ljust(MENU_LABEL_WIDTH)} {entry['exts']}",
            highlight=False
        )

ALL_SUPPORTED_EXTENSIONS = {
    # Images
    "arw", "avif", "bmp", "dng", "heic", "heif", "jpg", "png", "svg", "tif", "webp",
    # Videos
    "avi", "gif", "mkv", "mov", "mp4", "webm",
    # Audio
    "aac", "flac", "m4a", "mp3", "ogg", "wav",
    # Documents
    "docx", "htm", "html", "md", "pdf", "pptx", "rtf", "txt",
    # Archives
    "7z", "rar", "tar", "tar.gz", "tgz", "tar.bz2", "tbz2", "tar.xz", "txz", "zip"
}

def inspect_paths(paths):
    """
    Analyzes input paths and returns (has_file, has_dir, extensions).
    Extensions are lowercase without leading dots.
    """
    has_file = False
    has_dir = False
    extensions = set()
    archive_suffixes = [".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz2", ".txz"]

    for p in paths:
        path_obj = Path(os.path.expanduser(p))
        if path_obj.is_file():
            if is_ignored_system_file(path_obj):
                continue
            has_file = True
            name_lower = path_obj.name.lower()
            matched_archive = False
            for a_suf in archive_suffixes:
                if name_lower.endswith(a_suf):
                    extensions.add(a_suf.lstrip("."))
                    matched_archive = True
                    break
            if not matched_archive:
                ext = path_obj.suffix.lower().lstrip(".")
                if ext == "jpeg":
                    ext = "jpg"
                elif ext == "tiff":
                    ext = "tif"
                elif ext == "htm":
                    ext = "html"
                if ext:
                    extensions.add(ext)
        elif path_obj.is_dir():
            has_dir = True
            count = 0
            try:
                for item in path_obj.rglob("*"):
                    if item.is_file() and not is_ignored_system_file(item):
                        name_lower = item.name.lower()
                        matched_archive = False
                        for a_suf in archive_suffixes:
                            if name_lower.endswith(a_suf):
                                extensions.add(a_suf.lstrip("."))
                                matched_archive = True
                                break
                        if not matched_archive:
                            ext = item.suffix.lower().lstrip(".")
                            if ext == "jpeg":
                                ext = "jpg"
                            elif ext == "tiff":
                                ext = "tif"
                            elif ext == "htm":
                                ext = "html"
                            if ext:
                                extensions.add(ext)
                        count += 1
                        if count >= 200:
                            break
            except Exception:
                pass

    return has_file, has_dir, extensions

def get_applicable_menu_entries(conv, paths):
    """
    Filters menu entries based on submitted paths.
    - Split and Decompress are file-only (hidden for folders).
    - Image, Video, Audio, Document, Combine, Resize, OCR, STT match relevant extensions.
    - Compress is available when supported files are present.
    - Re-indexes keys consecutively starting from '0'.
    """
    if not paths:
        return []

    has_file, has_dir, extensions = inspect_paths(paths)
    if not (extensions & ALL_SUPPORTED_EXTENSIONS):
        return []

    all_entries = get_menu_entries(conv)

    combine_exts = {"docx", "gif", "mp3", "mp4", "pdf", "pptx", "txt"}
    split_exts = {"docx", "gif", "mp3", "mp4", "pdf", "pptx"}
    resize_exts = {"mp4", "mov", "jpg", "png", "heic", "pdf"}
    archive_exts = {"7z", "rar", "tar.bz2", "tar.gz", "tar.xz", "zip", "tar", "tgz", "tbz2", "txz"}
    ocr_exts = {"jpg", "png", "heic", "webp", "pdf"}
    stt_exts = {"mp3", "wav", "m4a", "flac", "aac", "ogg", "mp4", "mov", "mkv", "webm", "avi"}

    image_exts = {ext.lower() for ext in conv.categories["2"]["extensions"]}
    video_exts = {ext.lower() for ext in conv.categories["3"]["extensions"]}
    audio_exts = {ext.lower() for ext in conv.categories["4"]["extensions"]}
    doc_exts = {ext.lower() for ext in conv.categories["5"]["extensions"]}

    matched = []
    for entry in all_entries:
        op = entry["operation"]
        is_applicable = False

        if op == "combine":
            if extensions & combine_exts:
                is_applicable = True
        elif op == "split":
            if not has_dir and has_file and (extensions & split_exts):
                is_applicable = True
        elif op == "resize":
            if extensions & resize_exts:
                is_applicable = True
        elif op == "convert":
            cat_id = entry.get("category_id")
            if cat_id == "2" and (extensions & image_exts):
                is_applicable = True
            elif cat_id == "3" and (extensions & video_exts):
                is_applicable = True
            elif cat_id == "4" and (extensions & audio_exts):
                is_applicable = True
            elif cat_id == "5" and (extensions & doc_exts):
                is_applicable = True
        elif op == "compress":
            is_applicable = True
        elif op == "decompress":
            if not has_dir and has_file and (extensions & archive_exts):
                is_applicable = True
        elif op == "ocr":
            if extensions & ocr_exts:
                is_applicable = True
        elif op == "stt":
            if extensions & stt_exts:
                is_applicable = True

        if is_applicable:
            matched.append(entry.copy())

    for idx, item in enumerate(matched):
        item["key"] = str(idx)

    return matched

def get_operation_label(sc, conv):
    operation = sc.get("operation", "convert")
    if operation == "convert":
        return conv.categories[sc["category"]]["name"]
    return operation.title()

def prompt_compress_format(console, get_char):
    console.print("\n[bold yellow]Select target format:[/bold yellow]")
    for key, fmt in COMPRESS_FORMATS:
        console.print(f" [bold cyan]{key}.[/bold cyan] {fmt.lower()}")
    console.print(" [bold white]B[/bold white]. Back")
    fmt_choice = get_char("\nSelect Option: ")
    if fmt_choice.lower() == 'b':
        return None
    for key, fmt in COMPRESS_FORMATS:
        if fmt_choice == key:
            return fmt
    return False

def _prompt_shortcut_identity(console, get_input, get_char):
    sym = get_input("\nInput a single symbol/key for this shortcut (e.g., 'S'): ").strip().upper()
    reserved_keys = [str(i) for i in range(10)] + ['+', '-', '=', 'Q', '*', 'R']
    if sym in reserved_keys:
        console.print(f"\n[bold red][!] '{sym}' is a reserved key. Please choose a letter not in: {' '.join(reserved_keys)}[/bold red]")
        get_char("\nPress any key to continue...")
        return None, None
    title = get_input("Input a label title (e.g., 'Audio -> MP3'): ").strip()
    if not sym or not title:
        return None, None
    return sym, title

def _prompt_fixed_path(console, get_char, get_input, flush_stdin, clean_paths):
    console.print(f"\n[bold yellow]Do you want to fix a file/folder path for this shortcut? (y/n)[/bold yellow]")
    fix_path = get_char("Choice: ")
    fixed_path = ""
    if fix_path.lower() == 'y':
        flush_stdin()
        fixed_paths = clean_paths(get_input("\nEnter path: "))
        fixed_path = " ".join([f'"{p}"' for p in fixed_paths]) if fixed_paths else ""
        flush_stdin()
    return fixed_path

def _collect_convert_options(console, get_char, category_id, target_fmt):
    bitrate = "ask"
    if target_fmt == "MP3":
        console.print("\n[bold yellow]Select Audio Bitrate for MP3:[/bold yellow]")
        console.print(" [bold cyan]1.[/bold cyan] Ask every time")
        console.print(" [bold cyan]2.[/bold cyan] Default")
        console.print(" [bold cyan]3.[/bold cyan] 128k")
        console.print(" [bold cyan]4.[/bold cyan] 192k")
        console.print(" [bold cyan]5.[/bold cyan] 320k")
        bitrate_choice = get_char("\nSelect Option: ")
        if bitrate_choice == '1':
            bitrate = "ask"
        elif bitrate_choice == '2':
            bitrate = "default"
        elif bitrate_choice == '3':
            bitrate = "128k"
        elif bitrate_choice == '4':
            bitrate = "192k"
        elif bitrate_choice == '5':
            bitrate = "320k"
        else:
            console.print("\n [dim]Invalid choice. Defaulting to 'Ask every time'[/dim]")
            bitrate = "ask"
            time.sleep(0.5)
        console.print()

    strip_metadata = "ask"
    if category_id == "2":
        console.print("\n[bold yellow]Select Metadata Stripping for Images:[/bold yellow]")
        console.print(" [bold cyan]1.[/bold cyan] Ask every time")
        console.print(" [bold cyan]2.[/bold cyan] Always strip")
        console.print(" [bold cyan]3.[/bold cyan] Never strip")
        strip_choice = get_char("\nSelect Option: ")
        if strip_choice == '1':
            strip_metadata = "ask"
        elif strip_choice == '2':
            strip_metadata = True
        elif strip_choice == '3':
            strip_metadata = False
        else:
            console.print("\n [dim]Invalid choice. Defaulting to 'Ask every time'[/dim]")
            strip_metadata = "ask"
            time.sleep(0.5)
        console.print()

    return bitrate, strip_metadata

def _build_shortcut_data(entry, target_fmt=None, fixed_path="", bitrate="ask", strip_metadata="ask",
                         combine_type="auto", password=None, output_name="", output_dir="", model="base"):
    sc_data = {
        "title": "",
        "operation": entry["operation"],
        "fixed_path": fixed_path,
    }
    if entry["operation"] == "convert":
        sc_data["category"] = entry["category_id"]
        sc_data["target_fmt"] = target_fmt
        if target_fmt == "MP3":
            sc_data["bitrate"] = bitrate
        if entry["category_id"] == "2":
            sc_data["strip_metadata"] = strip_metadata
    elif entry["operation"] == "combine":
        sc_data["combine_type"] = combine_type
    elif entry["operation"] == "compress":
        sc_data["target_fmt"] = target_fmt
        sc_data["password"] = password
        sc_data["output_name"] = output_name
    elif entry["operation"] == "decompress":
        sc_data["output_dir"] = output_dir
    elif entry["operation"] == "ocr":
        sc_data["target_fmt"] = target_fmt or "TXT"
    elif entry["operation"] == "stt":
        sc_data["target_fmt"] = target_fmt or "TXT"
        sc_data["model"] = model or "base"
    return sc_data

def add_shortcut(shortcuts, conv, console, get_char, get_input, flush_stdin, clean_paths):
    while True:
        console.print()
        console.print("\n\n[bold yellow]Add New Shortcut[/bold yellow]")
        print_source_menu(console, conv, "Select source category:")
        console.print(" [bold white]C[/bold white]. Cancel")
        cat_choice = get_char("\nSelect Option: ")

        if cat_choice.lower() == 'c':
            return

        entry = get_menu_entry(conv, cat_choice)
        if not entry:
            console.print(" [dim]Invalid choice[/dim]")
            time.sleep(0.5)
            continue

        console.print()
        target_fmt = None
        combine_type = "auto"
        password = None
        output_name = ""
        output_dir = ""
        bitrate = "ask"
        strip_metadata = "ask"

        if entry["operation"] == "convert":
            category = conv.categories[entry["category_id"]]
            source_fmts = category["extensions"]
            available_targets = set()
            for fmt in source_fmts:
                available_targets.update(conv.formats.get(fmt, []))
            sorted_targets = sorted(list(available_targets))

            console.print(f"\n[bold yellow]Convert to:[/bold yellow]")
            key_to_fmt = {}
            for i, fmt in enumerate(sorted_targets):
                key = TARGET_KEYS[i] if i < len(TARGET_KEYS) else str(i)
                key_to_fmt[key] = fmt
                console.print(f" [bold cyan]{key}[/bold cyan]. {fmt.lower()}")
            console.print(" [bold white]B[/bold white]. Back")

            target_choice = get_choice("\nPick target #: ", choices=key_to_fmt)
            if target_choice.lower() == 'b':
                continue

            target_fmt = key_to_fmt.get(target_choice)
            if not target_fmt:
                console.print(" [dim]Invalid choice[/dim]")
                time.sleep(0.5)
                continue

            console.print()
            bitrate, strip_metadata = _collect_convert_options(console, get_char, entry["category_id"], target_fmt)

        elif entry["operation"] == "combine":
            console.print("\n[bold yellow]When multiple file types are present:[/bold yellow]")
            console.print(" [bold cyan]1.[/bold cyan] Auto-detect (ask if mixed)")
            console.print(" [bold cyan]2.[/bold cyan] Always combine PDFs")
            console.print(" [bold cyan]3.[/bold cyan] Always combine MP4s")
            console.print(" [bold cyan]4.[/bold cyan] Always combine MP3s")
            console.print(" [bold cyan]5.[/bold cyan] Always combine GIFs")
            console.print(" [bold cyan]6.[/bold cyan] Always combine DOCX files")
            console.print(" [bold cyan]7.[/bold cyan] Always combine PPTX files")
            console.print(" [bold cyan]8.[/bold cyan] Always combine TXT files")
            console.print(" [bold white]B[/bold white]. Back")
            combine_choice = get_char("\nSelect Option: ")
            if combine_choice.lower() == 'b':
                continue
            if combine_choice == '2':
                combine_type = "pdf"
            elif combine_choice == '3':
                combine_type = "mp4"
            elif combine_choice == '4':
                combine_type = "mp3"
            elif combine_choice == '5':
                combine_type = "gif"
            elif combine_choice == '6':
                combine_type = "docx"
            elif combine_choice == '7':
                combine_type = "pptx"
            elif combine_choice == '8':
                combine_type = "txt"
            elif combine_choice == '1':
                combine_type = "auto"
            else:
                console.print(" [dim]Invalid choice[/dim]")
                time.sleep(0.5)
                continue

            if combine_type == "pdf":
                console.print(f"\n[bold yellow]Add password protection? (y/n):[/bold yellow]", end=" ")
                pw_choice = get_char().strip().lower()
                console.print()
                if pw_choice == 'y':
                    while True:
                        password = get_input("Enter password: ").strip()
                        if password:
                            break
                        console.print("[dim]Password cannot be empty.[/dim]")
                flush_stdin()

        elif entry["operation"] == "compress":
            target_fmt = prompt_compress_format(console, get_char)
            if target_fmt is None:
                continue
            if target_fmt is False:
                console.print(" [dim]Invalid choice[/dim]")
                time.sleep(0.5)
                continue

            console.print()
            if target_fmt in ["ZIP", "7Z", "RAR"]:
                console.print(f"\n[bold yellow]Add password protection? (y/n):[/bold yellow]", end=" ")
                pwd_yn = get_char("")
                if pwd_yn.lower() == 'y':
                    password = get_input("\nEnter password: ")

            output_name = get_input(f"\nEnter default archive name (blank for compressed.{target_fmt.lower()}): ").strip()

        elif entry["operation"] == "decompress":
            console.print(f"\n[bold yellow]Fix an output directory for this shortcut? (y/n)[/bold yellow]")
            fix_out = get_char("Choice: ")
            if fix_out.lower() == 'y':
                flush_stdin()
                out_dirs = clean_paths(get_input("\nEnter output directory: "))
                output_dir = out_dirs[0] if out_dirs else ""
                flush_stdin()

        elif entry["operation"] == "ocr":
            console.print("\n[bold yellow]Select target format for OCR text:[/bold yellow]")
            console.print(" [bold cyan]1.[/bold cyan] txt")
            console.print(" [bold cyan]2.[/bold cyan] md")
            console.print(" [bold cyan]3.[/bold cyan] docx")
            console.print(" [bold cyan]4.[/bold cyan] pdf")
            console.print(" [bold white]B[/bold white]. Back")
            ocr_choice = get_char("\nSelect Option: ")
            if ocr_choice.lower() == 'b':
                continue
            if ocr_choice not in ('1', '2', '3', '4'):
                console.print(" [dim]Invalid choice[/dim]")
                time.sleep(0.5)
                continue
            target_fmt = "TXT" if ocr_choice == '1' else "MD" if ocr_choice == '2' else "DOCX" if ocr_choice == '3' else "PDF"

        elif entry["operation"] == "stt":
            stt_step = 1
            stt_aborted = False
            while True:
                if stt_step == 1:
                    console.print("\n[bold yellow]Select target format for Speech-to-Text:[/bold yellow]")
                    console.print(" [bold cyan]1.[/bold cyan] txt")
                    console.print(" [bold cyan]2.[/bold cyan] srt")
                    console.print(" [bold cyan]3.[/bold cyan] vtt")
                    console.print(" [bold cyan]4.[/bold cyan] md")
                    console.print(" [bold white]B[/bold white]. Back")
                    stt_choice = get_char("\nSelect Option: ")
                    if stt_choice.lower() == 'b':
                        stt_aborted = True
                        break
                    if stt_choice not in ('1', '2', '3', '4'):
                        console.print(" [dim]Invalid choice[/dim]")
                        time.sleep(0.5)
                        continue
                    target_fmt = "TXT" if stt_choice == '1' else "SRT" if stt_choice == '2' else "VTT" if stt_choice == '3' else "MD"
                    stt_step = 2
                elif stt_step == 2:
                    console.print("\n[bold yellow]Select STT model size:[/bold yellow]")
                    console.print(" [bold cyan]1.[/bold cyan] base (~142MB, daily use)")
                    console.print(" [bold cyan]2.[/bold cyan] tiny (~75MB, fastest speed)")
                    console.print(" [bold cyan]3.[/bold cyan] small (~466MB, better accuracy)")
                    console.print(" [bold cyan]4.[/bold cyan] turbo (~1.5GB, best accuracy)")
                    console.print(" [bold white]B[/bold white]. Back")
                    m_choice = get_char("\nSelect Option: ")
                    if m_choice.lower() == 'b':
                        stt_step = 1
                        continue
                    if m_choice not in ('1', '2', '3', '4'):
                        console.print(" [dim]Invalid choice[/dim]")
                        time.sleep(0.5)
                        continue
                    model = "tiny" if m_choice == '2' else "small" if m_choice == '3' else "turbo" if m_choice == '4' else "base"
                    break
            if stt_aborted:
                continue

        break

    fixed_path = _prompt_fixed_path(console, get_char, get_input, flush_stdin, clean_paths)
    flush_stdin()
    sym, title = _prompt_shortcut_identity(console, get_input, get_char)
    if not sym:
        return

    sc_data = _build_shortcut_data(
        entry,
        target_fmt=target_fmt,
        fixed_path=fixed_path,
        bitrate=bitrate,
        strip_metadata=strip_metadata,
        combine_type=combine_type,
        password=password,
        output_name=output_name,
        output_dir=output_dir,
        model=model if entry["operation"] == "stt" else "base",
    )
    sc_data["title"] = title
    shortcuts[sym] = sc_data
    save_shortcuts(shortcuts)
    console.print(f"\n[bold green]Shortcut '{sym}' added successfully![/bold green]")
    get_char("\nPress any key to continue...")

def remove_shortcut(shortcuts, console, get_input, get_char):
    console.print()
    console.print("\n\n[bold yellow]Remove Shortcut[/bold yellow]")
    console.print("Existing shortcuts:")
    for sym, sc in shortcuts.items():
        console.print(f" [bold cyan]{sym}.[/bold cyan] {sc['title']}")
    console.print(" [bold white]C[/bold white]. Cancel")

    sym_to_remove = get_input("\nEnter symbol to remove (or 'C' to cancel): ").strip().upper()

    if sym_to_remove == 'C' or not sym_to_remove:
        return

    if sym_to_remove in shortcuts:
        title = shortcuts[sym_to_remove]['title']
        del shortcuts[sym_to_remove]
        save_shortcuts(shortcuts)
        console.print(f"\n[bold green]Shortcut '{sym_to_remove}' ({title}) removed successfully![/bold green]")
        get_char("\nPress any key to continue...")
    else:
        console.print(f"\n[bold red]Shortcut '{sym_to_remove}' not found.[/bold red]")
        get_char("\nPress any key to continue...")

def edit_shortcut(shortcuts, conv, console, get_char, get_input, clean_paths):
    console.print()
    console.print("\n\n[bold yellow]Edit Shortcut[/bold yellow]")
    console.print("Existing shortcuts:")
    for sym, sc in shortcuts.items():
        console.print(f" [bold cyan]{sym}.[/bold cyan] {sc['title']}")
    console.print(" [bold white]C[/bold white]. Cancel")

    sym_to_edit = get_input("\nEnter symbol to edit (or 'C' to cancel): ").strip().upper()

    if sym_to_edit == 'C' or not sym_to_edit:
        return

    if sym_to_edit not in shortcuts:
        console.print(f"\n[bold red]Shortcut '{sym_to_edit}' not found.[/bold red]")
        get_char("\nPress any key to continue...")
        return

    old_sc = shortcuts[sym_to_edit]

    console.print(f"\n[bold yellow]1. Operation[/bold yellow] (Current: {get_operation_label(old_sc, conv)})")
    print_source_menu(console, conv, "Select new operation:")
    console.print(" [bold white]Enter[/bold white]. Keep Current")

    op_choice = get_input("Pick a # (or Enter): ").strip()
    new_entry = None
    if op_choice:
        new_entry = get_menu_entry(conv, op_choice)
        if not new_entry:
            console.print(" [dim]Invalid choice. Keeping current operation.[/dim]")
            time.sleep(0.5)

    if new_entry:
        operation = new_entry["operation"]
        new_cat_key = new_entry.get("category_id")
        new_target_fmt = old_sc.get("target_fmt")
        new_bitrate = old_sc.get("bitrate", "ask")
        new_strip_metadata = old_sc.get("strip_metadata", "ask")
        new_combine_type = old_sc.get("combine_type", "auto")
        new_password = old_sc.get("password")
        new_output_name = old_sc.get("output_name", "")
        new_output_dir = old_sc.get("output_dir", "")

        if operation == "convert":
            category = conv.categories[new_cat_key]
            source_fmts = category["extensions"]
            available_targets = set()
            for fmt in source_fmts:
                available_targets.update(conv.formats.get(fmt, []))
            sorted_targets = sorted(list(available_targets))

            console.print(f"\n[bold yellow]Convert to:[/bold yellow]")
            key_to_fmt = {}
            for i, fmt in enumerate(sorted_targets):
                key = TARGET_KEYS[i] if i < len(TARGET_KEYS) else str(i)
                key_to_fmt[key] = fmt
                console.print(f" [bold cyan]{key}[/bold cyan]. {fmt.lower()}")
            console.print(" [bold white]Enter[/bold white]. Keep Current")

            target_choice = get_input("Pick target # (or Enter): ")
            if target_choice:
                if target_choice in key_to_fmt:
                    new_target_fmt = key_to_fmt[target_choice]
                else:
                    try:
                        to_idx = int(target_choice)
                        if 0 <= to_idx < len(sorted_targets):
                            new_target_fmt = sorted_targets[to_idx]
                    except ValueError:
                        pass
        elif operation == "combine":
            console.print("\n[bold yellow]Combine type:[/bold yellow]")
            console.print(" [bold cyan]1.[/bold cyan] Auto-detect")
            console.print(" [bold cyan]2.[/bold cyan] Always PDF")
            console.print(" [bold cyan]3.[/bold cyan] Always MP4")
            console.print(" [bold cyan]4.[/bold cyan] Always MP3")
            console.print(" [bold cyan]5.[/bold cyan] Always GIF")
            console.print(" [bold cyan]6.[/bold cyan] Always DOCX")
            console.print(" [bold cyan]7.[/bold cyan] Always PPTX")
            console.print(" [bold cyan]8.[/bold cyan] Always TXT")
            console.print(" [bold white]Enter[/bold white]. Keep Current")
            combine_choice = get_input("Pick a # (or Enter): ")
            if combine_choice == '2':
                new_combine_type = "pdf"
            elif combine_choice == '3':
                new_combine_type = "mp4"
            elif combine_choice == '4':
                new_combine_type = "mp3"
            elif combine_choice == '5':
                new_combine_type = "gif"
            elif combine_choice == '6':
                new_combine_type = "docx"
            elif combine_choice == '7':
                new_combine_type = "pptx"
            elif combine_choice == '8':
                new_combine_type = "txt"
            elif combine_choice == '1':
                new_combine_type = "auto"
        elif operation == "compress":
            console.print("\n[bold yellow]Archive format[/bold yellow]")
            target_fmt = prompt_compress_format(console, get_char)
            if target_fmt and target_fmt is not False:
                new_target_fmt = target_fmt
        elif operation == "decompress":
            console.print(f"\n[bold yellow]Fixed output directory[/bold yellow] (Current: {'[None]' if not new_output_dir else new_output_dir})")
            console.print(" [bold white]Enter[/bold white]. Keep Current")
            console.print(" [bold white]N[/bold white]. No fixed directory")
            out_input = get_input("Enter output directory (or Enter/N): ")
            if out_input.upper() == 'N':
                new_output_dir = ""
            elif out_input:
                out_dirs = clean_paths(out_input)
                new_output_dir = out_dirs[0] if out_dirs else ""
        elif operation == "ocr":
            console.print("\n[bold yellow]Target text format for OCR:[/bold yellow]")
            console.print(" [bold cyan]1.[/bold cyan] txt\n [bold cyan]2.[/bold cyan] md\n [bold cyan]3.[/bold cyan] docx\n [bold cyan]4.[/bold cyan] pdf")
            ocr_choice = get_char("\nSelect Option: ")
            new_target_fmt = "TXT" if ocr_choice == '1' else "MD" if ocr_choice == '2' else "DOCX" if ocr_choice == '3' else "PDF" if ocr_choice == '4' else "TXT"
        elif operation == "stt":
            console.print("\n[bold yellow]Target format for STT:[/bold yellow]")
            console.print(" [bold cyan]1.[/bold cyan] txt\n [bold cyan]2.[/bold cyan] srt\n [bold cyan]3.[/bold cyan] vtt\n [bold cyan]4.[/bold cyan] md")
            stt_choice = get_char("\nSelect Option: ")
            new_target_fmt = "TXT" if stt_choice == '1' else "SRT" if stt_choice == '2' else "VTT" if stt_choice == '3' else "MD" if stt_choice == '4' else "TXT"

            console.print("\n[bold yellow]Select STT model size:[/bold yellow]")
            console.print(" [bold cyan]1.[/bold cyan] base (~142MB, daily use)")
            console.print(" [bold cyan]2.[/bold cyan] tiny (~75MB, fastest speed)")
            console.print(" [bold cyan]3.[/bold cyan] small (~466MB, better accuracy)")
            console.print(" [bold cyan]4.[/bold cyan] turbo (~1.5GB, best accuracy)")
            m_choice = get_char("\nSelect Option: ")
            new_model = "tiny" if m_choice == '2' else "small" if m_choice == '3' else "turbo" if m_choice == '4' else "base"

        sc_data = _build_shortcut_data(
            new_entry,
            target_fmt=new_target_fmt,
            fixed_path=old_sc.get("fixed_path", ""),
            bitrate=new_bitrate,
            strip_metadata=new_strip_metadata,
            combine_type=new_combine_type,
            password=new_password,
            output_name=new_output_name,
            output_dir=new_output_dir,
            model=new_model if operation == "stt" else old_sc.get("model", "base"),
        )
    else:
        operation = old_sc.get("operation", "convert")
        sc_data = dict(old_sc)
        sc_data["operation"] = operation

        if operation == "convert":
            console.print(f"\n[bold yellow]2. Target Format[/bold yellow] (Current: {old_sc['target_fmt'].lower()})")
            category = conv.categories[old_sc['category']]
            source_fmts = category["extensions"]
            available_targets = set()
            for fmt in source_fmts:
                available_targets.update(conv.formats.get(fmt, []))
            sorted_targets = sorted(list(available_targets))
            key_to_fmt = {}
            for i, fmt in enumerate(sorted_targets):
                key = TARGET_KEYS[i] if i < len(TARGET_KEYS) else str(i)
                key_to_fmt[key] = fmt
                console.print(f" [bold cyan]{key}[/bold cyan]. {fmt.lower()}")
            console.print(" [bold white]Enter[/bold white]. Keep Current")

            target_choice = get_input("Pick target # (or Enter): ")
            if target_choice:
                if target_choice in key_to_fmt:
                    sc_data["target_fmt"] = key_to_fmt[target_choice]
                else:
                    try:
                        to_idx = int(target_choice)
                        if 0 <= to_idx < len(sorted_targets):
                            sc_data["target_fmt"] = sorted_targets[to_idx]
                    except ValueError:
                        pass

            new_target_fmt = sc_data["target_fmt"]
            if new_target_fmt == "MP3":
                current_bitrate_str = {
                    "ask": "Ask every time",
                    "default": "Default",
                    "128k": "128k",
                    "192k": "192k",
                    "320k": "320k"
                }.get(sc_data.get("bitrate", "ask"), "Ask every time")
                console.print(f"\n[bold yellow]2b. Audio Bitrate[/bold yellow] (Current: {current_bitrate_str})")
                console.print(" [bold cyan]1.[/bold cyan] Ask every time")
                console.print(" [bold cyan]2.[/bold cyan] Default")
                console.print(" [bold cyan]3.[/bold cyan] 128k")
                console.print(" [bold cyan]4.[/bold cyan] 192k")
                console.print(" [bold cyan]5.[/bold cyan] 320k")
                console.print(" [bold white]Enter[/bold white]. Keep Current")
                bitrate_choice = get_input("Pick bitrate # (or Enter): ")
                if bitrate_choice == '1':
                    sc_data["bitrate"] = "ask"
                elif bitrate_choice == '2':
                    sc_data["bitrate"] = "default"
                elif bitrate_choice == '3':
                    sc_data["bitrate"] = "128k"
                elif bitrate_choice == '4':
                    sc_data["bitrate"] = "192k"
                elif bitrate_choice == '5':
                    sc_data["bitrate"] = "320k"

            if sc_data.get("category") == "2":
                current_strip_str = {
                    "ask": "Ask every time",
                    True: "Always strip",
                    False: "Never strip"
                }.get(sc_data.get("strip_metadata", "ask"), "Ask every time")
                console.print(f"\n[bold yellow]2c. Metadata Stripping[/bold yellow] (Current: {current_strip_str})")
                console.print(" [bold cyan]1.[/bold cyan] Ask every time")
                console.print(" [bold cyan]2.[/bold cyan] Always strip")
                console.print(" [bold cyan]3.[/bold cyan] Never strip")
                console.print(" [bold white]Enter[/bold white]. Keep Current")
                strip_choice = get_input("Pick choice # (or Enter): ")
                if strip_choice == '1':
                    sc_data["strip_metadata"] = "ask"
                elif strip_choice == '2':
                    sc_data["strip_metadata"] = True
                elif strip_choice == '3':
                    sc_data["strip_metadata"] = False

        elif operation == "ocr":
            current_target = old_sc.get("target_fmt", "TXT").lower()
            console.print(f"\n[bold yellow]2. Target Format for OCR[/bold yellow] (Current: {current_target})")
            console.print(" [bold cyan]1.[/bold cyan] txt\n [bold cyan]2.[/bold cyan] md\n [bold cyan]3.[/bold cyan] docx\n [bold cyan]4.[/bold cyan] pdf\n [bold white]Enter[/bold white]. Keep Current")
            ocr_choice = get_input("Pick target # (or Enter): ")
            if ocr_choice == '1':
                sc_data["target_fmt"] = "TXT"
            elif ocr_choice == '2':
                sc_data["target_fmt"] = "MD"
            elif ocr_choice == '3':
                sc_data["target_fmt"] = "DOCX"
            elif ocr_choice == '4':
                sc_data["target_fmt"] = "PDF"

        elif operation == "stt":
            current_target = old_sc.get("target_fmt", "TXT").lower()
            console.print(f"\n[bold yellow]2. Target Format for STT[/bold yellow] (Current: {current_target})")
            console.print(" [bold cyan]1.[/bold cyan] txt\n [bold cyan]2.[/bold cyan] srt\n [bold cyan]3.[/bold cyan] vtt\n [bold cyan]4.[/bold cyan] md\n [bold white]Enter[/bold white]. Keep Current")
            stt_choice = get_input("Pick target # (or Enter): ")
            if stt_choice == '1':
                sc_data["target_fmt"] = "TXT"
            elif stt_choice == '2':
                sc_data["target_fmt"] = "SRT"
            elif stt_choice == '3':
                sc_data["target_fmt"] = "VTT"
            elif stt_choice == '4':
                sc_data["target_fmt"] = "MD"

            model_labels = {
                "base": "Standard (~142MB)",
                "standard": "Standard (~142MB)",
                "tiny": "Mini (~75MB)",
                "mini": "Mini (~75MB)",
                "small": "Medium (~466MB)",
                "medium": "Medium (~466MB)",
                "turbo": "Large (~1.5GB)",
                "large": "Large (~1.5GB)",
                "large-v3-turbo": "Large (~1.5GB)",
            }
            current_model_label = model_labels.get(old_sc.get("model", "base"), "Standard (~142MB)")
            console.print(f"\n[bold yellow]2b. STT Model Size[/bold yellow] (Current: {current_model_label})")
            console.print(" [bold cyan]1.[/bold cyan] Standard (~142MB)")
            console.print(" [bold cyan]2.[/bold cyan] Mini (~75MB)")
            console.print(" [bold cyan]3.[/bold cyan] Medium (~466MB)")
            console.print(" [bold cyan]4.[/bold cyan] Large (~1.5GB)")
            console.print(" [bold white]Enter[/bold white]. Keep Current")
            m_choice = get_input("Pick model # (or Enter): ")
            if m_choice == '1':
                sc_data["model"] = "base"
            elif m_choice == '2':
                sc_data["model"] = "tiny"
            elif m_choice == '3':
                sc_data["model"] = "small"
            elif m_choice == '4':
                sc_data["model"] = "turbo"

    current_path = sc_data.get("fixed_path", old_sc.get("fixed_path", ""))
    console.print(f"\n[bold yellow]3. Fixed Path[/bold yellow] (Current: {'[None]' if not current_path else current_path})")
    console.print(" [bold white]Enter[/bold white]. Keep Current")
    console.print(" [bold white]N[/bold white]. No fixed path (ask every time)")
    new_path_input = get_input("Enter new path (or Enter/N): ")

    if new_path_input.upper() == 'N':
        sc_data["fixed_path"] = ""
    elif new_path_input:
        fixed_paths = clean_paths(new_path_input)
        sc_data["fixed_path"] = " ".join([f'"{p}"' for p in fixed_paths]) if fixed_paths else ""
    else:
        sc_data["fixed_path"] = current_path

    console.print(f"\n[bold yellow]4. Shortcut Key[/bold yellow] (Current: {sym_to_edit})")
    console.print(" [bold white]Enter[/bold white]. Keep Current")
    new_sym = get_input("Enter new single symbol/key (or Enter): ").strip().upper()
    if not new_sym:
        new_sym = sym_to_edit

    reserved_keys = [str(i) for i in range(10)] + ['+', '-', '=', 'Q', '*', 'R']
    if new_sym != sym_to_edit and (new_sym in reserved_keys or new_sym in shortcuts):
        error_msg = f"'{new_sym}' is reserved" if new_sym in reserved_keys else f"'{new_sym}' already exists"
        console.print(f"\n[bold red][!] {error_msg}. Keeping old symbol '{sym_to_edit}'.[/bold red]")
        new_sym = sym_to_edit

    console.print(f"\n[bold yellow]5. Label Title[/bold yellow] (Current: {old_sc['title']})")
    console.print(" [bold white]Enter[/bold white]. Keep Current")
    new_title = get_input("Enter new label title (or Enter): ").strip()
    if not new_title:
        new_title = old_sc['title']
    sc_data["title"] = new_title

    if new_sym != sym_to_edit:
        del shortcuts[sym_to_edit]

    shortcuts[new_sym] = sc_data
    save_shortcuts(shortcuts)
    console.print(f"\n[bold green]Shortcut '{new_sym}' updated successfully![/bold green]")
    get_char("\nPress any key to continue...")

def resolve_shortcut_options(sc, interactive, prompt_fps, prompt_bitrate, prompt_strip_metadata, cli_bitrate=None, cli_strip_metadata=False):
    """Resolve per-run options from a saved shortcut config."""
    if sc.get("operation", "convert") != "convert":
        return {"fps": None, "bitrate": None, "strip_metadata": cli_strip_metadata}

    target_fmt = sc["target_fmt"]
    need_fps = target_fmt == "GIF" and interactive
    need_bitrate = target_fmt == "MP3" and interactive and sc.get("bitrate", "ask") == "ask"
    need_strip = sc.get("category") == "2" and interactive and sc.get("strip_metadata", "ask") == "ask"

    fps = None
    bitrate = None
    if target_fmt == "MP3":
        preselected = sc.get("bitrate", "ask")
        if not interactive or preselected != "ask":
            if preselected not in ("ask", "default"):
                bitrate = preselected
            elif cli_bitrate:
                bitrate = cli_bitrate

    strip_metadata = cli_strip_metadata
    if sc.get("category") == "2":
        preselected = sc.get("strip_metadata", "ask")
        if not interactive or preselected != "ask":
            if preselected != "ask":
                strip_metadata = preselected

    steps = []
    if need_fps:
        steps.append("fps")
    if need_bitrate:
        steps.append("bitrate")
    if need_strip:
        steps.append("strip")

    if not steps:
        return {"fps": fps, "bitrate": bitrate, "strip_metadata": strip_metadata}

    step_idx = 0
    while 0 <= step_idx < len(steps):
        curr = steps[step_idx]
        if curr == "fps":
            status, val = prompt_fps()
            if status == "back":
                step_idx -= 1
                continue
            if status == "invalid":
                continue
            fps = val
            step_idx += 1
        elif curr == "bitrate":
            status, val = prompt_bitrate()
            if status == "back":
                step_idx -= 1
                continue
            if status == "invalid":
                continue
            bitrate = val
            step_idx += 1
        elif curr == "strip":
            status, val = prompt_strip_metadata()
            if status == "back":
                step_idx -= 1
                continue
            if status == "invalid":
                continue
            strip_metadata = val
            step_idx += 1

    if step_idx < 0:
        return None

    return {"fps": fps, "bitrate": bitrate, "strip_metadata": strip_metadata}

def _resolve_shortcut_paths(sc, paths, interactive, console, get_input, flush_stdin, clean_paths):
    if paths is None:
        path = sc.get("fixed_path", "")
        if not path:
            if not interactive:
                console.print("[bold red]Error: Shortcut has no fixed path. Provide --path or select files in Finder.[/bold red]")
                return None
            op = sc.get("operation", "convert")
            action_map = {
                "combine": ("combine", True),
                "split": ("split", False),
                "resize": ("resize", True),
                "compress": ("compress", True),
                "decompress": ("decompress", False),
                "ocr": ("OCR", True),
                "stt": ("transcribe (STT)", True),
                "convert": ("convert", True),
            }
            action, allow_folders = action_map.get(op, (op, True))
            target_type = "file or folder" if allow_folders else "file"
            console.print(f"\n[bold yellow]Enter {target_type} path(s) to {action}:[/bold yellow]")
            console.print("[dim](Tip: You can either paste or drag and drop here)[/dim]")
            flush_stdin()
            paths = clean_paths(get_input("Path: "))
            flush_stdin()
        else:
            paths = clean_paths(path)
    else:
        paths = clean_paths(paths)

    if not paths:
        return None
    return paths

def _run_combine_shortcut(conv, sc, paths, console, get_char, get_input, prompt_move_files, interactive=True):
    pdf_files = []
    mp4_files = []
    mp3_files = []
    gif_files = []
    docx_files = []
    pptx_files = []
    txt_files = []
    for p in paths:
        path_obj = Path(os.path.expanduser(p))
        if path_obj.is_file():
            if is_ignored_system_file(path_obj):
                continue
            suffix = path_obj.suffix.lower()
            if suffix == ".pdf":
                pdf_files.append(path_obj)
            elif suffix == ".mp4":
                mp4_files.append(path_obj)
            elif suffix == ".mp3":
                mp3_files.append(path_obj)
            elif suffix == ".gif":
                gif_files.append(path_obj)
            elif suffix == ".docx":
                docx_files.append(path_obj)
            elif suffix == ".pptx":
                pptx_files.append(path_obj)
            elif suffix == ".txt":
                txt_files.append(path_obj)
        elif path_obj.is_dir():
            pdf_files.extend([f for f in path_obj.iterdir() if f.is_file() and not is_ignored_system_file(f) and f.suffix.lower() == ".pdf"])
            mp4_files.extend([f for f in path_obj.iterdir() if f.is_file() and not is_ignored_system_file(f) and f.suffix.lower() == ".mp4"])
            mp3_files.extend([f for f in path_obj.iterdir() if f.is_file() and not is_ignored_system_file(f) and f.suffix.lower() == ".mp3"])
            gif_files.extend([f for f in path_obj.iterdir() if f.is_file() and not is_ignored_system_file(f) and f.suffix.lower() == ".gif"])
            docx_files.extend([f for f in path_obj.iterdir() if f.is_file() and not is_ignored_system_file(f) and f.suffix.lower() == ".docx"])
            pptx_files.extend([f for f in path_obj.iterdir() if f.is_file() and not is_ignored_system_file(f) and f.suffix.lower() == ".pptx"])
            txt_files.extend([f for f in path_obj.iterdir() if f.is_file() and not is_ignored_system_file(f) and f.suffix.lower() == ".txt"])

    combine_type = sc.get("combine_type", "auto")
    if combine_type == "auto":
        available_types = []
        if pdf_files: available_types.append(('pdf', 'PDF files'))
        if mp4_files: available_types.append(('mp4', 'MP4 files'))
        if mp3_files: available_types.append(('mp3', 'MP3 files'))
        if gif_files: available_types.append(('gif', 'GIF files'))
        if docx_files: available_types.append(('docx', 'DOCX files'))
        if pptx_files: available_types.append(('pptx', 'PPTX files'))
        if txt_files: available_types.append(('txt', 'TXT files'))
        
        if len(available_types) > 1:
            if not interactive:
                console.print("[bold red]Error: Mixed file types found in non-interactive mode. Cannot determine combination type.[/bold red]")
                return False
            console.print("\n[bold yellow]Found multiple file types. What do you want to combine?[/bold yellow]")
            for i, (t_code, t_name) in enumerate(available_types, 1):
                console.print(f" {i}. {t_name}")
            c_choice = get_choice("\nSelect Option: ", choices=available_types)
            try:
                c_idx = int(c_choice) - 1
                if 0 <= c_idx < len(available_types):
                    combine_type = available_types[c_idx][0]
            except ValueError:
                pass
            if not combine_type:
                return False
        elif len(available_types) == 1:
            combine_type = available_types[0][0]
        else:
            console.print("[bold red]No PDF, MP4, MP3, GIF, DOCX, PPTX, or TXT files found to combine.[/bold red]")
            if interactive:
                get_char("\nPress any key to continue...")
            return False

    if combine_type == 'pdf':
        out_path = conv.combine_pdfs(paths, interactive=interactive)
    elif combine_type == 'mp4':
        out_path = conv.combine_videos(paths, interactive=interactive)
    elif combine_type == 'mp3':
        out_path = conv.combine_audios(paths, interactive=interactive)
    elif combine_type == 'gif':
        out_path = conv.combine_gifs(paths, interactive=interactive)
    elif combine_type == 'docx':
        out_path = conv.combine_docx(paths, interactive=interactive)
    elif combine_type == 'pptx':
        out_path = conv.combine_pptx(paths, interactive=interactive)
    elif combine_type == 'txt':
        out_path = conv.combine_txt(paths, interactive=interactive)
    else:
        out_path = None

    if out_path:
        if interactive and prompt_move_files:
            prompt_move_files(console, get_char, get_input, [out_path], original_files=paths)
    else:
        if interactive:
            get_char("\nPress any key to continue...")
    return True

def _run_split_shortcut(conv, paths, console, get_char, get_input, prompt_move_files, flush_stdin, clean_paths, interactive=True):
    split_exts = {".pdf", ".mp4", ".mp3", ".gif", ".docx", ".pptx"}
    split_targets = [
        p for p in paths
        if not Path(os.path.expanduser(p)).is_dir()
        and not is_ignored_system_file(Path(os.path.expanduser(p)))
        and Path(os.path.expanduser(p)).suffix.lower() in split_exts
    ]
    dest_dir = (
        prompt_destination(console, get_input, flush_stdin, clean_paths)
        if interactive and split_targets
        else None
    )
    split_dirs = []
    for path in paths:
        p = Path(os.path.expanduser(path))
        if is_ignored_system_file(p):
            continue
        out_arg = str(Path(dest_dir) / f"{p.stem}_split") if dest_dir and len(split_targets) > 1 else dest_dir
        if p.suffix.lower() == ".pdf":
            out_dir = conv.split_pdf(path, output_dir=out_arg, interactive=interactive)
            if out_dir:
                split_dirs.append(out_dir)
        elif p.suffix.lower() == ".mp4":
            out_dir = conv.split_video(path, output_dir=out_arg, interactive=interactive)
            if out_dir:
                split_dirs.append(out_dir)
        elif p.suffix.lower() == ".mp3":
            out_dir = conv.split_audio(path, output_dir=out_arg, interactive=interactive)
            if out_dir:
                split_dirs.append(out_dir)
        elif p.suffix.lower() == ".gif":
            out_dir = conv.split_gif(path, output_dir=out_arg, interactive=interactive)
            if out_dir:
                split_dirs.append(out_dir)
        elif p.suffix.lower() == ".docx":
            out_dir = conv.split_docx(path, output_dir=out_arg, interactive=interactive)
            if out_dir:
                split_dirs.append(out_dir)
        elif p.suffix.lower() == ".pptx":
            out_dir = conv.split_pptx(path, output_dir=out_arg, interactive=interactive)
            if out_dir:
                split_dirs.append(out_dir)
        else:
            console.print(f"[bold red]Error: Unsupported file type '{p.suffix}' for {p.name}. Only PDF, MP4, MP3, GIF, DOCX, and PPTX are supported for splitting.[/bold red]")

    if split_dirs:
        if interactive and prompt_move_files:
            prompt_move_files(console, get_char, get_input, split_dirs, original_files=paths)
    else:
        if interactive:
            get_char("\nPress any key to continue...")
    return True

def _run_resize_shortcut(paths, conv, console, get_char, get_input, interactive=True):
    if not interactive:
        console.print("[bold red]Error: Resize operations are only supported in interactive mode.[/bold red]")
        return False
    from modules import resize
    resize.resize_media(paths, conv, console, get_char, get_input)
    return True

def _run_compress_shortcut(conv, sc, paths, console, get_char, get_input, prompt_move_files, flush_stdin, clean_paths, interactive=True):
    target_fmt = sc["target_fmt"]
    password = sc.get("password")
    output_name = sc.get("output_name") or f"compressed.{target_fmt.lower()}"
    dest_dir = prompt_destination(console, get_input, flush_stdin, clean_paths) if interactive else None
    success, error, out_path = conv.compress(paths, output_name, target_fmt, password, output_dir=dest_dir, interactive=interactive)
    if success:
        console.print(f"\n[bold green]Successfully compressed into {output_name}[/bold green]")
        if interactive and prompt_move_files:
            prompt_move_files(console, get_char, get_input, [out_path], original_files=paths)
    else:
        console.print(f"\n[bold red]FAILED to compress:[/bold red]")
        console.print(f"   [dim]{error.strip()}[/dim]")
        if interactive:
            get_char("\nPress any key to continue...")
    return True

def _run_decompress_shortcut(conv, sc, paths, console, get_char, get_input, prompt_move_files, flush_stdin, clean_paths, interactive=True):
    out_dir = sc.get("output_dir") or None
    if out_dir:
        out_dirs = clean_paths(out_dir)
        out_dir = out_dirs[0] if out_dirs else None
    elif interactive:
        out_dir = prompt_destination(console, get_input, flush_stdin, clean_paths)

    decompressed_dirs = []
    for path in paths:
        success, error, actual_out_dir = conv.decompress(path, out_dir, interactive=interactive)
        if success:
            console.print(f"\n[bold green]Successfully decompressed {Path(path).name}.[/bold green]")
            decompressed_dirs.append(actual_out_dir)
        else:
            console.print(f"\n[bold red]FAILED to decompress {Path(path).name}:[/bold red]")
            console.print(f"   [dim]{error.strip()}[/dim]")

    if decompressed_dirs:
        if interactive and prompt_move_files:
            prompt_move_files(console, get_char, get_input, decompressed_dirs, original_files=paths)
    else:
        if interactive:
            get_char("\nPress any key to continue...")
    return True

def run_shortcut(
    conv,
    console,
    get_char,
    get_input,
    flush_stdin,
    clean_paths,
    check_and_prompt_md_pdf,
    prompt_move_files,
    key,
    paths=None,
    interactive=True,
    md_pdf_mode=None,
    jobs=None,
    overwrite=False,
    skip=False,
    use_cache=True,
    cli_bitrate=None,
    cli_strip_metadata=False,
    prompt_fps=None,
    prompt_bitrate=None,
    prompt_strip_metadata=None,
):
    """Run a saved shortcut by key. Returns True on success, False if cancelled or missing."""
    shortcuts = load_shortcuts()
    key = key.strip().upper()
    if key not in shortcuts:
        console.print(f"[bold red]Shortcut '{key}' not found. Create one in Convergent or check ~/.convergent_shortcuts.json.[/bold red]")
        return False

    sc = shortcuts[key]
    console.print(f"\n[bold yellow]Executing Shortcut: {sc['title']}[/bold yellow]")
    operation = sc.get("operation", "convert")
    paths = _resolve_shortcut_paths(sc, paths, interactive, console, get_input, flush_stdin, clean_paths)
    if not paths:
        return False

    if operation == "combine":
        return _run_combine_shortcut(conv, sc, paths, console, get_char, get_input, prompt_move_files, interactive)
    if operation == "split":
        return _run_split_shortcut(conv, paths, console, get_char, get_input, prompt_move_files, flush_stdin, clean_paths, interactive)
    if operation == "resize":
        return _run_resize_shortcut(paths, conv, console, get_char, get_input, interactive)
    if operation == "compress":
        return _run_compress_shortcut(conv, sc, paths, console, get_char, get_input, prompt_move_files, flush_stdin, clean_paths, interactive)
    if operation == "decompress":
        return _run_decompress_shortcut(
            conv, sc, paths, console, get_char, get_input, prompt_move_files, flush_stdin, clean_paths, interactive
        )
    if operation == "ocr":
        target_fmt = sc.get("target_fmt", "TXT")
        dest_dir = prompt_destination(console, get_input, flush_stdin, clean_paths) if interactive else None
        success_map = {}
        converted = conv.process(["JPG", "PNG", "HEIC", "WEBP", "PDF"], target_fmt, paths, ocr=True, interactive=interactive, success_map=success_map, use_cache=use_cache, output_dir=dest_dir)
        if interactive and prompt_move_files:
            prompt_move_files(console, get_char, get_input, converted, original_files=list(success_map.values()))
        return True
    if operation == "stt":
        target_fmt = sc.get("target_fmt", "TXT")
        model = sc.get("model", "base")
        dest_dir = prompt_destination(console, get_input, flush_stdin, clean_paths) if interactive else None
        success_map = {}
        converted = conv.process(["MP3", "WAV", "M4A", "FLAC", "AAC", "OGG", "MP4", "MOV", "MKV", "WEBM"], target_fmt, paths, stt=True, model=model, interactive=interactive, success_map=success_map, use_cache=use_cache, output_dir=dest_dir)
        if interactive and prompt_move_files:
            prompt_move_files(console, get_char, get_input, converted, original_files=list(success_map.values()))
        return True

    category = conv.categories[sc["category"]]
    source_fmts = category["extensions"]
    target_fmt = sc["target_fmt"]

    options = resolve_shortcut_options(
        sc,
        interactive,
        prompt_fps,
        prompt_bitrate,
        prompt_strip_metadata,
        cli_bitrate=cli_bitrate,
        cli_strip_metadata=cli_strip_metadata,
    )
    if options is None:
        return False

    if md_pdf_mode is None and check_and_prompt_md_pdf:
        md_pdf_mode = check_and_prompt_md_pdf(target_fmt, paths, console, get_char, time)
        if md_pdf_mode == "back":
            return False

    dest_dir = prompt_destination(console, get_input, flush_stdin, clean_paths) if interactive else None

    success_map = {}
    converted = conv.process(
        source_fmts,
        target_fmt,
        paths,
        fps=options["fps"],
        bitrate=options["bitrate"],
        jobs=jobs,
        overwrite=overwrite,
        skip=skip,
        md_pdf_mode=md_pdf_mode,
        strip_metadata=options["strip_metadata"],
        interactive=interactive,
        success_map=success_map,
        use_cache=use_cache,
        output_dir=dest_dir,
    )
    if interactive and prompt_move_files:
        prompt_move_files(console, get_char, get_input, converted, original_files=list(success_map.values()))
    return True
