import os
import json
import math
import time
import uuid
import shutil
import subprocess
import multiprocessing
import concurrent.futures
from pathlib import Path
from customs.run_command import run_command, send_to_trash
from customs.file_process import prompt_move_files, is_ignored_system_file
from customs.console import prompt_strip_metadata, prompt_video_fps, prompt_destination, flush_stdin, clean_paths
from customs.check_deps import ensure_dependencies
from customs.hwaccel import get_video_encoder, get_hwaccel_cmd_parts

VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp", ".gif"}
PDF_EXTS = {".pdf"}
SUPPORTED_RESIZE_EXTS = VIDEO_EXTS | IMAGE_EXTS | PDF_EXTS

try:
    from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn, TimeElapsedColumn, TimeRemainingColumn
    HAS_RICH = True
except ImportError:
    HAS_RICH = False

def get_image_dimensions(path):
    """
    Returns orientation-adjusted (width, height) of an image using ImageMagick identify.
    """
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        return get_pdf_dimensions(path)

    if not shutil.which("magick"):
        raise RuntimeError("ImageMagick ('magick') is not installed or not in PATH. Please install it with 'brew install imagemagick'.")
    try:
        cmd = ["magick", "identify", "-format", "%w %h %[orientation]", str(path)]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True, errors="replace")
        parts = result.stdout.strip().split()
        if len(parts) >= 2:
            w = int(parts[0])
            h = int(parts[1])
            orient = parts[2].lower() if len(parts) >= 3 else ""
            if any(o in orient for o in ["righttop", "leftbottom", "lefttop", "rightbottom", "6", "8", "5", "7"]):
                w, h = h, w
            return w, h
    except subprocess.CalledProcessError:
        pass
    except Exception:
        pass
    return None, None

def get_pdf_dimensions(path):
    """
    Returns orientation-adjusted (width, height) in points of first page of a PDF.
    Tries ImageMagick identify (with [0] selector) first, then falls back to Ghostscript MediaBox.
    """
    path = Path(path)
    if shutil.which("magick"):
        try:
            cmd = ["magick", "identify", "-format", "%w %h %[orientation]", f"{path.resolve()}[0]"]
            result = subprocess.run(cmd, capture_output=True, text=True, check=True, errors="replace")
            parts = result.stdout.strip().split()
            if len(parts) >= 2:
                w = int(parts[0])
                h = int(parts[1])
                orient = parts[2].lower() if len(parts) >= 3 else ""
                if any(o in orient for o in ["righttop", "leftbottom", "lefttop", "rightbottom", "6", "8", "5", "7"]):
                    w, h = h, w
                return w, h
        except subprocess.CalledProcessError:
            pass
        except Exception:
            pass

    if shutil.which("gs"):
        try:
            resolved_p = str(path.resolve())
            cmd = [
                "gs", "-q", "-dNODISPLAY", "-dSAFER",
                f"--permit-file-read={resolved_p}",
                "-c",
                f"({resolved_p}) (r) file runpdfbegin 1 pdfgetpage /MediaBox pget {{ == }} if quit"
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, check=True, errors="replace")
            parts = result.stdout.replace("[", "").replace("]", "").strip().split()
            if len(parts) >= 4:
                w = int(round(float(parts[2]) - float(parts[0])))
                h = int(round(float(parts[3]) - float(parts[1])))
                return w, h
        except Exception:
            pass

    if not shutil.which("gs"):
        raise RuntimeError("Ghostscript ('gs') is not installed or not in PATH. Please install it with 'brew install ghostscript'.")

    return None, None

_UNSET = object()


def _parse_fps_value(raw):
    """Parses ffprobe frame rate strings (e.g. '30000/1001' or '30') into a float, or None."""
    if not raw:
        return None
    text = str(raw).strip()
    try:
        if "/" in text:
            num_s, den_s = text.split("/", 1)
            num = float(num_s)
            den = float(den_s)
            if den == 0:
                return None
            val = num / den
        else:
            val = float(text)
    except (ValueError, TypeError):
        return None
    return val if (math.isfinite(val) and val > 0) else None


def _format_fps(fps):
    """Formats a float FPS cleanly for console display (e.g. 30, 29.97, 23.976)."""
    return f"{fps:.3f}".rstrip("0").rstrip(".")


def _probe_video_stream(path):
    """
    Returns rotation-adjusted (width, height, fps) of a video using a single ffprobe call.
    """
    if not shutil.which("ffprobe"):
        raise RuntimeError("FFmpeg ('ffprobe') is not installed or not in PATH. Please install it with 'brew install ffmpeg'.")
    try:
        cmd = [
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate:stream_tags=rotate:stream_side_data=rotation",
            "-of", "json",
            str(path),
        ]
        result = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, text=True, check=True, errors="replace")
        data = json.loads(result.stdout or "{}")
        streams = data.get("streams") or []
        if not streams:
            return None, None, None
        stream = streams[0]
        w = int(stream["width"])
        h = int(stream["height"])

        rotation = 0
        tags = stream.get("tags") or {}
        if tags.get("rotate") is not None:
            try:
                rotation = int(float(tags["rotate"]))
            except (ValueError, TypeError):
                pass

        if rotation == 0:
            for side in stream.get("side_data_list") or []:
                if side.get("rotation") is not None:
                    try:
                        rotation = int(float(side["rotation"]))
                        if rotation != 0:
                            break
                    except (ValueError, TypeError):
                        pass

        if rotation % 360 in (90, 270):
            w, h = h, w

        avg_fps = _parse_fps_value(stream.get("avg_frame_rate"))
        r_fps = _parse_fps_value(stream.get("r_frame_rate"))
        fps = avg_fps if avg_fps is not None else r_fps
        return w, h, fps
    except Exception:
        pass
    return None, None, None


def get_video_dimensions(path):
    """
    Returns rotation-adjusted (width, height) of a video using a single ffprobe call.
    """
    w, h, _ = _probe_video_stream(path)
    return w, h


def get_video_fps(path):
    """
    Returns the frame rate (float) of a video via ffprobe, or None if unavailable.
    """
    try:
        _, _, fps = _probe_video_stream(path)
        return fps
    except RuntimeError:
        return None


_ORIGINAL_GET_VIDEO_DIMENSIONS = get_video_dimensions
_ORIGINAL_GET_VIDEO_FPS = get_video_fps


def should_convert_fps(source_fps, target_fps, keep_lower_fps=True):
    """
    Returns True when a video needs FPS conversion to target_fps.
    In cap mode (default, keep_lower_fps=True), skips videos at or below target_fps.
    In exact mode (keep_lower_fps=False), skips only videos already matching target_fps.
    """
    if target_fps is None:
        return False
    if source_fps is None:
        return True
    target = float(target_fps)
    tol = 0.1 if target.is_integer() else 0.01
    if keep_lower_fps:
        return source_fps > (target + tol)
    return abs(source_fps - target) > tol

def make_even(n):
    """
    Returns nearest even integer to n, ensuring video format compatibility.
    """
    val = int(round(n))
    if val % 2 != 0:
        val += 1
    return val

def calculate_crop_and_scale(w, h, method, scale_val, target_aspect):
    """
    Given original dimensions w, h, target resize method, scale value, and target aspect ratio,
    returns (w_crop, h_crop, w_final, h_final).
    """
    aspect_map = {
        '1': 16/9,
        '2': 4/3,
        '3': 1/1,
        '4': 9/16,
        '16:9': 16/9,
        '4:3': 4/3,
        '1:1': 1/1,
        '9:16': 9/16,
    }
    
    if target_aspect and str(target_aspect) not in ('5', 'none', 'auto'):
        if str(target_aspect) in aspect_map:
            aspect = aspect_map[str(target_aspect)]
            orig_aspect = w / h
            if orig_aspect > aspect:
                h_crop = h
                w_crop = int(round(h * aspect))
            else:
                w_crop = w
                h_crop = int(round(w / aspect))
        else:
            raise ValueError(f"Invalid target aspect ratio: {target_aspect}. Supported: 16:9, 4:3, 1:1, 9:16")
    else:
        w_crop = w
        h_crop = h

    if method == '1':
        if scale_val is None or scale_val <= 0:
            raise ValueError(f"Scale percentage must be greater than 0, got {scale_val}")
        p = scale_val / 100.0
        w_final = int(round(w_crop * p))
        h_final = int(round(h_crop * p))
    elif method == '2':
        if scale_val is None or scale_val <= 0:
            raise ValueError(f"Target height must be greater than 0, got {scale_val}")
        h_final = scale_val
        w_final = int(round(scale_val * (w_crop / h_crop)))
    elif method == '3':
        if not scale_val or len(scale_val) < 2 or scale_val[0] <= 0 or scale_val[1] <= 0:
            raise ValueError(f"Target dimensions must be greater than 0, got {scale_val}")
        w_final, h_final = scale_val[0], scale_val[1]
    elif method == 'w':
        if scale_val is None or scale_val <= 0:
            raise ValueError(f"Target width must be greater than 0, got {scale_val}")
        w_final = scale_val
        h_final = int(round(scale_val * (h_crop / w_crop)))
    else:
        w_final = w_crop
        h_final = h_crop

    return w_crop, h_crop, w_final, h_final

def resize_single_file(f, method, scale_val, target_aspect, fps=None, hwaccel="auto", strip_metadata=False, output_path=None, dpi=None, in_place_unchanged=False, cached_dims=None, cached_fps=_UNSET, keep_lower_fps=True):
    """
    Resizes/crops a single file (image, video, or PDF) and saves it with a '_resized' suffix.
    """
    start_time = time.perf_counter()
    f = Path(f)
    if is_ignored_system_file(f):
        duration = time.perf_counter() - start_time
        return (
            f.name,
            False,
            f"Cannot resize macOS metadata file '{f.name}'.",
            duration,
        )
    ext = f.suffix.lower()
    if ext not in SUPPORTED_RESIZE_EXTS:
        duration = time.perf_counter() - start_time
        return (
            f.name,
            False,
            f"Unsupported file format for resize: '{f.suffix or f.name}'. Supported formats: images, videos ({', '.join(sorted(VIDEO_EXTS))}), and PDF (.pdf).",
            duration,
        )

    is_video = ext in VIDEO_EXTS
    is_pdf = ext == ".pdf"
    if fps is not None and not is_video:
        duration = time.perf_counter() - start_time
        return (
            f.name,
            False,
            f"fps is only supported for video files ({', '.join(sorted(VIDEO_EXTS))}), not '{f.suffix or f.name}'.",
            duration,
        )
    
    source_fps = None if cached_fps is _UNSET else cached_fps
    try:
        if cached_dims and len(cached_dims) == 2 and cached_dims[0] and cached_dims[1]:
            w, h = cached_dims
        elif is_video:
            if (
                cached_fps is _UNSET
                and get_video_dimensions is _ORIGINAL_GET_VIDEO_DIMENSIONS
                and get_video_fps is _ORIGINAL_GET_VIDEO_FPS
            ):
                w, h, source_fps = _probe_video_stream(f)
            else:
                w, h = get_video_dimensions(f)
        elif is_pdf:
            w, h = get_pdf_dimensions(f)
        else:
            w, h = get_image_dimensions(f)
    except RuntimeError as e:
        duration = time.perf_counter() - start_time
        return f.name, False, str(e), duration
        
    if not w or not h:
        duration = time.perf_counter() - start_time
        return f.name, False, "Could not determine original dimensions", duration

    if is_video and fps is not None and source_fps is None and cached_fps is _UNSET:
        if not (
            cached_dims is None
            and get_video_dimensions is _ORIGINAL_GET_VIDEO_DIMENSIONS
            and get_video_fps is _ORIGINAL_GET_VIDEO_FPS
        ):
            source_fps = get_video_fps(f)

    try:
        w_crop, h_crop, w_final, h_final = calculate_crop_and_scale(w, h, method, scale_val, target_aspect)
    except ValueError as e:
        duration = time.perf_counter() - start_time
        return f.name, False, str(e), duration
    
    if is_video:
        w_crop = make_even(w_crop)
        if w_crop > w:
            w_crop = w if w % 2 == 0 else max(2, w - 1)
        h_crop = make_even(h_crop)
        if h_crop > h:
            h_crop = h if h % 2 == 0 else max(2, h - 1)
        w_final = make_even(w_final)
        h_final = make_even(h_final)

    crop_needed = (w_crop != w or h_crop != h)
    scale_needed = (w_final != w_crop or h_final != h_crop)
    fps_needed = is_video and should_convert_fps(source_fps, fps, keep_lower_fps=keep_lower_fps)
    no_changes = (not crop_needed and not scale_needed and not fps_needed and not strip_metadata)

    if no_changes:
        out_p = Path(os.path.expanduser(str(output_path))).resolve() if output_path else None
        is_dir_target = bool(
            output_path
            and (out_p.is_dir() or str(output_path).endswith(os.sep) or str(output_path).endswith("/"))
        )
        same_location = (
            out_p is None
            or (is_dir_target and out_p == f.parent.resolve())
            or (not is_dir_target and out_p == f.resolve())
        )
        if in_place_unchanged and same_location:
            return f.name, True, "UNCHANGED_SAME_FILE", time.perf_counter() - start_time

        if in_place_unchanged and is_dir_target:
            output = out_p / f.name
        elif output_path:
            output = (out_p / f"{f.stem}_resized{f.suffix}") if is_dir_target else out_p
        else:
            output = f.parent / f"{f.stem}_resized{f.suffix}"

        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(str(f), str(output))
            status_msg = "COPIED_TO_DEST" if in_place_unchanged else ""
            return f.name, True, status_msg, time.perf_counter() - start_time
        except Exception as e:
            return f.name, False, str(e), time.perf_counter() - start_time
    
    if output_path:
        out_p = Path(os.path.expanduser(str(output_path))).resolve()
        if out_p.is_dir() or str(output_path).endswith(os.sep) or str(output_path).endswith("/"):
            output = out_p / f"{f.stem}_resized{f.suffix}"
        else:
            output = out_p
    else:
        output = f.parent / f"{f.stem}_resized{f.suffix}"
    output.parent.mkdir(parents=True, exist_ok=True)

    actual_output = output.parent / f".tmp_{uuid.uuid4().hex[:8]}_{output.name}"

    success = False
    error = ""
    
    if is_video:
        filters = []
        if crop_needed:
            filters.append(f"crop={w_crop}:{h_crop}")
        if scale_needed:
            filters.append(f"scale={w_final}:{h_final}")
            
        video_ext = f.suffix.lstrip(".").upper()
        encoder, extra_flags, mode_tag = get_video_encoder(video_ext, hwaccel)
        if not encoder:
            encoder = "libx264"
            extra_flags = ["-pix_fmt", "yuv420p"]
        pre_input_flags, extra_vf_filters, post_flags = get_hwaccel_cmd_parts(encoder, extra_flags)
        all_filters = filters + extra_vf_filters
        cmd = ["ffmpeg"] + pre_input_flags + ["-i", str(f)]
        if all_filters:
            cmd += ["-vf", ",".join(all_filters)]
        if fps_needed:
            cmd += ["-r", str(fps)]
        if strip_metadata:
            cmd += ["-map_metadata", "-1"]
        cmd += ["-c:v", encoder] + post_flags + ["-c:a", "copy", "-y", "-loglevel", "error", str(actual_output)]
        success, error = run_command(cmd)

        if not success and encoder != "libx264" and video_ext != "WEBM":
            fallback_cmd = ["ffmpeg", "-i", str(f)]
            if filters:
                fallback_cmd += ["-vf", ",".join(filters)]
            if fps_needed:
                fallback_cmd += ["-r", str(fps)]
            if strip_metadata:
                fallback_cmd += ["-map_metadata", "-1"]
            fallback_cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "copy", "-y", "-loglevel", "error", str(actual_output)]
            success, error = run_command(fallback_cmd)
    elif is_pdf:
        if shutil.which("gs"):
            cmd = [
                "gs",
                "-sDEVICE=pdfwrite",
                "-dCompatibilityLevel=1.4",
                f"-dDEVICEWIDTHPOINTS={w_final}",
                f"-dDEVICEHEIGHTPOINTS={h_final}",
                "-dPDFFitPage",
                "-dFIXEDMEDIA",
                "-dNOPAUSE",
                "-dBATCH",
                "-dSAFER",
                f"--permit-file-read={f.resolve()}",
                f"--permit-file-write={actual_output.parent.resolve()}/*",
            ]

            scale_ratio = min(w_final / w_crop, h_final / h_crop) if w_crop and h_crop else 1.0
            if dpi is not None and int(dpi) > 0:
                target_dpi = int(dpi)
            else:
                target_dpi = max(72, min(300, int(round(300 * scale_ratio))))

            cmd += [
                "-dDownsampleColorImages=true",
                "-dColorImageDownsampleType=/Bicubic",
                f"-dColorImageResolution={target_dpi}",
                "-dDownsampleGrayImages=true",
                "-dGrayImageDownsampleType=/Bicubic",
                f"-dGrayImageResolution={target_dpi}",
                "-dDownsampleMonoImages=true",
                "-dMonoImageDownsampleType=/Bicubic",
                f"-dMonoImageResolution={min(600, target_dpi * 2)}",
            ]

            if strip_metadata:
                cmd += [
                    "-dPreserveAnnots=false",
                    f"-sOutputFile={actual_output}",
                    str(f.resolve()),
                    "-c",
                    "[ /Title () /Author () /Subject () /Keywords () /Creator () /ModDate () /CreationDate () /DOCINFO pdfmark",
                ]
            else:
                cmd += [
                    f"-sOutputFile={actual_output}",
                    str(f.resolve()),
                ]

            success, error = run_command(cmd)

        if not success and shutil.which("magick"):
            cmd = ["magick", str(f), "-auto-orient"]
            if crop_needed:
                cmd += ["-gravity", "center", "-crop", f"{w_crop}x{h_crop}+0+0", "+repage"]
            if scale_needed:
                cmd += ["-resize", f"{w_final}x{h_final}!"]
            if strip_metadata:
                cmd += ["+profile", "exif,iptc,xmp"]
            cmd.append(str(actual_output))
            success, error = run_command(cmd)

        if not success and not error:
            error = "Neither Ghostscript ('gs') nor ImageMagick ('magick') is available to resize PDF."
    else:
        cmd = ["magick", str(f), "-auto-orient"]
        if crop_needed:
            cmd += ["-gravity", "center", "-crop", f"{w_crop}x{h_crop}+0+0", "+repage"]
        if scale_needed:
            cmd += ["-resize", f"{w_final}x{h_final}!"]
        if strip_metadata:
            cmd += ["+profile", "exif,iptc,xmp"]
        cmd.append(str(actual_output))
        success, error = run_command(cmd)

    if success and actual_output.exists():
        try:
            os.replace(str(actual_output), str(output))
        except Exception as e:
            if actual_output.exists():
                try:
                    actual_output.unlink(missing_ok=True)
                except Exception:
                    pass
            success = False
            error = str(e)
    else:
        if actual_output.exists():
            try:
                actual_output.unlink(missing_ok=True)
            except Exception:
                pass
        
    duration = time.perf_counter() - start_time
    return f.name, success, error, duration

def resize_media(paths, conv, console, get_char, get_input):
    """
    Interactive orchestrator to resize files in given paths.
    """
    supported_exts = SUPPORTED_RESIZE_EXTS
    files = []
    
    for p in paths:
        path_obj = Path(os.path.expanduser(p))
        if path_obj.is_file():
            if not is_ignored_system_file(path_obj) and path_obj.suffix.lower() in supported_exts:
                files.append(path_obj)
        elif path_obj.is_dir():
            for item in path_obj.iterdir():
                if item.is_file() and not is_ignored_system_file(item) and item.suffix.lower() in supported_exts:
                    files.append(item)
                    
    files = sorted(list(set(files)))
    
    if not files:
        console.print("[bold red]No MP4, MOV, JPG, PNG, HEIC, or PDF files found in provided paths.[/bold red]")
        get_char("\nPress any key to continue...")
        return

    tools = []
    for f in files:
        suf = f.suffix.lower()
        if suf in VIDEO_EXTS:
            tools.append("ffmpeg")
        elif suf == ".pdf":
            tools.append("ghostscript")
        else:
            tools.append("imagemagick7")
    if not ensure_dependencies(tools, interactive=True, install=conv.install_deps):
        return []

    console.print("\n[bold yellow]Files to Resize:[/bold yellow]")
    dim_cache = {}
    fps_cache = {}
    fps_probed = set()
    use_combined_video_probe = (
        get_video_dimensions is _ORIGINAL_GET_VIDEO_DIMENSIONS
        and get_video_fps is _ORIGINAL_GET_VIDEO_FPS
    )

    def _inspect_file(f):
        suf = f.suffix.lower()
        try:
            if suf in VIDEO_EXTS:
                if use_combined_video_probe:
                    w, h, v_fps = _probe_video_stream(f)
                    return w, h, v_fps, True
                w, h = get_video_dimensions(f)
                v_fps = get_video_fps(f) if get_video_fps is not _ORIGINAL_GET_VIDEO_FPS else None
                return w, h, v_fps, (get_video_fps is not _ORIGINAL_GET_VIDEO_FPS)
            elif suf == ".pdf":
                w, h = get_pdf_dimensions(f)
                return w, h, None, False
            else:
                w, h = get_image_dimensions(f)
                return w, h, None, False
        except RuntimeError:
            return None, None, None, False

    if len(files) > 4:
        scan_workers = min(multiprocessing.cpu_count() or 4, len(files), 8)
        with concurrent.futures.ThreadPoolExecutor(max_workers=scan_workers) as scan_exec:
            inspected = list(scan_exec.map(_inspect_file, files))
    else:
        inspected = [_inspect_file(f) for f in files]

    for idx, (f, (w, h, v_fps, probed_fps)) in enumerate(zip(files, inspected), 1):
        if w and h:
            dim_cache[f] = (w, h)
        if probed_fps:
            fps_probed.add(f)
            if v_fps is not None:
                fps_cache[f] = v_fps
        if w and h:
            dim_str = f"({w}x{h}, {_format_fps(v_fps)} fps)" if v_fps is not None else f"({w}x{h})"
        else:
            dim_str = "(unknown dimensions)"
        console.print(f" [bold cyan]{idx}.[/bold cyan] {f.name} [dim]{dim_str}[/dim]")

    step = 1
    method = None
    scale_val = None
    target_aspect = '5'
    strip_metadata = False
    fps = None
    keep_lower_fps = True
    video_count = sum(1 for f in files if f.suffix.lower() in VIDEO_EXTS)
    has_video = video_count > 0

    while True:
        if step == 1:
            console.print("\n[bold yellow]Select Resize Method:[/bold yellow]")
            console.print(" [bold cyan]1.[/bold cyan] By Percentage (e.g., 50%)")
            console.print(" [bold cyan]2.[/bold cyan] By Target Height (e.g., 720px)")
            console.print(" [bold cyan]3.[/bold cyan] By Dimensions (e.g., 800x600)")
            console.print(" [bold cyan]4.[/bold cyan] Skip")
            console.print(" [bold white]B[/bold white]. Back")
            
            method = get_char("\nSelect Option: ")
            if method.lower() == 'b':
                return False
            if method not in ('1', '2', '3', '4'):
                console.print(" [dim]Invalid choice[/dim]")
                time.sleep(0.5)
                continue
                
            scale_val = None
            if method == '1':
                pct_str = get_input("\nEnter percentage (e.g. 50): ")
                try:
                    scale_val = float(pct_str)
                    if scale_val <= 0:
                        raise ValueError
                except ValueError:
                    console.print("[bold red]Invalid percentage.[/bold red]")
                    get_char("\nPress any key to continue...")
                    continue
            elif method == '2':
                h_str = get_input("\nEnter target height in pixels (e.g. 720): ")
                try:
                    scale_val = int(h_str)
                    if scale_val <= 0:
                        raise ValueError
                except ValueError:
                    console.print("[bold red]Invalid height.[/bold red]")
                    get_char("\nPress any key to continue...")
                    continue
            elif method == '3':
                dims_str = get_input("\nEnter target width and height (e.g. 800x600): ")
                try:
                    if 'x' in dims_str:
                        w_str, h_str = dims_str.split('x', 1)
                    else:
                        w_str, h_str = dims_str.split(None, 1)
                    w_val = int(w_str.strip())
                    h_val = int(h_str.strip())
                    if w_val <= 0 or h_val <= 0:
                        raise ValueError
                    scale_val = (w_val, h_val)
                except ValueError:
                    console.print("[bold red]Invalid width and height format. Use e.g. 800x600 or 800 600.[/bold red]")
                    get_char("\nPress any key to continue...")
                    continue

            if method == '3':
                target_aspect = '5'
                step = 3 if has_video else 4
            else:
                step = 2

        elif step == 2:
            console.print("\n[bold yellow]Select Target Aspect Ratio:[/bold yellow]")
            console.print(" [bold cyan]1.[/bold cyan] 16:9 (Widescreen)")
            console.print(" [bold cyan]2.[/bold cyan] 4:3 (Standard)")
            console.print(" [bold cyan]3.[/bold cyan] 1:1 (Square)")
            console.print(" [bold cyan]4.[/bold cyan] 9:16 (Vertical)")
            console.print(" [bold cyan]5.[/bold cyan] Skip")
            console.print(" [bold white]B[/bold white]. Back")
            
            target_aspect = get_char("\nSelect Option: ")
            if target_aspect.lower() == 'b':
                step = 1
                continue
            if target_aspect not in ('1', '2', '3', '4', '5'):
                console.print(" [dim]Invalid choice[/dim]")
                time.sleep(0.5)
                continue

            step = 3 if has_video else 4

        elif step == 3:
            status, val = prompt_video_fps(get_char, get_input, allow_default=(video_count == 1))
            if status == "back":
                step = 1 if method == '3' else 2
                continue
            if status == "invalid":
                continue
            fps = val
            step = 4

        elif step == 4:
            status, strip_metadata = prompt_strip_metadata()
            if status == "back":
                step = 3 if has_video else (1 if method == '3' else 2)
                continue
            if status == "invalid":
                continue
            break

    dest_dir = prompt_destination(
        console_obj=console,
        get_input_func=get_input,
        flush_stdin_func=flush_stdin,
        clean_paths_func=clean_paths,
    )
    out_dir_path = Path(os.path.expanduser(dest_dir)).resolve() if dest_dir else None

    num_files = len(files)
    if num_files > 50:
        console.print(f"\n[bold yellow]Found {num_files} files to resize. Proceed? (y/n)[/bold yellow]")
        if get_char("   Choice: ").lower() != 'y':
            console.print("[yellow]Operation cancelled.[/yellow]")
            get_char("\nPress any key to continue...")
            return False

    if out_dir_path:
        out_dir_path.mkdir(parents=True, exist_ok=True)

    success_count = 0
    unchanged_count = 0
    fail_count = 0
    batch_start_time = time.perf_counter()
    converted_files = []
    original_resized_files = []
    
    jobs = min(multiprocessing.cpu_count(), len(files))

    def _record_resize_success(orig_file, status_msg):
        if status_msg == "UNCHANGED_SAME_FILE":
            return
        if status_msg == "COPIED_TO_DEST" and out_dir_path:
            out_path = out_dir_path / orig_file.name
        else:
            dest_parent = out_dir_path if out_dir_path else orig_file.parent
            out_path = dest_parent / f"{orig_file.stem}_resized{orig_file.suffix}"
        if out_path.resolve() != orig_file.resolve():
            converted_files.append(out_path)
            original_resized_files.append(orig_file)

    def _build_resize_kwargs(f):
        kwargs = {
            "fps": fps,
            "strip_metadata": strip_metadata,
            "output_path": out_dir_path,
            "in_place_unchanged": True,
            "cached_dims": dim_cache.get(f),
            "keep_lower_fps": keep_lower_fps,
        }
        if f in fps_probed:
            kwargs["cached_fps"] = fps_cache.get(f)
        return kwargs

    def _status_note(status_msg):
        if status_msg == "UNCHANGED_SAME_FILE":
            return " (same file)"
        if status_msg == "COPIED_TO_DEST":
            return " (copied, unchanged)"
        return ""

    if HAS_RICH:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=console
        ) as progress:
            task = progress.add_task("Resizing...", total=len(files))
            
            with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as executor:
                futures = {
                    executor.submit(
                        resize_single_file,
                        f,
                        method,
                        scale_val,
                        target_aspect,
                        **_build_resize_kwargs(f),
                    ): f
                    for f in files
                }
                
                for future in concurrent.futures.as_completed(futures):
                    name, success, error, duration = future.result()
                    if success:
                        success_count += 1
                        if error in ("UNCHANGED_SAME_FILE", "COPIED_TO_DEST"):
                            unchanged_count += 1
                        note = _status_note(error)
                        suffix_note = f" [dim]{note.lstrip()}[/dim]" if note else ""
                        progress.console.print(f" [bold green]✓[/bold green] {name}{suffix_note} [dim]→ {duration:.1f}s[/dim]")
                        _record_resize_success(futures[future], error)
                    else:
                        fail_count += 1
                        progress.console.print(f" [bold red]✗[/bold red] {name}: [dim]{error.strip()} ({duration:.1f}s)[/dim]")
                    progress.update(task, advance=1)
    else:
        for f in files:
            name, success, error, duration = resize_single_file(
                f,
                method,
                scale_val,
                target_aspect,
                **_build_resize_kwargs(f),
            )
            if success:
                success_count += 1
                if error in ("UNCHANGED_SAME_FILE", "COPIED_TO_DEST"):
                    unchanged_count += 1
                note = _status_note(error)
                console.print(f" > {name}... [bold green]DONE{note}[/bold green] [dim]({duration:.1f}s)[/dim]")
                _record_resize_success(f, error)
            else:
                fail_count += 1
                console.print(f" > {name}... [bold red]FAILED[/bold red] [dim]({duration:.1f}s)[/dim]")
                if error:
                    console.print(f"   [dim]{error.strip()}[/dim]")

    total_time = time.perf_counter() - batch_start_time
    summary_parts = [
        f"[bold green]✓ {success_count} resized[/bold green]",
        f"[bold red]✗ {fail_count} failed[/bold red]",
    ]
    if unchanged_count > 0:
        summary_parts.append(f"[dim]⏭ {unchanged_count} unchanged[/dim]")
    summary_parts.append(f"[bold cyan]⏱ {total_time:.1f}s total[/bold cyan]")
    console.print(f"\n{', '.join(summary_parts)}")

    if converted_files:
        prompt_move_files(console, get_char, get_input, converted_files, original_files=original_resized_files)
        return True
    elif success_count > 0:
        get_char("\nPress any key to continue...")
        return True
    else:
        get_char("\nPress any key to continue...")
        return False
