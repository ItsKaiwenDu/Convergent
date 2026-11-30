import json
import shutil
import subprocess
from pathlib import Path
from customs.run_command import run_command
from customs.hwaccel import get_video_encoder, get_hwaccel_cmd_parts

_STREAM_COPY_ALLOWLIST = {
    "MP4": (
        {"h264", "hevc", "mpeg4"},
        {"aac", "mp3", "ac3", "eac3", "alac"},
    ),
    "MOV": (
        {"h264", "hevc", "mpeg4", "prores"},
        {"aac", "mp3", "ac3", "eac3", "alac", "pcm_s16le", "pcm_s24le"},
    ),
    "MKV": (
        {"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "prores"},
        {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "pcm_s24le", "ac3", "eac3", "alac"},
    ),
}


def _probe_stream_codecs(source: Path):
    """Return (video_codecs, audio_codecs) sets via ffprobe, or (None, None) if unavailable."""
    if not shutil.which("ffprobe"):
        return None, None
    try:
        res = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "stream=codec_type,codec_name",
                "-of", "json",
                str(source),
            ],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        if res.returncode != 0:
            return None, None
        data = json.loads(res.stdout or "{}")
        v_codecs = set()
        a_codecs = set()
        for stream in data.get("streams") or []:
            ctype = (stream.get("codec_type") or "").lower()
            cname = (stream.get("codec_name") or "").lower()
            if ctype == "video" and cname:
                v_codecs.add(cname)
            elif ctype == "audio" and cname:
                a_codecs.add(cname)
        return v_codecs, a_codecs
    except Exception:
        return None, None


def _can_stream_copy(source: Path, target_upper: str) -> bool:
    """Return True when source codecs can be losslessly stream-copied into target container."""
    allowed = _STREAM_COPY_ALLOWLIST.get(target_upper)
    if not allowed:
        return False
    v_codecs, a_codecs = _probe_stream_codecs(source)
    if not v_codecs:
        return False
    allowed_v, allowed_a = allowed
    return v_codecs.issubset(allowed_v) and a_codecs.issubset(allowed_a)

def required_dependencies(source_format, target_format, **options):
    return ["ffmpeg"]


def convert_video(source, target_ext, fps=None, bitrate=None, hwaccel="auto"):
    output = source.with_suffix(f".{target_ext.lower()}")
    target_upper = target_ext.upper()
    cmd = ["ffmpeg", "-i", str(source), "-y", "-loglevel", "error"]

    if target_upper in ("MP4", "MOV", "MKV"):
        if fps is None and bitrate is None and _can_stream_copy(source, target_upper):
            copy_cmd = ["ffmpeg", "-i", str(source), "-y", "-loglevel", "error", "-c", "copy", str(output)]
            copy_ok, _ = run_command(copy_cmd)
            if copy_ok:
                return True, ""

        encoder, extra_flags, mode_tag = get_video_encoder(target_upper, hwaccel)
        if bitrate:
            filtered_flags = []
            skip_next = False
            for flag in extra_flags:
                if skip_next:
                    skip_next = False
                    continue
                if flag in ("-b:v", "-q:v"):
                    skip_next = True
                    continue
                filtered_flags.append(flag)
            extra_flags = filtered_flags

        pre_input_flags, extra_vf_filters, post_flags = get_hwaccel_cmd_parts(encoder, extra_flags)
        transcode_cmd = ["ffmpeg"] + pre_input_flags + ["-i", str(source), "-y", "-loglevel", "error"]
        if extra_vf_filters:
            transcode_cmd += ["-vf", ",".join(extra_vf_filters)]
        transcode_cmd += ["-c:v", encoder] + post_flags + ["-c:a", "aac"]
        if fps:
            transcode_cmd += ["-r", str(fps)]
        if bitrate:
            transcode_cmd += ["-b:v", str(bitrate)]
        transcode_cmd.append(str(output))

        success, err = run_command(transcode_cmd)
        if success:
            return True, ""
        
        # Hardware transcode failed; fallback to software libx264
        if encoder != "libx264":
            fallback_cmd = [
                "ffmpeg", "-i", str(source), "-y", "-loglevel", "error",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-strict", "experimental"
            ]
            if fps:
                fallback_cmd += ["-r", str(fps)]
            if bitrate:
                fallback_cmd += ["-b:v", str(bitrate)]
            fallback_cmd.append(str(output))
            success_fb, err_fb = run_command(fallback_cmd)
            if success_fb:
                return True, ""
            return False, f"Hardware encoding failed ({err}); software fallback also failed ({err_fb})"
        return False, err

    elif target_upper == "WEBM":
        if bitrate:
            cmd += ["-c:v", "libvpx-vp9", "-c:a", "libopus"]
        else:
            cmd += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "30", "-c:a", "libopus"]
        if fps:
            cmd += ["-r", str(fps)]
        if bitrate:
            cmd += ["-b:v", str(bitrate)]
    elif target_upper == "GIF":
        vf_prefix = f"fps={fps}," if fps else ""
        filter_complex = (
            f"{vf_prefix}scale=480:-1:flags=lanczos,split[s0][s1];"
            "[s0]palettegen=reserve_transparent=on:stats_mode=diff[p];"
            "[s1][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
        )
        cmd += ["-filter_complex", filter_complex]
    elif target_upper in ("MP3", "M4A", "AAC", "OGG", "WAV", "FLAC"):
        b_val = None
        if bitrate is not None and target_upper in ("MP3", "M4A", "AAC", "OGG"):
            from modules.audio import parse_audio_bitrate
            valid, b_val = parse_audio_bitrate(bitrate)
            if not valid or not b_val:
                return False, f"Invalid bitrate '{bitrate}'. Examples of valid bitrates: '128k', '192k', '256k', '320k', '256000'."

        if target_upper == "MP3":
            if b_val:
                cmd += ["-vn", "-acodec", "libmp3lame", "-b:a", b_val]
            else:
                cmd += ["-vn", "-acodec", "libmp3lame", "-q:a", "2"]
        elif target_upper == "WAV":
            cmd += ["-vn", "-acodec", "pcm_s16le"]
        elif target_upper == "M4A":
            if b_val:
                cmd += ["-vn", "-acodec", "aac", "-b:a", b_val]
            else:
                cmd += ["-vn", "-acodec", "aac", "-q:a", "2"]
        elif target_upper == "AAC":
            if b_val:
                cmd += ["-vn", "-c:a", "aac", "-b:a", b_val]
            else:
                cmd += ["-vn", "-c:a", "aac", "-b:a", "192k"]
        elif target_upper == "FLAC":
            cmd += ["-vn", "-c:a", "flac"]
        elif target_upper == "OGG":
            from modules.audio import get_ogg_audio_encoder_args
            cmd += ["-vn"] + get_ogg_audio_encoder_args()
            if b_val:
                cmd += ["-b:a", b_val]

    cmd.append(str(output))
    return run_command(cmd)

