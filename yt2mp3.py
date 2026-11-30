#!/usr/bin/env python3
"""
yt2mp3.py — companion pentru Visualizer Studio

  python yt2mp3.py "LINK"            -> MP3 320k (titlu, artist, copertă) + versuri .lrc din subtitrările YouTube
  python yt2mp3.py "LINK" --lrc      -> doar versurile .lrc (rapid; merge și cu linkul YouTube deschis în aplicație)
  python yt2mp3.py "LINK" --lang en  -> preferă subtitrarea în engleză
  python yt2mp3.py "LINK" -o D:\\Muzica
  python yt2mp3.py --fix "export.webm"  -> convertește exportul WebM în MP4 (H.264 + AAC)

Trage MP3-ul și .lrc-ul împreună în Visualizer Studio: versurile vin cu timpii exacți din videoclip.
Necesită: pip install -U yt-dlp   și   ffmpeg în PATH (pentru MP3).
"""
import argparse, json, os, re, shutil, subprocess, sys

MUSIC_TAGS = re.compile(r"\[[^\]]*\]|\([^)]*(?:music|muzic|instrumental|applause)[^)]*\)|[♪♫🎵🎶]+", re.I)


def need_ffmpeg():
    if not shutil.which("ffmpeg"):
        sys.exit("Lipsește ffmpeg. Instalează-l (ex. `winget install ffmpeg` pe Windows) și încearcă din nou.")


def ytdlp():
    try:
        import yt_dlp
        return yt_dlp
    except ImportError:
        sys.exit("Lipsește yt-dlp. Rulează:  pip install -U yt-dlp")


def ts(t):
    t = max(0.0, t)
    m = int(t // 60)
    return f"{m:02d}:{t - m * 60:05.2f}"


def clean(s):
    s = MUSIC_TAGS.sub(" ", s.replace("\n", " "))
    return re.sub(r"\s+", " ", s).strip(" -–—")


def pick_track(info, prefer):
    """Alege subtitrarea: întâi cele puse manual (de obicei versurile oficiale), apoi cele automate în limba originală."""
    subs = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat"}
    auto = info.get("automatic_captions") or {}
    lang = info.get("language")
    order = [l for l in [prefer, lang, "ro", "en"] if l]
    base = lambda k: k.split("-")[0]
    for l in order:
        for k in subs:
            if k == l or base(k) == l:
                return subs[k], k, False
    if subs:
        k = next(iter(subs))
        return subs[k], k, False
    orig = [k for k in auto if k.endswith("-orig")]
    if orig:
        return auto[orig[0]], orig[0], True
    for l in [prefer, lang]:  # doar limba videoclipului: celelalte automate sunt traduceri automate
        if l and l in auto:
            return auto[l], l, True
    return None, None, None


def json3_to_lines(data, auto):
    lines = []
    for e in json.loads(data).get("events", []):
        segs = e.get("segs")
        if not segs:
            continue
        t0 = e.get("tStartMs", 0) / 1000
        words = []
        for sg in segs:
            txt = clean(sg.get("utf8", ""))
            if not txt:
                continue
            wt = t0 + sg.get("tOffsetMs", 0) / 1000
            for w in txt.split(" "):
                words.append((wt, w))
        if not words:
            continue
        text = " ".join(w for _, w in words)
        if lines and auto and abs(lines[-1][0] - t0) < 0.01:
            lines[-1][1].extend(words)
            continue
        lines.append((t0, words, text))
    out = []
    for t0, words, _ in lines:
        if auto:
            out.append(f"[{ts(t0)}] " + " ".join(f"<{ts(t)}>{w}" for t, w in words))
        else:
            out.append(f"[{ts(t0)}] " + " ".join(w for _, w in words))
    return out


def vtt_to_lines(data):
    out, last = [], None
    for block in re.split(r"\n\s*\n", data.replace("\r", "")):
        m = re.search(r"(?:(\d+):)?(\d+):(\d+\.\d+)\s+-->", block)
        if not m:
            continue
        t = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        text = clean(re.sub(r"<[^>]+>", "", " ".join(block.split("\n")[1:])))
        if text and text != last:
            out.append(f"[{ts(t)}] {text}")
            last = text
    return out


def fetch_lrc(ydl, info, prefer, base_path):
    fmts, key, auto = pick_track(info, prefer)
    if not fmts:
        print("Videoclipul nu are subtitrări — aplicația va căuta versurile pe LRCLIB și le va sincroniza singură.")
        return None
    f = next((x for x in fmts if x.get("ext") == "json3"), None) or next((x for x in fmts if x.get("ext") == "vtt"), None)
    if not f:
        print("Nu am găsit un format de subtitrare utilizabil.")
        return None
    data = ydl.urlopen(f["url"]).read().decode("utf-8", "replace")
    lines = json3_to_lines(data, auto) if f["ext"] == "json3" else vtt_to_lines(data)
    if not lines:
        print("Subtitrarea e goală (doar [Music]) — aplicația va folosi LRCLIB.")
        return None
    head = [f"[ti:{info.get('track') or info.get('title','')}]",
            f"[ar:{info.get('artist') or info.get('uploader','')}]",
            f"[re:yt2mp3 {key}{' auto' if auto else ''}]"]
    path = base_path + ".lrc"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(head + lines) + "\n")
    kind = "generate automat (cu timp pe fiecare cuvânt)" if auto else "puse de autor"
    print(f"Versuri din subtitrări {kind}, limba {key}: {path}")
    if auto:
        print("Atenție: subtitrările automate pot avea cuvinte greșit recunoscute; timpii sunt însă exacți.")
    return path


def run(url, outdir, prefer, lrc_only):
    yt_dlp = ytdlp()
    if not lrc_only:
        need_ffmpeg()
    os.makedirs(outdir, exist_ok=True)
    opts = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "outtmpl": os.path.join(outdir, "%(artist,creator,uploader)s - %(track,title)s.%(ext)s"),
        "writethumbnail": not lrc_only,
        "postprocessors": [] if lrc_only else [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "320"},
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg"},
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail"},
        ],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=not lrc_only)
        base_path = os.path.splitext(ydl.prepare_filename(info))[0]
        lrc = fetch_lrc(ydl, info, prefer, base_path)
    if not lrc_only:
        print(f"\nGata: {base_path}.mp3")
    print("Trage " + ("MP3-ul și .lrc-ul împreună" if lrc and not lrc_only else ".lrc-ul" if lrc else "MP3-ul")
          + " în Visualizer Studio.")


def fix(src):
    need_ffmpeg()
    if not os.path.isfile(src):
        sys.exit(f"Nu găsesc fișierul: {src}")
    dst = os.path.splitext(src)[0] + ".mp4"
    subprocess.run(["ffmpeg", "-y", "-i", src, "-c:v", "libx264", "-preset", "slow", "-crf", "17",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", dst], check=True)
    print(f"\nGata: {dst}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Audio + versuri din subtitrări YouTube pentru Visualizer Studio.")
    ap.add_argument("url", nargs="?", help="link YouTube")
    ap.add_argument("-o", "--out", default=".", help="folder destinație (implicit: folderul curent)")
    ap.add_argument("--lrc", action="store_true", help="doar versurile .lrc din subtitrări, fără MP3")
    ap.add_argument("--lang", help="limba preferată a subtitrării (ex. ro, en)")
    ap.add_argument("--fix", metavar="FISIER.webm", help="convertește un export WebM în MP4 H.264")
    a = ap.parse_args()
    if a.fix:
        fix(a.fix)
    elif a.url:
        run(a.url, a.out, a.lang, a.lrc)
    else:
        ap.print_help()
