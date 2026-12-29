#!/usr/bin/env python3
"""Descarcă datele gratuite pentru orașul Cluj din APEX CIRCUIT și le strânge în cluj_date.zip.

Rulare:   python3 descarca_cluj.py
Fără conturi, fără plată. Își instalează singur pachetele într-un folder separat (.cluj_env).
Dacă un pas dă greș, restul merg mai departe; la final scrie ce a reușit.
"""
import gzip, io, json, os, subprocess, sys, urllib.parse, urllib.request, venv, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = HERE / ".cluj_env"
WORK = HERE / "cluj_date"
BBOX = (23.445, 46.715, 23.705, 46.815)          # vest, sud, est, nord: exact zona din joc
PKGS = ["numpy", "tifffile", "imagecodecs", "pillow", "overturemaps"]
UA = {"User-Agent": "Mozilla/5.0 (cluj-downloader)"}

# ---------- mediu separat, ca să nu atingem Python-ul sistemului ----------
def env_python():
    return ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

if Path(sys.prefix).resolve() != ENV.resolve():
    if not env_python().exists():
        print("Pregătesc mediul (o singură dată)...")
        venv.create(ENV, with_pip=True)
    subprocess.check_call([str(env_python()), "-m", "pip", "install", "-q", "--upgrade", "pip"])
    subprocess.check_call([str(env_python()), "-m", "pip", "install", "-q", *PKGS])
    sys.exit(subprocess.call([str(env_python()), str(Path(__file__).resolve())]))

import numpy as np
import tifffile
from PIL import Image

WORK.mkdir(exist_ok=True)

def fetch(url, dest=None, label=""):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        if dest is None:
            return r.read()
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                print(f"\r  {label} {done/1e6:.0f}" + (f"/{total/1e6:.0f}" if total else "") + " MB", end="")
        print()
    return dest

def crop_geotiff(path):
    """Decupează zona Clujului dintr-un GeoTIFF în grade (EPSG:4326)."""
    with tifffile.TiffFile(path) as t:
        page = t.pages[0]
        sx, sy = page.tags["ModelPixelScaleTag"].value[:2]
        tie = page.tags["ModelTiepointTag"].value
        lon0, lat0 = tie[3] - tie[0] * sx, tie[4] + tie[1] * sy
        data = page.asarray()
    w, s, e, n = BBOX
    c0, c1 = int((w - lon0) / sx), int((e - lon0) / sx) + 1
    r0, r1 = int((lat0 - n) / sy), int((lat0 - s) / sy) + 1
    cut = data[r0:r1, c0:c1]
    if cut.size == 0:
        raise ValueError("zona nu este în fișier")
    return cut, (lon0 + c0 * sx, lat0 - r0 * sy, sx, sy)

# ---------- 1. relieful: Copernicus DEM, 30 m ----------
def relief():
    name = "Copernicus_DSM_COG_10_N46_00_E023_00_DEM"
    tmp = WORK / "_dem.tif"
    fetch(f"https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif", tmp, "relief")
    cut, geo = crop_geotiff(tmp)
    np.savez_compressed(WORK / "relief.npz", h=np.round(cut * 10).astype(np.int16), geo=np.array(geo))
    tmp.unlink()

# ---------- 2. verdeața: ESA WorldCover, 10 m ----------
def verdeata():
    tmp = WORK / "_wc.tif"
    fetch("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
          "ESA_WorldCover_10m_2021_v200_N45E021_Map.tif", tmp, "verdeață")
    cut, geo = crop_geotiff(tmp)
    np.savez_compressed(WORK / "verdeata.npz", c=cut.astype(np.uint8), geo=np.array(geo))
    tmp.unlink()

# ---------- 3. Overture Maps: clădiri cu înălțimi, parcuri, poduri ----------
def overture(kind, keep):
    raw = WORK / f"_{kind}.geojsonseq"
    print(f"  {kind} (poate dura câteva minute)...")
    cli = ENV / ("Scripts/overturemaps.exe" if os.name == "nt" else "bin/overturemaps")
    subprocess.check_call([str(cli), "download", "--bbox=" + ",".join(map(str, BBOX)),
                           "-f", "geojsonseq", f"--type={kind}", "-o", str(raw)])
    n = 0
    with open(raw, encoding="utf-8") as fin, gzip.open(WORK / f"{kind}.jsonl.gz", "wt", encoding="utf-8") as out:
        for line in fin:
            line = line.strip().lstrip("\x1e")
            if not line:
                continue
            f = json.loads(line)
            p = f.get("properties") or {}
            g = f.get("geometry") or {}
            def rnd(c):
                return round(c, 6) if isinstance(c, (int, float)) else [rnd(x) for x in c]
            if "coordinates" in g:
                g = {"type": g["type"], "coordinates": rnd(g["coordinates"])}
            row = {k: p[k] for k in keep if p.get(k) not in (None, "", [])}
            if "names" in p and p["names"]:
                row["name"] = p["names"].get("primary")
            out.write(json.dumps({"p": row, "g": g}, ensure_ascii=False, separators=(",", ":")) + "\n")
            n += 1
    raw.unlink()
    print(f"  {n} elemente")

def cladiri():
    overture("building", ["height", "num_floors", "class", "subtype", "roof_shape", "roof_height",
                          "facade_material", "facade_color", "roof_color", "roof_material", "min_height"])

def parcuri():
    overture("land_use", ["class", "subtype"])

def poduri():
    overture("infrastructure", ["class", "subtype", "height"])

# ---------- 4. texturi CC0 de pe ambientCG (micșorate la 512 px) ----------
TEXTURES = [("asfalt", "asphalt"), ("pavele", "paving stones"), ("piatra_cubica", "cobblestone"),
            ("tencuiala", "plaster"), ("caramida", "bricks"), ("beton", "concrete"),
            ("tigla", "roofing tiles"), ("piatra_zid", "rock wall"), ("iarba", "grass"),
            ("pamant", "ground")]

def texturi():
    out = WORK / "texturi"
    out.mkdir(exist_ok=True)
    chosen = {}
    for name, query in TEXTURES:
        try:
            url = ("https://ambientcg.com/api/v2/full_json?type=Material&sort=Popular&limit=1&q="
                   + urllib.parse.quote(query))
            asset = json.loads(fetch(url))["foundAssets"][0]["assetId"]
            data = fetch(f"https://ambientcg.com/get?file={asset}_1K-JPG.zip")
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for member in z.namelist():
                    for suffix, short in (("_Color.jpg", "color"), ("_NormalGL.jpg", "normal")):
                        if member.endswith(suffix):
                            im = Image.open(io.BytesIO(z.read(member))).convert("RGB").resize((512, 512))
                            im.save(out / f"{name}_{short}.jpg", quality=82)
            chosen[name] = asset
            print(f"  {name}: {asset}")
        except Exception as e:
            print(f"  {name}: nu a mers ({e})")
    (out / "surse.json").write_text(json.dumps(chosen, indent=1))
    if not chosen:
        raise RuntimeError("nicio textură")

# ---------- rulare ----------
STEPS = [("Relief (Copernicus)", relief), ("Verdeață (ESA WorldCover)", verdeata),
         ("Clădiri (Overture)", cladiri), ("Parcuri și terenuri (Overture)", parcuri),
         ("Poduri și alte construcții (Overture)", poduri), ("Texturi (ambientCG)", texturi)]

results = []
for title, step in STEPS:
    print(f"\n== {title}")
    try:
        step()
        results.append((title, "OK"))
    except Exception as e:
        results.append((title, f"EROARE: {e}"))
        print("  EROARE:", e)

zpath = HERE / "cluj_date.zip"
with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(WORK.rglob("*")):
        if f.is_file() and not f.name.startswith("_"):
            z.write(f, f.relative_to(WORK))

print("\n---------- Rezumat ----------")
for title, state in results:
    print(f"{title}: {state}")
print(f"\nGata: {zpath}  ({zpath.stat().st_size/1e6:.1f} MB)")
print("Încarcă fișierul în chat. Dacă apare vreo EROARE, trimite-mi și textul de mai sus.")
