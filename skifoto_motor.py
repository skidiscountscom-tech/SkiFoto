# -*- coding: utf-8 -*-
"""
SkiFoto - motorul de procesare a pozelor (folosit de fereastra SkiFoto si din linia de comanda)
Versiune 2.2 (2026-12-03)

Categorii (dupa prefixul din SKU):
  SCHIURI          SA SF SFS SFR SC SCF SCR ST SN   1 poza  -> 7 poze
  CLAPARI          CA CC CT CN                      3 poze  -> 4 poze
  PLACI SNOWBOARD  WA WC WN W                       4 poze  -> 5 poze
  BOOTS SNOWBOARD  LS BA BC BN B                    3 poze  -> 4 poze

Rezultate (langa folderul cu poze):
  PROCESAT/<produs>/COD-1.jpg ...          pozele pentru site (optimizate, ~300 KB)
  PROCESAT_FARA_TEXT/<produs>/...          aceleasi, fara banda
  SOCIAL/INSTAGRAM/<produs>/...            1080x1350
  SOCIAL/TIKTOK/<produs>/...               1080x1920
  PENTRU_SITE_NOI.xlsx                     produsele noi de urcat pe site

Linia de comanda (pentru teste):  python skifoto_motor.py [SKU ...]
"""
import os, sys, re, io, csv, json, glob, time, html, shutil, difflib, unicodedata, traceback, datetime
import numpy as np
import cv2
from PIL import Image, ImageOps, ImageEnhance, ImageFilter, ImageDraw, ImageFont
try:                                   # poze .heic / .heif de pe iPhone
    from pillow_heif import register_heif_opener
    register_heif_opener(); HEIC = True
except Exception:
    HEIC = False
Image.MAX_IMAGE_PIXELS = 200_000_000

VERSIUNE = "2.2.0"

# ============================================================ FOLDERE SI SETARI
def folder_date():
    """Unde tine programul setarile si catalogul (nu langa .exe, ca sa nu se piarda la actualizare)."""
    if os.name == "nt":
        baza = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        baza = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        baza = os.path.join(os.path.expanduser("~"), ".config")
    p = os.path.join(baza, "SkiFoto")
    os.makedirs(p, exist_ok=True)
    return p

def folder_program():
    """Folderul cu fisierele programului (inclusiv modelul AI)."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))

SETARI_IMPLICITE = {
    "folder_poze": "",
    "folder_rezultate": "",
    "dimensiune": 1600,            # latura pozelor pentru site (px)
    "tinta_kb": 300,               # marimea tinta a unei poze pentru site
    "claritate": "normala",        # normala / puternica
    "set_fara_banda": True,
    "set_social": True,            # SOCIAL/INSTAGRAM si SOCIAL/TIKTOK
    "aprobare": "avertizari",      # avertizari = doar cele cu ⚠ asteapta; toate = toate asteapta; niciuna = direct
    "copie_completa": True,        # PROCESAT contine si produsele sarite (pozele originale)
    "sterge_sfoara": True,
    "verificare_inainte": True,
    "lungime_schi_implicita_cm": 160,
    "calitate_jpg": 92,
    "github_repo": "",
    "sari_stoc_zero": True,
    "versiune_setari": 22,
    "prefixe": {"schiuri": ["SA", "SF", "SFS", "SFR", "SC", "SCF", "SCR", "ST", "SN", "S"],
                "clapari": ["CA", "CC", "CT", "CN", "C"],
                "placi": ["WA", "WC", "WN", "W"],
                "boots": ["LS", "BA", "BC", "BN", "B"]},
}

def cale_setari():
    return os.path.join(folder_date(), "setari.json")

def incarca_setari():
    cfg = json.loads(json.dumps(SETARI_IMPLICITE))
    p = cale_setari()
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8-sig") as f:
                user = json.load(f)
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception:
            pass
    # trecerea de la 2.0 / 2.1 la 2.2: rezultate noi (PROCESAT langa folderul cu poze), poze de 1600 px
    if int(cfg.get("versiune_setari") or 0) < 22:
        if int(cfg.get("dimensiune") or 0) == 2000: cfg["dimensiune"] = 1600
        cfg["aprobare"] = "avertizari" if cfg.get("verificare_inainte", True) else "niciuna"
        if os.path.basename(os.path.normpath(cfg.get("folder_rezultate") or "")).upper() == "PROCESATE":
            cfg["folder_rezultate"] = ""
        cfg["versiune_setari"] = 22
    # prefixele noi adaugate in versiuni noi ajung si la cei cu setari vechi
    for cat, lst in SETARI_IMPLICITE["prefixe"].items():
        for pr in lst:
            if pr not in cfg["prefixe"].setdefault(cat, []):
                cfg["prefixe"][cat].append(pr)
    return cfg

def salveaza_setari(cfg):
    with open(cale_setari(), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

def folder_rezultate(cfg):
    """Folderul in care se fac PROCESAT, PROCESAT_FARA_TEXT, SOCIAL: implicit langa folderul cu poze."""
    if cfg.get("folder_rezultate"):
        return cfg["folder_rezultate"]
    if cfg.get("folder_poze"):
        return os.path.dirname(os.path.normpath(cfg["folder_poze"]))
    return ""

CFG = incarca_setari()
def configureaza(cfg):
    global CFG
    CFG = cfg

S = 2000; M = 14; G = 14
PANEL = (244, 245, 247)

# ============================================================ DECUPARE (MODEL AI LOCAL)
MODEL_NUME = "isnet-general-use.onnx"
MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx"

def cale_model():
    cand = [os.path.join(folder_program(), "models", MODEL_NUME),
            os.path.join(folder_date(), "models", MODEL_NUME),
            os.path.join(os.path.expanduser("~"), ".u2net", MODEL_NUME),
            os.path.join(os.path.expanduser("~"), ".rembg", "models", "isnet-general-use", MODEL_NUME)]
    for c in cand:
        if os.path.exists(c) and os.path.getsize(c) > 1_000_000:
            return c
    return None

def descarca_model(progres=None):
    """Doar daca modelul nu a venit cu programul (instalare manuala)."""
    import urllib.request
    dest = os.path.join(folder_date(), "models", MODEL_NUME)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    with urllib.request.urlopen(MODEL_URL, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0); citit = 0
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b); citit += len(b)
            if progres and total: progres(citit / total)
    os.replace(tmp, dest)
    return dest

_SESS = None
def sesiune_ai():
    global _SESS
    if _SESS is None:
        import onnxruntime as ort
        p = cale_model() or descarca_model()
        opt = ort.SessionOptions()
        opt.log_severity_level = 3
        _SESS = ort.InferenceSession(p, sess_options=opt, providers=["CPUExecutionProvider"])
    return _SESS

def masca_ai(rgb):
    """Masca produsului (0/255), acelasi rezultat ca rembg isnet-general-use cu post-procesare."""
    sess = sesiune_ai()
    im = np.array(rgb.convert("RGB").resize((1024, 1024), Image.LANCZOS)).astype(np.float64)
    im = im / max(im.max(), 1e-6)
    x = ((im - 0.5) / 1.0).transpose(2, 0, 1)[None].astype(np.float32)
    pred = sess.run(None, {sess.get_inputs()[0].name: x})[0][:, 0, :, :]
    ma, mi = pred.max(), pred.min()
    pred = np.squeeze((pred - mi) / max(ma - mi, 1e-9))
    m = Image.fromarray((pred * 255).astype(np.uint8), "L").resize(rgb.size, Image.LANCZOS)
    m = np.array(m)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3)))
    m = cv2.GaussianBlur(m.astype(np.float64), (17, 17), 2)
    return np.where(m < 127, 0, 255).astype(np.uint8)

def decupeaza_ai(rgb):
    a = np.array(rgb.convert("RGB")); m = masca_ai(rgb)
    out = np.dstack([np.where(m[..., None] > 0, a, 0), m]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")

# ============================================================ UTILITARE GENERALE
def incarca_simplu(path):
    """Imagine RGB; transparenta devine alb."""
    im = ImageOps.exif_transpose(Image.open(path))
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white"); bg.paste(im, mask=im.getchannel("A"))
        return bg
    return im.convert("RGB")

def incarca(path):
    """Poza sursa pregatita: marita cu AI daca e mica, culori corectate (fara tenta galbena/albastra)."""
    rgb = incarca_simplu(path)
    prag = 1600 if CFG.get("claritate") == "puternica" else 1000
    if max(rgb.size) < prag:
        try:
            rgb = mareste_ai(rgb)
        except Exception as e:
            print("Marire AI sarita:", e)
    return echilibru_alb(rgb)

def echilibru_alb(rgb):
    """Fundalul alb/gri devine neutru: corecteaza tenta data de lumina din magazin."""
    a = np.asarray(rgb).astype(np.float32)
    mic = a[::4, ::4].reshape(-1, 3)
    lum = mic.mean(1); sat = mic.max(1) - mic.min(1)
    sel = mic[(lum > 170) & (sat < 45)]
    if len(sel) < 0.03 * len(mic): return rgb
    m = sel.mean(0); g = np.clip(m.mean() / np.maximum(m, 1), 0.9, 1.1)
    if np.abs(g - 1).max() < 0.012: return rgb
    return Image.fromarray(np.clip(a * g, 0, 255).astype(np.uint8))

MODEL_MARIRE = "realesr-general-x4v3.onnx"
_SESS_MARIRE = None
def cale_model_marire():
    for c in (os.path.join(folder_program(), "models", MODEL_MARIRE), os.path.join(folder_program(), "ai", MODEL_MARIRE),
              os.path.join(folder_date(), "models", MODEL_MARIRE)):
        if os.path.exists(c): return c
    return None

def mareste_ai(rgb):
    """Dubleaza rezolutia cu Real-ESRGAN (model mic, 5 MB), pe bucati, ca sa nu umple memoria."""
    global _SESS_MARIRE
    if _SESS_MARIRE is None:
        p = cale_model_marire()
        if not p: return rgb
        import onnxruntime as ort
        o = ort.SessionOptions(); o.log_severity_level = 3
        _SESS_MARIRE = ort.InferenceSession(p, sess_options=o, providers=["CPUExecutionProvider"])
    a = np.asarray(rgb).astype(np.float32) / 255.0
    H, W = a.shape[:2]; T, P = 256, 12
    out = np.zeros((H * 2, W * 2, 3), np.float32)
    for y in range(0, H, T):
        for x in range(0, W, T):
            y0, x0 = max(y - P, 0), max(x - P, 0); y1, x1 = min(y + T + P, H), min(x + T + P, W)
            t = a[y0:y1, x0:x1].transpose(2, 0, 1)[None]
            r = _SESS_MARIRE.run(None, {_SESS_MARIRE.get_inputs()[0].name: t})[0][0].transpose(1, 2, 0)
            r = cv2.resize(r, ((x1 - x0) * 2, (y1 - y0) * 2), interpolation=cv2.INTER_AREA)
            ty, tx = (y - y0) * 2, (x - x0) * 2; hh, ww = (min(y + T, H) - y) * 2, (min(x + T, W) - x) * 2
            out[y * 2:y * 2 + hh, x * 2:x * 2 + ww] = r[ty:ty + hh, tx:tx + ww]
    return Image.fromarray((np.clip(out, 0, 1) * 255).round().astype(np.uint8))

# ============================================================ CLARITATE SI SALVARE PENTRU SITE
def claritate_finala(im):
    """Contrast local (doar pe produs, fundalul alb ramane alb) + claritate pe margini."""
    puternic = CFG.get("claritate") == "puternica"
    a = np.asarray(im.convert("RGB"))
    lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB)
    L2 = cv2.createCLAHE(clipLimit=2.0 if puternic else 1.3, tileGridSize=(8, 8)).apply(lab[..., 0])
    produs = (a.min(2) < 236).astype(np.float32)
    produs = cv2.GaussianBlur(cv2.dilate(produs, np.ones((5, 5), np.uint8)), (0, 0), 3)
    lab[..., 0] = np.clip(lab[..., 0] * (1 - produs) + L2 * produs, 0, 255).astype(np.uint8)
    r = Image.fromarray(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB))
    return r.filter(ImageFilter.UnsharpMask(radius=1.1, percent=95 if puternic else 60, threshold=2))

def salveaza_jpg(im, cale, latura=None, tinta_kb=None, calitate=90, clar=True):
    """Redimensioneaza, clarifica si comprima pana la marimea tinta (calitatea scade doar cat e nevoie)."""
    if latura and im.width != latura:
        im = im.resize((latura, round(im.height * latura / im.width)), Image.LANCZOS)
    if clar: im = claritate_finala(im)
    im = im.convert("RGB"); date = None
    for q in ((calitate, 88, 85, 82, 79, 76, 73, 70, 67, 64) if tinta_kb else (calitate,)):
        b = io.BytesIO(); im.save(b, "JPEG", quality=q, optimize=True, progressive=True)
        date = b.getvalue()
        if not tinta_kb or len(date) <= tinta_kb * 1024: break
    with open(cale, "wb") as f: f.write(date)

def _font_potrivit(text, lat_max, marime, bold=True):
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    while marime > 18:
        f = font(marime, bold)
        if d.textlength(text, font=f) <= lat_max: return f
        marime -= 2
    return font(marime, bold)

def imagine_social(im, W, H, titlu, subtitlu):
    """Poza pentru Instagram (1080x1350) sau TikTok/story (1080x1920): produsul in mijloc, textul sus, site-ul jos."""
    c = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(c)
    p = im.convert("RGB").resize((W, W), Image.LANCZOS)
    sus = (H - W) // 2; c.paste(p, (0, sus))
    inchis = (0x1A, 0x23, 0x7E); bleu = (0x15, 0x65, 0xC0)
    mare = H >= 1900
    ft = _font_potrivit(titlu, W - 80, 64 if mare else 44)
    fs = _font_potrivit(subtitlu, W - 80, 46 if mare else 32, bold=False)
    if titlu:
        y = sus // 2 - (40 if (subtitlu and mare) else (20 if subtitlu else 0))
        d.text((W // 2, y), titlu, font=ft, fill=inchis, anchor="mm")
        if subtitlu: d.text((W // 2, y + (70 if mare else 42)), subtitlu, font=fs, fill=bleu, anchor="mm")
    fj = font(52 if mare else 34)
    yj = sus + W + (H - sus - W) // 2
    d.text((W // 2, yj), "SKIDISCOUNTS.COM", font=fj, fill=inchis, anchor="mm")
    return c

def strans(o, prag=40):
    bb = o.getchannel("A").point(lambda v: 255 if v > prag else 0).getbbox()
    return o.crop(bb) if bb else o

def imbunatateste(o, contrast=1.1, culoare=1.0, claritate=1.25):
    al = o.getchannel("A"); p = o.convert("RGB")
    p = ImageEnhance.Contrast(p).enhance(contrast)
    if culoare != 1.0: p = ImageEnhance.Color(p).enhance(culoare)
    p = ImageEnhance.Sharpness(p).enhance(claritate)
    r = p.convert("RGBA"); r.putalpha(al); return r

def decupeaza_auto(rgb):
    """Daca poza vine deja pe alb (PhotoRoom) pastreaza produsul intreg; altfel AI."""
    a = np.array(rgb); hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    wh = ((hsv[..., 2] > 238) & (hsv[..., 1] < 18)).astype(np.uint8)
    border = np.concatenate([wh[0], wh[-1], wh[:, 0], wh[:, -1]])
    if border.mean() > 0.6:
        n, lb = cv2.connectedComponents(wh)
        edge = np.unique(np.concatenate([lb[0], lb[-1], lb[:, 0], lb[:, -1]]))
        bg = np.isin(lb, edge[edge > 0])
        alpha = cv2.GaussianBlur(np.where(bg, 0, 255).astype(np.uint8), (3, 3), 0)
        o = rgb.convert("RGBA"); o.putalpha(Image.fromarray(alpha)); return o
    return decupeaza_ai(rgb)

def culoare_dominanta(o):
    px = np.array(o); px = px[px[..., 3] > 200][:, :3]
    if len(px) == 0: return (34, 34, 38)
    hsv = cv2.cvtColor(px[None].astype(np.uint8), cv2.COLOR_RGB2HSV)[0]
    sat = px[(hsv[:, 1] > 110) & (hsv[:, 2] > 70)]
    if len(sat) < 0.04 * len(px): return (34, 34, 38)
    _, lb, ct = cv2.kmeans(sat.astype(np.float32), 3, None,
                           (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0), 3, cv2.KMEANS_PP_CENTERS)
    c = ct[np.bincount(lb.ravel()).argmax()]
    h, s_, v = cv2.cvtColor(np.uint8([[c]]), cv2.COLOR_RGB2HSV)[0, 0]
    return tuple(int(x) for x in cv2.cvtColor(np.uint8([[[h, max(int(s_), 150), min(int(v), 190)]]]), cv2.COLOR_HSV2RGB)[0, 0])

_FONTURI = {}
def font(marime, bold=True):
    k = (marime, bold)
    if k in _FONTURI: return _FONTURI[k]
    cand = (["arialbd.ttf", "C:/Windows/Fonts/arialbd.ttf", "segoeuib.ttf",
             "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
             "/System/Library/Fonts/Helvetica.ttc", "DejaVuSans-Bold.ttf",
             "/usr/share/fonts/opentype/inter/Inter-Bold.otf"] if bold else
            ["arial.ttf", "C:/Windows/Fonts/arial.ttf", "segoeui.ttf",
             "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
             "/System/Library/Fonts/Helvetica.ttc", "DejaVuSans.ttf",
             "/usr/share/fonts/opentype/inter/Inter-Medium.otf"])
    f = None
    for c in cand:
        try: f = ImageFont.truetype(c, marime); break
        except Exception: pass
    if f is None: f = ImageFont.load_default(size=marime)
    _FONTURI[k] = f; return f

BANDA_H = 130
def deseneaza_banda(c, text, sku, col):
    d = ImageDraw.Draw(c); yb = S - M - BANDA_H
    d.rounded_rectangle((M, yb, S - M, S - M), radius=18, fill=col)
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]; tc = "white" if lum < 160 else (20, 20, 20)
    f = font(58); mx = S - 2 * M - 300
    while d.textlength(text, font=f) > mx and f.size > 30: f = font(f.size - 2)
    d.text((M + 44, yb + BANDA_H // 2), text, font=f, fill=tc, anchor="lm")
    d.text((S - M - 44, yb + BANDA_H // 2), sku, font=font(40, False), fill=tc, anchor="rm")

def inaltime_utila(cu_text):
    return S - 2 * M - ((BANDA_H + G) if cu_text else 0)

def potriveste(o, w, h, f=0.96):
    s = min(w * f / o.width, h * f / o.height)
    return o.resize((max(1, int(o.width * s)), max(1, int(o.height * s))), Image.LANCZOS)

def sageata(d, x0, y0, x1, y1, col, wd=6, head=34):
    a = np.arctan2(y1 - y0, x1 - x0); bx = x1 - head * np.cos(a); by = y1 - head * np.sin(a)
    d.line((x0, y0, bx, by), fill=col, width=wd)
    d.polygon([(x1, y1), (bx + head * .5 * np.sin(a), by - head * .5 * np.cos(a)),
               (bx - head * .5 * np.sin(a), by + head * .5 * np.cos(a))], fill=col)

def umbra(c, x0, x1, y):
    sh = Image.new("L", (S, S), 0)
    ImageDraw.Draw(sh).ellipse((x0, y - 16, x1, y + 18), fill=90)
    c.paste(Image.new("RGB", (S, S), (60, 60, 70)), (0, 0), sh.filter(ImageFilter.GaussianBlur(16)))

def poza_simpla(o, text=None, sku="", col=(34, 34, 38), taiat_jos=False, taiat_sus=False):
    """Produs pe patrat alb. Prim-planurile taiate de cadru se lipesc de margine, fara umbra."""
    Hc = inaltime_utila(bool(text)); c = Image.new("RGB", (S, S), "white")
    if taiat_jos:
        s = min((S - 2 * M) * 0.97 / o.width, (Hc + M) / o.height)
    else:
        f = 0.97 if taiat_sus else 0.94
        s = min((S - 2 * M) * f / o.width, Hc * f / o.height)
    r = o.resize((int(o.width * s), int(o.height * s)), Image.LANCZOS); x = (S - r.width) // 2
    if taiat_jos: y = (M + Hc - r.height) if text else (S - r.height)
    elif taiat_sus: y = 0
    else:
        y = M + (Hc - r.height) // 2
        umbra(c, x + int(r.width * .06), x + int(r.width * .94), y + r.height)
    c.paste(r, (x, y), r)
    if text: deseneaza_banda(c, text, sku, col)
    return c

def sterge_sfoara(rgb):
    """Sfoara turcoaz care leaga perechea: doar in treimea de sus a pozei."""
    im = np.array(rgb); H = im.shape[0]; hsv = cv2.cvtColor(im, cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] >= 68) & (hsv[..., 0] <= 92) & (hsv[..., 1] > 35) & (hsv[..., 2] > 110)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, lb, st, cen = cv2.connectedComponentsWithStats(cv2.dilate(m, np.ones((9, 9), np.uint8)))
    keep = np.zeros_like(m)
    for i in range(1, n):
        if st[i, 4] > 400 and cen[i][1] < 0.33 * H: keep[lb == i] = 1
    keep &= m
    weak = ((hsv[..., 0] >= 62) & (hsv[..., 0] <= 96) & (hsv[..., 1] > 22) & (hsv[..., 2] > 45)).astype(np.uint8)
    for _ in range(6): keep = keep | (cv2.dilate(keep, np.ones((9, 9), np.uint8)) & weak)
    keep = cv2.dilate(keep, np.ones((9, 9), np.uint8))
    if not keep.any(): return rgb, 0
    return Image.fromarray(cv2.inpaint(im, keep * 255, 9, cv2.INPAINT_TELEA)), int(keep.sum())

# ============================================================ SCHIURI
def schi_decupaj(rgb):
    """Decupeaza perechea; scoate peretele ramas intre schiuri (doar la poze nefacute in studio)."""
    a_rgb = np.array(rgb); cut = np.array(decupeaza_ai(rgb)); a = cut[..., 3].copy()
    bgv = a_rgb[a < 10].reshape(-1, 3)
    studio = len(bgv) and bgv.mean() > 245 and bgv.std() < 6
    if not studio and len(bgv) > 1000:
        bgpx = bgv.astype(np.float32)
        bgpx = bgpx[np.random.default_rng(0).choice(len(bgpx), min(40000, len(bgpx)), replace=False)]
        _, _, cent = cv2.kmeans(bgpx, 5, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0), 3, cv2.KMEANS_PP_CENTERS)
        d = np.min(np.stack([np.abs(a_rgb.astype(np.float32) - c).sum(2) for c in cent]), 0)
        hsv = cv2.cvtColor(a_rgb, cv2.COLOR_RGB2HSV)
        raw = ((d < 40) & (hsv[..., 1] < 45)).astype(np.uint8)
        core = cv2.morphologyEx(((a > 40) & (raw == 0)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        left = np.maximum.accumulate(core, axis=1); right = np.maximum.accumulate(core[:, ::-1], axis=1)[:, ::-1]
        raw &= (left & right).astype(np.uint8)
        seed = cv2.morphologyEx(raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        bg = (a < 10).astype(np.uint8); n, lab = cv2.connectedComponents(seed); keep = np.zeros_like(seed)
        for t in np.unique(lab[(cv2.dilate(bg, np.ones((5, 5), np.uint8)) > 0) & (seed > 0)]):
            if t: keep[lab == t] = 1
        close = ((d < 28) & (hsv[..., 1] < 40)).astype(np.uint8)
        for _ in range(40):
            nxt = cv2.dilate(keep, np.ones((3, 3), np.uint8)) & close
            if (nxt | keep).sum() == keep.sum(): break
            keep = nxt | keep
        a[keep > 0] = 0
    cut[..., 3] = a
    o = Image.fromarray(cut)
    o = imbunatateste(o, 1.1 if studio else 1.15, 1.0 if studio else 1.08, 1.3)
    return strans(o)

def schi_imparte(o):
    A = np.array(o)[..., 3] > 40; h, w = A.shape; cen = []
    for y in range(h):
        xs = np.nonzero(A[y])[0]
        if len(xs) < 2: continue
        mid = (xs[0] + xs[-1]) / 2; gi = np.nonzero(np.diff(xs) > 2)[0]
        c = [(xs[i] + xs[i + 1]) / 2 for i in gi if abs((xs[i] + xs[i + 1]) / 2 - mid) < w * 0.2]
        if c: cen.append((y, min(c, key=lambda v: abs(v - mid))))
    if len(cen) < 10:
        return o, None
    yy, cc = zip(*cen); k, q = np.polyfit(yy, cc, 1)
    split = (k * np.arange(h) + q).astype(int); L = np.arange(w)[None, :] < split[:, None]
    src = np.array(o); l = src.copy(); r = src.copy(); l[~L, 3] = 0; r[L, 3] = 0
    return strans(Image.fromarray(l)), strans(Image.fromarray(r))

def indreapta(o):
    A = np.array(o)[..., 3] > 40; h = A.shape[0]
    yv = [y for y in range(int(.05 * h), int(.95 * h), 3) if A[y].any()]
    cx = [np.nonzero(A[y])[0].mean() for y in yv]
    ang = np.degrees(np.arctan(np.polyfit(yv, cx, 1)[0]))
    r = o.rotate(-ang, expand=True, resample=Image.BICUBIC)
    return strans(r, 60), ang

def pereche_distantata(o, gap):
    """Desparte schiurile si le aseaza la aceeasi distanta pe toata lungimea bucatii."""
    A = np.array(o)[..., 3] > 40; h, w = A.shape; cen = []
    for y in range(h):
        xs = np.nonzero(A[y])[0]
        if len(xs) < 2: cen.append(None); continue
        mid = (xs[0] + xs[-1]) / 2; gi = np.nonzero(np.diff(xs) > 2)[0]
        cand = [(abs((xs[i] + xs[i + 1]) / 2 - mid), (xs[i] + xs[i + 1]) / 2) for i in gi if abs((xs[i] + xs[i + 1]) / 2 - mid) < w * 0.2]
        cen.append(min(cand)[1] if cand else None)
    ys = [y for y, c in enumerate(cen) if c is not None]
    if len(ys) < 10: return o
    k, q = np.polyfit(ys, [cen[y] for y in ys], 1)
    split = (k * np.arange(h) + q).astype(int); Lm = np.arange(w)[None, :] < split[:, None]
    src = np.array(o); left = src.copy(); right = src.copy(); left[~Lm, 3] = 0; right[Lm, 3] = 0
    gaps = []
    for y in range(0, h, 4):
        lx = np.nonzero(left[y, :, 3] > 40)[0]; rx = np.nonzero(right[y, :, 3] > 40)[0]
        if len(lx) and len(rx): gaps.append(rx.min() - lx.max())
    if not gaps: return o
    shift = int(gap - np.median(gaps))
    out = np.zeros((h, w + max(shift, 0), 4), np.uint8); out[:, :w] = left
    R = Image.fromarray(right); O = Image.fromarray(out)
    if shift >= 0: O.alpha_composite(R, (shift, 0))
    else: O.alpha_composite(R.crop((-shift, 0, w, h)), (0, 0))
    return strans(O)

def proceseaza_schiuri(sku, poze, info):
    raport = []
    src = poze.get(1) or poze.get(0)
    if src is None: return None, ["Lipsă poza cu schiurile (SKU.1)"]
    cm = info.get("lungime")
    if not cm:
        cm = CFG["lungime_schi_implicita_cm"]; raport.append(f"Lungime lipsă: folosit {cm} cm (verifică vârful, legăturile și coada)")
    cm = float(cm)
    front = schi_decupaj(incarca(src))
    arr = np.array(front); a = arr[..., 3]
    lab = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2LAB)
    if lab[..., 0][a > 200].mean() < 120:          # contrast local doar pe schiuri inchise
        lab[..., 0] = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8)).apply(lab[..., 0])
        arr[..., :3] = np.where(a[..., None] > 0, cv2.cvtColor(lab, cv2.COLOR_LAB2RGB), arr[..., :3])
    front = Image.fromarray(arr)
    left, right = schi_imparte(front)
    if right is not None:
        left, _ = indreapta(left); right, _ = indreapta(right)
        GAP = int(2.0 * max(left.height, right.height) / cm)
        def corp(o):
            A = np.array(o)[..., 3] > 40; w = A.sum(1); w = w[w > 0]
            return np.percentile(w, 90), np.median([np.nonzero(r)[0].mean() for r in A[::5] if r.any()])
        bl, cl = corp(left); br, cr = corp(right); xr = int(cl + bl / 2 + br / 2 + GAP - cr)
        pair = Image.new("RGBA", (max(left.width, xr + right.width), max(left.height, right.height)), (0, 0, 0, 0))
        pair.alpha_composite(left, (0, 0)); pair.alpha_composite(right, (xr, 0)); front = pair
    else:
        raport.append("Nu am putut separa cele două schiuri")
        GAP = int(2.0 * front.height / cm)
    pxcm = front.height / cm
    A = np.array(front.getchannel("A")) > 40; wr = A.sum(1)
    b0 = int((0.57 * cm + 15) * pxcm); z = np.arange(max(0, b0 - int(10 * pxcm)), min(len(wr), b0 + int(10 * pxcm)))
    b = int(z[np.argmax(wr[z])]) if len(z) else b0
    def seg(y0, y1):
        s_ = front.crop((0, max(0, int(y0)), front.width, min(front.height, int(y1)))); return strans(s_)
    GAPP = int(1.5 * pxcm)
    COL = culoare_dominanta(front)
    text = info.get("text")

    def d1(cu_text):
        Hc = inaltime_utila(cu_text); pw = (S - 2 * M - 2 * G) // 3; best = None
        for seg_cm in range(60, 75, 2):
            sp = seg_cm * pxcm; st0 = b - 44 * pxcm
            parts = [pereche_distantata(seg(0, sp), GAPP), pereche_distantata(seg(st0, st0 + sp), GAPP),
                     pereche_distantata(seg(front.height - sp, front.height), GAPP)]
            sc = min(min(pw * 0.97 / o.width, Hc * 0.98 / o.height) for o in parts)
            fill = (max(o.height for o in parts) * sc / Hc) * (max(o.width for o in parts) * sc / pw)
            if best is None or fill > best[0]: best = (fill, parts, sc)
        _, parts, sc = best
        c = Image.new("RGB", (S, S), "white"); d = ImageDraw.Draw(c)
        for i, o in enumerate(parts):
            x = M + i * (pw + G); d.rounded_rectangle((x, M, x + pw, M + Hc), radius=18, fill=PANEL)
            r = o.resize((int(o.width * sc), int(o.height * sc)), Image.LANCZOS)
            c.paste(r, (x + (pw - r.width) // 2, M + (Hc - r.height) // 2), r)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def bc4(cu_text):
        Hc = inaltime_utila(cu_text); sc = Hc * 0.98 / front.height
        P = front.resize((int(front.width * sc), int(front.height * sc)), Image.LANCZOS)
        c = Image.new("RGB", (S, S), "white"); d = ImageDraw.Draw(c)
        px0 = (S - P.width) // 2; py0 = M + (Hc - P.height) // 2; c.paste(P, (px0, py0), P)
        sw_ = (S - 2 * M - P.width - 2 * 70) // 2; lh = (Hc - G) // 2
        AP = np.array(P.getchannel("A")) > 40
        for side, y, ycm in [("L", M, 18), ("L", M + lh + G, cm - 18), ("R", M, b / pxcm - 34), ("R", M + lh + G, b / pxcm + 4)]:
            x = M if side == "L" else S - M - sw_
            zh = 40 * pxcm; zw = zh * sw_ / lh; yc = ycm * pxcm
            box = (int(front.width / 2 - zw / 2), int(yc - zh / 2), int(front.width / 2 + zw / 2), int(yc + zh / 2))
            z_ = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), PANEL + (255,))
            part = front.crop((max(0, box[0]), max(0, box[1]), min(front.width, box[2]), min(front.height, box[3])))
            z_.alpha_composite(part, (max(0, -box[0]), max(0, -box[1])))
            z_ = z_.resize((sw_, lh), Image.LANCZOS).convert("RGB")
            rr = int(min(sw_, lh) * .12); mk = Image.new("L", (sw_, lh), 0)
            ImageDraw.Draw(mk).rounded_rectangle((0, 0, sw_ - 1, lh - 1), radius=rr, fill=255)
            c.paste(z_, (x, y), mk); d.rounded_rectangle((x, y, x + sw_, y + lh), radius=rr, outline=COL, width=9)
            my = py0 + int(yc * sc); row = AP[int(np.clip(my - py0, 0, AP.shape[0] - 1))]; xs = np.nonzero(row)[0]
            ex = (px0 + xs.min() - 14) if side == "L" else (px0 + xs.max() + 14)
            sageata(d, x + sw_ if side == "L" else x, int(np.clip(my, y + 50, y + lh - 50)), ex, my, COL)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def diagonala(cu_text):
        Hc = inaltime_utila(cu_text); Wc = S - 2 * M; best = None
        for ang in range(30, 61):
            r = strans(front.rotate(-ang, expand=True, resample=Image.BICUBIC))
            s_ = min(Wc * .97 / r.width, Hc * .97 / r.height)
            if best is None or s_ > best[0]: best = (s_, r)
        s_, r = best; r = r.resize((int(r.width * s_), int(r.height * s_)), Image.LANCZOS)
        c = Image.new("RGB", (S, S), "white"); x = M + (Wc - r.width) // 2; y = M + (Hc - r.height) // 2
        sh = Image.new("L", (S, S), 0); sh.paste(r.getchannel("A").point(lambda v: 90 if v > 40 else 0), (x + 14, y + 18))
        c.paste(Image.new("RGB", (S, S), (60, 60, 70)), (0, 0), sh.filter(ImageFilter.GaussianBlur(14)))
        c.paste(r, (x, y), r)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def singur(o, f):
        s_ = min(S * f / o.width, S * f / o.height); r = o.resize((int(o.width * s_), int(o.height * s_)), Image.LANCZOS)
        c = Image.new("RGB", (S, S), "white"); c.paste(r, ((S - r.width) // 2, (S - r.height) // 2), r); return c

    varf = singur(pereche_distantata(seg(0, b - 40 * pxcm), GAP), .94)
    leg = singur(pereche_distantata(seg(b - 44 * pxcm, b + 22 * pxcm), GAP), .94)
    coada = singur(pereche_distantata(seg(b - 5 * pxcm, front.height), GAP), .94)
    fata = singur(front, .96)
    cu = [d1(True), bc4(True), varf, leg, coada, diagonala(True), fata]
    fara = [d1(False), bc4(False), varf, leg, coada, diagonala(False), fata]
    return (cu, fara), raport

# ============================================================ CLAPARI SI BOOTS
ZONE_CLAPARI = [("liner", 0.68, 0.10, 0.42), ("catarame", 0.52, 0.37, 0.72), ("manseta", 0.84, 0.60, 0.34)]
ZONE_BOOTS = [("siret", 0.48, 0.30, 0.42), ("logo", 0.66, 0.70, 0.62), ("talpa", 0.78, 0.93, 0.42)]

def proceseaza_incaltaminte(sku, poze, info, zone, varf_dreapta=False, inverseaza_fata_spate=False):
    raport = []
    if poze.get(0) is None: return None, ["Lipsă poza laterală (SKU.jpg)"]
    if varf_dreapta:           # lateral fotografiat invers: zonele lupelor se oglindesc, produsul ramane neintors
        zone = [(n, 1 - fx, fy, fw) for n, fx, fy, fw in zone]
    def pregateste(p):
        rgb = incarca(p)
        if CFG["sterge_sfoara"]:
            rgb, n = sterge_sfoara(rgb)
        return rgb
    def taie(p): return strans(imbunatateste(decupeaza_ai(pregateste(p))))
    lat = taie(poze[0]); COL = culoare_dominanta(lat); text = info.get("text")
    bw, bh = lat.size

    def principala(cu_text):
        Hc = inaltime_utila(cu_text); s_ = min((S - 2 * M) * 0.96 / bw, Hc * 0.96 / bh)
        B = lat.resize((int(bw * s_), int(bh * s_)), Image.LANCZOS)
        c = Image.new("RGB", (S, S), "white"); x = (S - B.width) // 2; y = M + (Hc - B.height) // 2
        umbra(c, x + int(B.width * .06), x + int(B.width * .94), y + B.height); c.paste(B, (x, y), B)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def lupe(cu_text):
        Hc = inaltime_utila(cu_text); lw = int((S - 2 * M) * 0.58)
        sc = min((lw - 40) / bw, Hc * 0.98 / bh); B = lat.resize((int(bw * sc), int(bh * sc)), Image.LANCZOS)
        c = Image.new("RGB", (S, S), "white"); d = ImageDraw.Draw(c)
        bx0 = M + (lw - B.width) // 2; by0 = M + (Hc - B.height) // 2
        n = len(zone); rx = M + lw + 70; rw = S - M - rx; rh = (Hc - (n - 1) * G) // n
        AB = np.array(B.getchannel("A")) > 40
        for i, (_, fx, fy, fw) in enumerate(zone):
            y = M + i * (rh + G); zw = fw * bw; zh = zw * rh / rw
            cx = np.clip(fx * bw, zw / 2, bw - zw / 2); cy = np.clip(fy * bh, zh / 2, bh - zh / 2)
            box = (int(cx - zw / 2), int(cy - zh / 2), int(cx + zw / 2), int(cy + zh / 2))
            z_ = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), PANEL + (255,)); z_.alpha_composite(lat.crop(box))
            z_ = z_.resize((rw, rh), Image.LANCZOS).convert("RGB")
            rr = int(min(rw, rh) * .12); mk = Image.new("L", (rw, rh), 0)
            ImageDraw.Draw(mk).rounded_rectangle((0, 0, rw - 1, rh - 1), radius=rr, fill=255)
            c.paste(z_, (rx, y), mk); d.rounded_rectangle((rx, y, rx + rw, y + rh), radius=rr, outline=COL, width=9)
            ty = by0 + int(fy * bh * sc); row = AB[int(np.clip(ty - by0, 0, AB.shape[0] - 1))]; xs = np.nonzero(row)[0]
            tx = bx0 + (xs.max() + 14 if len(xs) else B.width)
            sageata(d, rx, int(np.clip(ty, y + 40, y + rh - 40)), tx, ty, COL)
        c.paste(B, (bx0, by0), B)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    rez_cu = [principala(True), lupe(True)]; rez_fara = [principala(False), lupe(False)]
    ordine = ((1, "spate"), (2, "față")) if inverseaza_fata_spate else ((2, "spate"), (1, "față"))
    for idx, nume in ordine:
        if poze.get(idx) is None:
            raport.append(f"Lipsă poza {nume} (SKU.{idx}.jpg)"); continue
        p = poza_simpla(taie(poze[idx])); rez_cu.append(p); rez_fara.append(p)
    return (rez_cu, rez_fara), raport

# ============================================================ PLACI SNOWBOARD
def placa_legaturi(B):
    bw, bh = B.size; A = np.array(B.getchannel("A")) > 40; yy = np.arange(bh)
    L = np.array([np.nonzero(r)[0].min() if r.any() else 0 for r in A])
    R = np.array([np.nonzero(r)[0].max() if r.any() else 0 for r in A])
    def iesire(e, sign):
        ok = (yy > .04 * bh) & (yy < .96 * bh)
        for _ in range(6):
            cf = np.polyfit(yy[ok], e[ok], 4); res = sign * (e - np.polyval(cf, yy))
            ok = ok & (res < max(3, 2 * res[ok].std()))
        return res
    pr = np.maximum(iesire(R, 1), iesire(L, -1)); rows = np.nonzero(pr > 0.05 * bw)[0]; segs = []
    if len(rows):
        st = rows[0]; pv = rows[0]
        for r in rows[1:]:
            if r - pv > 25: segs.append((st, pv)); st = r
            pv = r
        segs.append((st, pv))
    return sorted(sorted(segs, key=lambda s: s[1] - s[0])[-2:])

PLACI_ROLURI = {"intreaga": 1, "nose": 0, "legaturi": 2, "talpa": 3}

def proceseaza_placi(sku, poze, info, roluri=None):
    """roluri: ce numar de poza are fiecare rol (implicit 1=placa intreaga, 0=nose, 2=legaturi, 3=talpa)."""
    raport = []; rl = dict(PLACI_ROLURI); rl.update(roluri or {})
    P = lambda rol: poze.get(rl[rol])
    if P("intreaga") is None: return None, [f"Lipsă poza cu placa întreagă (SKU.{rl['intreaga']}.jpg)"]
    text = info.get("text")
    B = strans(imbunatateste(decupeaza_ai(incarca(P("intreaga")))))
    A = np.array(B.getchannel("A")) > 40; ys = np.arange(int(.05 * A.shape[0]), int(.95 * A.shape[0]), 4)
    k = np.polyfit(ys, [np.nonzero(A[y])[0].mean() for y in ys], 1)[0]
    B = strans(B.rotate(-np.degrees(np.arctan(k)), expand=True, resample=Image.BICUBIC), 60); bw, bh = B.size
    COL = culoare_dominanta(B); segs = placa_legaturi(B)
    if len(segs) < 2: raport.append("Legăturile nu au fost găsite sigur; verifică lupele")
    f1 = (segs[0][0] + segs[0][1]) / 2 if segs else .33 * bh
    f2 = (segs[-1][0] + segs[-1][1]) / 2 if len(segs) > 1 else .66 * bh

    def diagonala(cu_text):
        Hc = inaltime_utila(cu_text); best = None
        for ang in range(30, 61):
            r = strans(B.rotate(-ang, expand=True, resample=Image.BICUBIC))
            s_ = min((S - 2 * M) * .97 / r.width, Hc * .97 / r.height)
            if best is None or s_ > best[0]: best = (s_, r)
        r = potriveste(best[1], S - 2 * M, Hc, 0.97); c = Image.new("RGB", (S, S), "white")
        x = (S - r.width) // 2; y = M + (Hc - r.height) // 2
        sh = Image.new("L", (S, S), 0); sh.paste(r.getchannel("A").point(lambda v: 90 if v > 40 else 0), (x + 14, y + 18))
        c.paste(Image.new("RGB", (S, S), (60, 60, 70)), (0, 0), sh.filter(ImageFilter.GaussianBlur(14))); c.paste(r, (x, y), r)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def lupe(cu_text):
        Hc = inaltime_utila(cu_text); c = Image.new("RGB", (S, S), "white"); d = ImageDraw.Draw(c)
        Pp = potriveste(B, S, Hc, 0.98); px0 = (S - Pp.width) // 2; py0 = M + (Hc - Pp.height) // 2; c.paste(Pp, (px0, py0), Pp)
        scP = Pp.height / bh; sw_ = (S - 2 * M - Pp.width - 2 * 60) // 2; lh = (Hc - G) // 2
        AP = np.array(Pp.getchannel("A")) > 40
        for side, y, yc in [("L", M, 0.11 * bh), ("L", M + lh + G, 0.89 * bh), ("R", M, f1), ("R", M + lh + G, f2)]:
            x = M if side == "L" else S - M - sw_; zw = bw * 1.08; zh = zw * lh / sw_
            yc = np.clip(yc, zh / 2, bh - zh / 2); box = (int(bw / 2 - zw / 2), int(yc - zh / 2), int(bw / 2 + zw / 2), int(yc + zh / 2))
            z_ = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), PANEL + (255,))
            z_.alpha_composite(B.crop((max(0, box[0]), box[1], min(bw, box[2]), box[3])), (max(0, -box[0]), 0))
            z_ = z_.resize((sw_, lh), Image.LANCZOS).convert("RGB")
            rr = int(min(sw_, lh) * .12); mk = Image.new("L", (sw_, lh), 0)
            ImageDraw.Draw(mk).rounded_rectangle((0, 0, sw_ - 1, lh - 1), radius=rr, fill=255)
            c.paste(z_, (x, y), mk); d.rounded_rectangle((x, y, x + sw_, y + lh), radius=rr, outline=COL, width=9)
            my = py0 + int(yc * scP); xs = np.nonzero(AP[int(np.clip(my - py0, 0, AP.shape[0] - 1))])[0]
            ex = (px0 + xs.min() - 14) if side == "L" else (px0 + xs.max() + 14)
            sageata(d, x + sw_ if side == "L" else x, int(np.clip(my, y + 50, y + lh - 50)), ex, my, COL)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def prim_plan(p, cu_text):
        rgb = incarca(p); o = decupeaza_auto(rgb); al = o.getchannel("A")
        bb = al.point(lambda v: 255 if v > 40 else 0).getbbox() or (0, 0, rgb.width, rgb.height); H0 = rgb.height
        o = strans(imbunatateste(o))
        return poza_simpla(o, text if cu_text else None, sku, COL, taiat_jos=bb[3] >= H0 - 4, taiat_sus=bb[1] <= 4)

    def fata_talpa(cu_text, T):
        Hc = inaltime_utila(cu_text); c = Image.new("RGB", (S, S), "white"); d = ImageDraw.Draw(c); pw = (S - 2 * M - G) // 2
        sc = min(min(pw * 0.95 / o.width, Hc * 0.97 / o.height) for o in (B, T))
        for i, o in enumerate((B, T)):
            x = M + i * (pw + G); d.rounded_rectangle((x, M, x + pw, M + Hc), radius=18, fill=PANEL)
            r = o.resize((int(o.width * sc), int(o.height * sc)), Image.LANCZOS)
            c.paste(r, (x + (pw - r.width) // 2, M + (Hc - r.height) // 2), r)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    cu = [diagonala(True), lupe(True)]; fara = [diagonala(False), lupe(False)]
    if P("nose") is not None: cu.append(prim_plan(P("nose"), True)); fara.append(prim_plan(P("nose"), False))
    else: raport.append(f"Lipsă poza nose + legătura din față (SKU.{rl['nose']}.jpg)")
    if P("talpa") is not None:
        T = strans(imbunatateste(decupeaza_ai(incarca(P("talpa")))))
        cu.append(fata_talpa(True, T)); fara.append(fata_talpa(False, T))
    else: raport.append(f"Lipsă poza cu talpa (SKU.{rl['talpa']}.jpg)")
    if P("legaturi") is not None:
        p = prim_plan(P("legaturi"), False); cu.append(p); fara.append(p)
    else: raport.append(f"Lipsă poza cu legăturile (SKU.{rl['legaturi']}.jpg)")
    return (cu, fara), raport

# ============================================================ CATALOG
# cod nou: 26SA1 ; cod vechi din CRM: S99-156, C2-270, 25B1-24, 26CS3-L (codul produsului + marimea)
SKU_RE = re.compile(r"^(\d{2})?([A-Z]+)(\d+)(?:-([A-Z0-9]+))?$")

def cod_scurt(sku):
    """S99-156 -> S99 (ce apare pe banda); 26SA1 ramane 26SA1."""
    m = SKU_RE.match(sku or "")
    return sku.rsplit("-", 1)[0] if m and m.group(4) else sku

def stil_crm(sku):
    """Produs din setul vechi (CRM): poze COD-MARIME-1.jpg, -2, -3 (numarate de la 1)."""
    m = SKU_RE.match(sku or "")
    return bool(m and m.group(4))
NUME_CATEGORII = {"schiuri": "Schiuri", "clapari": "Clăpari", "placi": "Plăci snowboard", "boots": "Boots snowboard"}
POZE_NECESARE = {"schiuri": [1], "clapari": [0, 1, 2], "boots": [0, 1, 2], "placi": [0, 1, 2, 3]}
LIMITE = {"schiuri": (70, 215, "cm"), "placi": (80, 185, "cm"), "clapari": (14, 34, "mondo"), "boots": (14, 34, "mondo")}
MARCI_CUNOSCUTE = ["Rossignol", "Salomon", "Atomic", "Head", "Fischer", "Volkl", "Nordica", "Elan", "Blizzard",
                   "Dynastar", "Scott", "Burton", "Nitro", "K2", "Nidecker", "Lange", "Tecnica", "Dalbello", "Drake",
                   "Flow", "Northwave", "Deeluxe", "Raven", "Hammer", "Yes", "Scarpa", "Movement", "Kerma", "Leki",
                   "Roxa", "Rocket", "DreamScape", "Lib Tech", "Ride", "Arbor", "Jones", "Capita", "GNU", "Never Summer",
                   "Stöckli", "Kästle", "Line", "Armada", "Faction", "Black Crows", "Full Tilt", "Roxy", "DC", "ThirtyTwo",
                   "Vans", "Union", "Fischer", "Hart", "Kneissl", "Augment", "Völkl"]

CATEGORII_SARITE = ("BETE", "CASC", "CASTI", "MANUS", "CIORAP", "SOSET", "RACHET", "OCHELAR", "ACCESOR", "IMBRACAM",
                    "GEAC", "PANTALON", "RUCSAC", "HUSA", "GHIOZDAN")

def categorie_din_text(t):
    """'Schiuri Adulți Alpin' -> schiuri; 'Bețe Ski' -> 'sarit'; text necunoscut -> None."""
    n = _norm(t)
    if not n: return None
    if any(x in n for x in CATEGORII_SARITE): return "sarit"
    if "BOOTS" in n: return "boots"
    if "CLAPAR" in n: return "clapari"
    if "SCHI" in n or n.startswith("SKI"): return "schiuri"
    if "SNOWBOARD" in n or "PLACA" in n or "PLACI" in n: return "placi"
    return None

_CACHE_CAT = {"cheie": None, "cat": {}}
def _catalog_rapid():
    """Catalogul tinut in memorie; se reciteste doar cand se schimba fisierele."""
    cheie = tuple(os.path.getmtime(p) if os.path.exists(p) else 0 for p in
                  (os.path.join(folder_date(), "catalog.json"), os.path.join(folder_date(), "catalog_corecturi.json")))
    if cheie != _CACHE_CAT["cheie"]:
        _CACHE_CAT["cat"] = incarca_catalog(); _CACHE_CAT["cheie"] = cheie
    return _CACHE_CAT["cat"]

def categorie(sku, r=None):
    """Categoria produsului: din coloana Categorie a catalogului, altfel din prefixul codului."""
    m = SKU_RE.match(sku or "")
    if not m: return None
    if r is None: r = _catalog_rapid().get(sku)
    if r and r.get("categorie"):
        c = categorie_din_text(r["categorie"])
        if c == "sarit": return None
        if c: return c
    pref = m.group(2)
    for cat, lst in CFG["prefixe"].items():
        if pref in [p.upper() for p in lst]: return cat
    return None

def stoc(r):
    v = numar((r or {}).get("stoc"))
    return None if v is None else int(v)

def motiv_sarit(sku, r=None):
    """De ce nu se proceseaza un produs (None = se proceseaza)."""
    if r is None: r = _catalog_rapid().get(sku)
    if r and r.get("categorie") and categorie_din_text(r["categorie"]) == "sarit":
        return f"Categorie neprocesată ({r['categorie']})"
    if categorie(sku, r) is None: return "Prefix sau categorie neacceptată"
    if CFG.get("sari_stoc_zero", True) and r and stoc(r) == 0: return "Stoc 0"
    return None

def procesabil(sku): return motiv_sarit(sku) is None

def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]", "", s.upper())

COLOANE = {"sku": ["SKU", "COD", "CODPRODUS"], "marca": ["MARCA", "BRAND"], "model": ["MODEL"],
           "dimensiune": ["DIMENSIUNE", "MARIME", "MARIMEDIMENSIUNE", "LUNGIME", "LUNGIMECM", "MONDO"],
           "flex": ["FLEX"], "categorie": ["CATEGORIE"], "stoc": ["STOC", "STOCK", "CANTITATE"]}
ANTET_COD = ("SKU", "COD", "CODPRODUS")

def _e_antet(r): return any(_norm(c) in ANTET_COD for c in r)

def _text_celula(v):
    if v is None: return ""
    if isinstance(v, float) and v.is_integer(): v = int(v)
    s = str(v).replace("\u00a0", " ").strip()
    return re.sub(r"\s+", " ", s)

def _citeste_randuri(path):
    """Randurile foii CATALOG (xlsx) sau ale fisierului csv/tsv, ca liste de texte."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        foi = sorted(wb.worksheets, key=lambda w: 0 if _norm(w.title) == "CATALOG" else 1)
        for ws in foi:
            randuri = [[_text_celula(v) for v in r] for r in ws.iter_rows(values_only=True)]
            if any(_e_antet(r) for r in randuri[:15]):
                wb.close(); return randuri, ws.title
        wb.close()
        raise ValueError("Nu am găsit foaia cu produse (o foaie cu coloana SKU sau Cod) în fișier.")
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        txt = f.read()
    prima = txt[:5000]
    delim = max(["\t", ";", ","], key=lambda d: prima.count(d))
    return [[_text_celula(c) for c in r] for r in csv.reader(txt.splitlines(), delimiter=delim)], os.path.basename(path)

def importa_catalog(path):
    """Citeste CATALOG din MASTER sau lista CRM (xlsx sau csv) si o pastreaza in folderul programului.
    Fiecare fisier ramane separat: MASTER si CRM se completeaza unul pe altul.
    Intoarce (numar_produse, probleme)."""
    randuri, foaie = _citeste_randuri(path)
    hi = next((i for i, r in enumerate(randuri[:15]) if _e_antet(r)), None)
    if hi is None: raise ValueError("Nu am găsit rândul de antet cu coloana SKU sau Cod.")
    antet = [_norm(c) for c in randuri[hi]]; idx = {}
    for camp, nume in COLOANE.items():
        for n in nume:
            if n in antet: idx[camp] = antet.index(n); break
    lipsa = [c for c in ("sku", "marca", "model", "dimensiune") if c not in idx]
    if lipsa: raise ValueError("Lipsesc coloanele: " + ", ".join(c.upper() for c in lipsa))
    cat = {}
    for r in randuri[hi + 1:]:
        val = {k: (r[i] if i < len(r) else "") for k, i in idx.items()}
        sku = val["sku"].upper().replace(" ", "")
        if not SKU_RE.match(sku): continue
        cat[sku] = {k: v for k, v in val.items() if k != "sku"}
    if not cat: raise ValueError("Nu am găsit niciun produs în catalog.")
    surse = _citeste_surse()
    surse[os.path.basename(path)] = {"foaie": foaie, "importat": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"),
                                     "produse": cat}
    with open(os.path.join(folder_date(), "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"surse": surse}, f, ensure_ascii=False)
    probleme = []
    for sku, r in sorted(cat.items(), key=lambda kv: cheie_sku(kv[0])):
        if motiv_sarit(sku, r): continue
        for p in verifica_inregistrare(sku, r):
            probleme.append((sku, p))
    return len(cat), probleme

def _citeste_surse():
    """{fisier: {foaie, importat, produse}}; citeste si formatul vechi (un singur fisier)."""
    p = os.path.join(folder_date(), "catalog.json")
    if not os.path.exists(p): return {}
    try:
        with open(p, encoding="utf-8") as f: d = json.load(f)
    except Exception:
        return {}
    if "surse" in d: return d["surse"]
    if "produse" in d: return {d.get("fisier") or "catalog": {k: d.get(k) for k in ("foaie", "importat", "produse")}}
    return {}

def info_catalog():
    surse = _citeste_surse()
    if not surse: return None
    toate = set()
    for s in surse.values(): toate |= set(s.get("produse", {}))
    ultim = max(surse.values(), key=lambda s: datetime.datetime.strptime(s.get("importat") or "01.01.2000 00:00", "%d.%m.%Y %H:%M"))
    return {"fisier": ", ".join(surse), "importat": ultim.get("importat"), "produse": len(toate)}

def incarca_catalog():
    """Toate cataloagele importate (MASTER, CRM) + corecturile facute in program (au prioritate)."""
    cat = {}
    surse = _citeste_surse()
    for nume in sorted(surse, key=lambda n: surse[n].get("importat") or ""):
        cat.update(surse[nume].get("produse", {}))
    for sku, r in incarca_corecturi().items():
        cat[sku] = dict(cat.get(sku, {}), **r)
    return cat

def incarca_corecturi():
    p = os.path.join(folder_date(), "catalog_corecturi.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f: return json.load(f)
        except Exception:
            pass
    return {}

def salveaza_corectura(sku, campuri):
    c = incarca_corecturi(); c[sku] = dict(c.get(sku, {}), **campuri)
    with open(os.path.join(folder_date(), "catalog_corecturi.json"), "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)

def parse_dimensiune(s):
    """'151 cm' -> (151.0, 'cm'); '26.5 Mondo' / '23,5 Mondo' -> (26.5, 'mondo'); altfel (None, None)."""
    t = (s or "").strip()
    if not t or re.search(r"\d\s*-\s*\d", t): return None, None
    m = re.search(r"(\d+(?:[.,]\d+)?)", t)
    if not m: return None, None
    v = float(m.group(1).replace(",", "."))
    u = "mondo" if "MONDO" in t.upper() else ("cm" if "CM" in t.upper() else None)
    return v, u

def numar(v):
    v = (v or "").replace(",", ".").strip()
    try: return float(v)
    except ValueError: return None

def verifica_inregistrare(sku, r):
    """Probleme de date care ar strica banda sau taierea schiurilor."""
    cat_ = categorie(sku, r); pr = []
    if cat_ is None or not r: return pr
    if not (r.get("marca") or "").strip(): pr.append("Marcă lipsă")
    if not (r.get("model") or "").strip(): pr.append("Model lipsă")
    v, u = parse_dimensiune(r.get("dimensiune"))
    lo, hi, unit = LIMITE[cat_]
    if v is None:
        if cat_ in ("schiuri", "placi"): pr.append(f"Lungime necitită: „{r.get('dimensiune') or 'gol'}”")
    elif not (lo <= v <= hi):
        pr.append(f"Dimensiune suspectă: „{r.get('dimensiune')}” (aștept {lo}–{hi} {'cm' if unit == 'cm' else 'Mondo'})")
    marca = (r.get("marca") or "").strip()
    if marca and _norm(marca) not in {_norm(m) for m in MARCI_CUNOSCUTE}:
        apr = difflib.get_close_matches(_norm(marca), [_norm(m) for m in MARCI_CUNOSCUTE], n=1, cutoff=0.75)
        if apr:
            corect = next(m for m in MARCI_CUNOSCUTE if _norm(m) == apr[0])
            pr.append(f"Marcă posibil greșită: „{marca}” → {corect}?")
    return pr

def text_banda(cat_, r, sku):
    if not r: return sku, None
    nume = " ".join(x for x in (r.get("marca", ""), r.get("model", "")) if x).upper() or sku
    parti = [nume]; v, u = parse_dimensiune(r.get("dimensiune"))
    L = v if (cat_ in ("schiuri", "placi") and v and LIMITE[cat_][0] <= v <= LIMITE[cat_][1]) else None
    if cat_ in ("schiuri", "placi") and L: parti.append(f"{L:g} cm")
    if cat_ in ("clapari", "boots"):
        if v:
            parti.append(f"{v:g}".replace(".", ",") + (" Mondo" if cat_ == "clapari" else " cm"))
        elif re.search(r"\d\s*-\s*\d", r.get("dimensiune") or ""):        # interval, ex. 14-15.5 Mondo
            iv = re.sub(r"(?i)\s*mondo", "", r["dimensiune"]).replace(".", ",").strip()
            parti.append(iv + (" Mondo" if cat_ == "clapari" else " cm"))
    fx = numar(r.get("flex"))
    if cat_ == "clapari" and fx: parti.append(f"Flex {fx:g}")
    return "  ·  ".join(parti), L

def cheie_sku(sku):
    m = SKU_RE.match(sku or "")
    if not m: return (sku or "", 0, 0.0, "")
    v, _ = parse_dimensiune(m.group(4) or "")
    return (m.group(2), int(m.group(3)), v or 0.0, m.group(4) or "")

# ============================================================ POZE SI STARE PRODUSE
EXT_POZE = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")
NUME_RE = re.compile(r"^((?:\d{2})?[A-Z]+\d+)(?:-([A-Z0-9]+))?(?:[._-](\d{1,2}))?$")

def citeste_nume(stem, folder=""):
    """Numele pozei -> (cod, numar). Folderul produsului (ex. S99-156) are prioritate.
    26SA1.jpg -> (26SA1, 0); 26SA1.2.jpg -> (26SA1, 2); S99-156-1.jpg -> (S99-156, 1); 25C52-265-3 -> (25C52-265, 3)"""
    f = (folder or "").upper().replace(" ", "")
    if f and SKU_RE.match(f):
        if stem.startswith(f):
            rest = stem[len(f):]
            if rest == "": return f, 0
            m = re.fullmatch(r"[._-](\d{1,2})", rest)
            if m: return f, int(m.group(1))
        return f, None                 # orice alt nume in folderul produsului (IMG_1234, salomon-max…)
    m = NUME_RE.match(stem)
    if not m: return None, None
    baza, mar, idx = m.group(1), m.group(2), m.group(3)
    if mar and idx is None and mar.isdigit() and len(mar) == 1:     # 26SA1-2 = poza 2, nu marimea 2
        mar, idx = None, mar
    return (f"{baza}-{mar}" if mar else baza), int(idx or 0)
FOLDER_VERIFICARE = "_IN_VERIFICARE"
FOLDER_SITE = "PROCESAT"; FOLDER_SITE_FT = "PROCESAT_FARA_TEXT"; FOLDER_SOCIAL = "SOCIAL"
FOLDERE_IGNORATE = {"PROCESATE", "PROCESAT", "PROCESAT_FARA_TEXT", "FARA_TEXT", "SOCIAL", "INSTAGRAM", "TIKTOK",
                    FOLDER_VERIFICARE.upper()}

def _ora_poza(p):
    """Ora fotografierii (EXIF), altfel data fisierului: pozele fara numar se iau in ordinea in care au fost facute."""
    try:
        ex = Image.open(p).getexif()
        v = ex.get(36867) or ex.get_ifd(0x8769).get(36867) or ex.get(306)
        if v: return str(v)
    except Exception:
        pass
    try: return datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y:%m:%d %H:%M:%S")
    except Exception: return ""

def gaseste_poze(folder, iesire, fisiere=None):
    """Grupeaza pozele pe SKU. Intoarce (grupuri, nume_gresite)."""
    grupuri = {}; gresite = []
    if fisiere is None:
        fisiere = glob.glob(os.path.join(folder, "**", "*"), recursive=True)
    fara_numar = []
    for p in sorted(fisiere):
        if any(x.upper() in FOLDERE_IGNORATE for x in os.path.normpath(p).split(os.sep)[:-1]): continue
        if os.path.splitext(p)[1].lower() not in EXT_POZE: continue
        stem = os.path.splitext(os.path.basename(p))[0].upper().replace(" ", "")
        fold = os.path.basename(os.path.dirname(p)).upper().replace(" ", "")
        sku, idx = citeste_nume(stem, fold)
        if not sku:
            gresite.append(p); continue
        if idx is None:                           # nume oarecare in folderul produsului: numerotez dupa ora pozei
            fara_numar.append((sku, p)); continue
        try:
            rel = os.path.relpath(os.path.dirname(p), folder) if folder else "."
        except ValueError:
            rel = "."
        parti = [] if rel == "." or rel.startswith("..") else rel.split(os.sep)
        if parti and parti[-1].upper() == sku: parti = parti[:-1]      # folder propriu al produsului
        g = grupuri.setdefault(sku, {"poze": {}, "rel": os.path.join(*parti) if parti else "", "auto": stil_crm(sku)})
        if idx in g["poze"]: fara_numar.append((sku, p)); continue
        g["poze"][idx] = p
    for sku, p in sorted(fara_numar, key=lambda x: (x[0], _ora_poza(x[1]), x[1])):
        try:
            rel = os.path.relpath(os.path.dirname(p), folder) if folder else "."
        except ValueError:
            rel = "."
        parti = [] if rel == "." or rel.startswith("..") else rel.split(os.sep)
        if parti and parti[-1].upper() == sku: parti = parti[:-1]
        g = grupuri.setdefault(sku, {"poze": {}, "rel": os.path.join(*parti) if parti else "", "auto": True})
        g["auto"] = True
        g["poze"][max(list(g["poze"]) + [0]) + 1] = p
    return grupuri, gresite

def dest_final(iesire, rel, sku): return os.path.join(iesire, FOLDER_SITE, rel, sku)
def dest_verificare(iesire, rel, sku): return os.path.join(iesire, FOLDER_VERIFICARE, rel, sku)
def destinatii(iesire, rel, sku):
    """subfolder din _IN_VERIFICARE -> folderul final."""
    return [("", dest_final(iesire, rel, sku)),
            ("FARA_TEXT", os.path.join(iesire, FOLDER_SITE_FT, rel, sku)),
            ("INSTAGRAM", os.path.join(iesire, FOLDER_SOCIAL, "INSTAGRAM", rel, sku)),
            ("TIKTOK", os.path.join(iesire, FOLDER_SOCIAL, "TIKTOK", rel, sku))]

# Indexul: ce produse au colaje, care sunt copii ale originalelor si ce s-a predat pentru site
_INDEX = {"cale": None, "mtime": None, "date": {}}
def cale_index(iesire): return os.path.join(iesire, FOLDER_SITE, ".skifoto.json")
def citeste_index(iesire):
    p = cale_index(iesire)
    mt = os.path.getmtime(p) if os.path.exists(p) else None
    if _INDEX["cale"] != p or _INDEX["mtime"] != mt:
        d = {}
        if mt is not None:
            try:
                with open(p, encoding="utf-8") as f: d = json.load(f)
            except Exception:
                d = {}
        _INDEX.update(cale=p, mtime=mt, date=d)
    return _INDEX["date"]
def scrie_index(iesire, date):
    p = cale_index(iesire); os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f: json.dump(date, f, ensure_ascii=False)
    os.replace(p + ".tmp", p)
    _INDEX.update(cale=p, mtime=os.path.getmtime(p), date=date)

def stare_produs(iesire, rel, sku):
    if os.path.isdir(dest_verificare(iesire, rel, sku)): return "de aprobat"
    e = citeste_index(iesire).get(sku)
    if e and e.get("sursa") in ("colaj", "respins") and os.path.isdir(dest_final(iesire, rel, sku)): return "procesat"
    return "nou"

def copiaza_original(iesire, sku, grup, sursa="original"):
    """Pune in PROCESAT pozele originale (produse sarite sau cu eroare), ca PROCESAT sa fie complet."""
    dst = dest_final(iesire, grup["rel"], sku)
    idx = citeste_index(iesire); e = idx.get(sku)
    if e and e.get("sursa") == "colaj" and os.path.isdir(dst): return
    os.makedirs(dst, exist_ok=True); fis = []
    for k in sorted(grup["poze"]):
        src = grup["poze"][k]; n = os.path.basename(src)
        if os.path.splitext(n)[1].lower() in (".heic", ".heif"):
            n = os.path.splitext(n)[0] + ".jpg"
            if not os.path.exists(os.path.join(dst, n)): incarca_simplu(src).save(os.path.join(dst, n), quality=92)
        elif not os.path.exists(os.path.join(dst, n)):
            shutil.copy2(src, os.path.join(dst, n))
        fis.append(n)
    idx[sku] = {"rel": grup["rel"], "sursa": sursa, "fisiere": fis,
                "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M")}
    scrie_index(iesire, idx)

def sincronizeaza_copii(iesire, grupuri, gresite, folder_poze):
    """Copie completa: produsele sarite (stoc 0, bete, casti…) si pozele cu nume necunoscut ajung neschimbate in PROCESAT."""
    if not CFG.get("copie_completa", True) or not iesire: return 0
    n = 0; cat = _catalog_rapid(); idx = citeste_index(iesire)
    for sku, g in grupuri.items():
        if motiv_sarit(sku, cat.get(sku)) and (idx.get(sku) or {}).get("sursa") != "colaj" \
                and not os.path.isdir(dest_final(iesire, g["rel"], sku)):
            try: copiaza_original(iesire, sku, g); n += 1
            except Exception as e: print("Copiere", sku, e)
    for p in gresite:
        try:
            rel = os.path.relpath(p, folder_poze)
            if rel.startswith(".."): continue
            d = os.path.join(iesire, FOLDER_SITE, rel)
            if not os.path.exists(d):
                os.makedirs(os.path.dirname(d), exist_ok=True); shutil.copy2(p, d); n += 1
        except Exception as e:
            print("Copiere", p, e)
    return n

def verifica(grupuri, catalog, gresite=()):
    """Ce trebuie corectat inainte de procesare."""
    rez = {"nume_gresite": list(gresite), "fara_categorie": [], "sarite": [], "lipsa_catalog": [], "date_suspecte": [], "poze_lipsa": []}
    for sku in sorted(grupuri, key=cheie_sku):
        r = catalog.get(sku); cat_ = categorie(sku, r)
        if cat_ is None:
            rez["fara_categorie"].append(sku); continue
        mt = motiv_sarit(sku, r)
        if mt:
            rez["sarite"].append((sku, mt)); continue
        if not r: rez["lipsa_catalog"].append(sku)
        else:
            for p in verifica_inregistrare(sku, r): rez["date_suspecte"].append((sku, p))
        poze = grupuri[sku]["poze"]
        if grupuri[sku].get("auto") or stil_crm(sku):
            nec = 1 if cat_ == "schiuri" else 3
            if len(poze) < nec:
                rez["poze_lipsa"].append((sku, f"are {len(poze)} poze, trebuie cel puțin {nec}"))
            continue
        lipsa = [i for i in POZE_NECESARE[cat_] if i not in poze]
        if cat_ == "schiuri" and 0 in poze: lipsa = []
        if lipsa: rez["poze_lipsa"].append((sku, "Lipsește: " + ", ".join(f"{sku}.jpg" if i == 0 else f"{sku}.{i}.jpg" for i in lipsa)))
    return rez

_FORME = {}
def forma_obiect(p):
    """(alungire, obiecte_mari, simetrie) din masca AI pe poza micsorata; pastrata in memorie pe durata programului.
    simetrie ~0.9 = pereche vazuta din fata/spate, ~0.6 = un clapar din profil."""
    k = (p, os.path.getmtime(p) if os.path.exists(p) else 0)
    if k in _FORME: return _FORME[k]
    r = (0.0, 0, 1.0)
    try:
        im = Image.open(p); im.draft("RGB", (700, 700)); rgb = ImageOps.exif_transpose(im).convert("RGB")
        rgb.thumbnail((700, 700))
        m = masca_ai(rgb)
        n, _, st, _ = cv2.connectedComponentsWithStats((m > 127).astype(np.uint8))
        arii = sorted(st[1:, cv2.CC_STAT_AREA], reverse=True) if n > 1 else []
        if arii:
            mari = sum(1 for a in arii if a > 0.35 * arii[0])
            ys, xs = np.nonzero(m > 127)
            h = ys.max() - ys.min() + 1; w = xs.max() - xs.min() + 1
            b = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1] > 127
            sim = np.logical_and(b, b[:, ::-1]).sum() / max(np.logical_or(b, b[:, ::-1]).sum(), 1)
            r = (max(h / w, w / h), mari, float(sim))
    except Exception as e:
        print("Forma", p, e)
    _FORME[k] = r
    return r

def poza_cea_mai_lunga(cai):
    """Poza in care obiectul e cel mai alungit: perechea de schiuri / placa intreaga, nu un prim-plan."""
    best, bv = None, -1
    for p in cai:
        ar = forma_obiect(p)[0]
        if ar > bv: best, bv = p, ar
    return best

def poze_pentru_procesare(sku, cat_, grup):
    """Alege singur rolul fiecarei poze cand numele nu il spune (poze CRM COD-MARIME-1..3 sau nume oarecare).
    Intoarce (poze, roluri, auto)."""
    poze = grup["poze"]
    if not (grup.get("auto") or stil_crm(sku)): return poze, None, False
    ordine = [poze[k] for k in sorted(poze)]
    if cat_ == "schiuri":
        p = poza_cea_mai_lunga(ordine)
        return ({1: p} if p else {}), None, True
    if cat_ in ("clapari", "boots"):
        # laterala = un singur clapar, din profil (fata si spate arata perechea); restul raman in ordinea lor
        lat = ordine[0] if ordine else None
        if len(ordine) > 1:
            sim = sorted((forma_obiect(p)[2], i, p) for i, p in enumerate(ordine))
            if sim[0][0] < 0.8 and sim[1][0] - sim[0][0] > 0.06: lat = sim[0][2]
        rest = [p for p in ordine if p != lat]
        return {i: p for i, p in enumerate([lat] + rest)}, None, True
    # placi: placa intreaga = cea mai alungita; din rest, prima = nose, a doua = legaturi; fara poza cu talpa
    intreaga = poza_cea_mai_lunga(ordine) if len(ordine) > 1 else (ordine[0] if ordine else None)
    rest = [p for p in ordine if p != intreaga]
    pz = {1: intreaga}
    if rest: pz[0] = rest[0]
    if len(rest) > 1: pz[2] = rest[1]
    return pz, {"intreaga": 1, "nose": 0, "legaturi": 2, "talpa": 99}, True

def avertizari_poze(poze):
    """Poze neclare (miscate), prea intunecate sau duplicate."""
    note = []; hashuri = []
    for k in sorted(poze):
        p = poze[k]; n = os.path.basename(p)
        try:
            im = Image.open(p); im.draft("L", (1200, 1200)); g = np.asarray(ImageOps.exif_transpose(im).convert("L"))
            sc = 1000 / max(g.shape)
            if sc < 1: g = cv2.resize(g, (int(g.shape[1] * sc), int(g.shape[0] * sc)), interpolation=cv2.INTER_AREA)
            lap = np.abs(cv2.Laplacian(g, cv2.CV_32F))
            muchii = lap[lap > 4]
            if len(muchii) > 500 and np.percentile(muchii, 99) < 35:
                note.append(f"Poza pare neclară sau mișcată ({n})")
            if np.percentile(g, 90) < 150:
                note.append(f"Poza e prea întunecată ({n})")
            h = cv2.resize(g, (9, 8), interpolation=cv2.INTER_AREA); hb = (h[:, 1:] > h[:, :-1]).flatten()
            for n2, h2 in hashuri:
                if np.count_nonzero(hb != h2) <= 3: note.append(f"Poze duplicate: {n2} și {n}")
            hashuri.append((n, hb))
        except Exception as e:
            note.append(f"Nu pot citi poza {n}: {e}")
    return note

def proceseaza_produs(sku, grup, catalog, optiuni=None):
    """Proceseaza un produs. optiuni (din fereastra „Refă”): lungime, text, varf_dreapta, inverseaza_fata_spate, roluri."""
    o = optiuni or {}
    r = catalog.get(sku); cat_ = categorie(sku, r)
    if cat_ is None:
        return {"ok": False, "note": ["Prefix sau categorie neacceptată (ex. bețe, căști, mănuși)"], "rez": None, "cat": None}
    text, L = text_banda(cat_, r, sku)
    if o.get("text"): text = o["text"]
    if o.get("lungime"): L = float(o["lungime"])
    note = [] if r else ["Lipsă în catalog: banda conține doar SKU-ul"]
    if r and not o.get("text"):
        note += [p for p in verifica_inregistrare(sku, r) if not p.startswith("Lungime necitită") or not o.get("lungime")]
    info = {"text": text, "lungime": L}
    note += avertizari_poze(grup["poze"])
    poze, roluri, crm = poze_pentru_procesare(sku, cat_, grup)
    if o.get("roluri"):
        if crm:            # rolurile alese in „Refă” se refera la pozele originale ale produsului
            poze = dict(grup["poze"]); roluri = dict({"intreaga": 99, "nose": 99, "legaturi": 99, "talpa": 99}, **o["roluri"])
        else:
            roluri = dict(roluri or {}, **o["roluri"])
    sb = cod_scurt(sku)                       # pe banda: S99, nu S99-156
    if cat_ == "schiuri": rez, n = proceseaza_schiuri(sb, poze, info)
    elif cat_ == "clapari": rez, n = proceseaza_incaltaminte(sb, poze, info, ZONE_CLAPARI, o.get("varf_dreapta"), o.get("inverseaza_fata_spate"))
    elif cat_ == "boots": rez, n = proceseaza_incaltaminte(sb, poze, info, ZONE_BOOTS, o.get("varf_dreapta"), o.get("inverseaza_fata_spate"))
    else: rez, n = proceseaza_placi(sb, poze, info, roluri)
    if crm:
        n = [x for x in n if "talpa" not in x]
        n = [re.sub(r"\s*\(SKU[^)]*\)", "", x) for x in n]
    else:
        n = [x.replace("(SKU", f"({sku}") for x in n]
    return {"ok": rez is not None, "note": note + n, "rez": rez, "cat": cat_, "text": text, "lungime": L, "r": r}

def nume_poza(sku, i): return f"{sku}-{i + 1}.jpg"          # ca in Drive: S99-156-1.jpg, -2, -3…

def _salveaza_lista(imgs, folder, sku):
    os.makedirs(folder, exist_ok=True); fis = []
    dim = int(CFG.get("dimensiune") or 1600); kb = int(CFG.get("tinta_kb") or 0) or None
    for i, im in enumerate(imgs):
        n = nume_poza(sku, i)
        salveaza_jpg(im, os.path.join(folder, n), dim, kb, calitate=int(CFG.get("calitate_jpg") or 90)); fis.append(n)
    return fis

def titluri_social(rezultat):
    r = rezultat.get("r") or {}
    titlu = " ".join(x for x in (r.get("marca"), r.get("model")) if x and x != "—").upper()
    parti = [x.strip() for x in (rezultat.get("text") or "").split("·")]
    sub = " · ".join(parti[1:]) if len(parti) > 1 else ""
    return (titlu or (parti[0] if parti else "")), sub

def salveaza_produs(rezultat, folder, sku, surse=None):
    if os.path.isdir(folder): shutil.rmtree(folder, ignore_errors=True)
    fis = _salveaza_lista(rezultat["rez"][0], folder, sku)
    if CFG["set_fara_banda"]: _salveaza_lista(rezultat["rez"][1], os.path.join(folder, "FARA_TEXT"), sku)
    if CFG.get("set_social", True):
        t, st = titluri_social(rezultat)
        for sub, (W, H) in (("INSTAGRAM", (1080, 1350)), ("TIKTOK", (1080, 1920))):
            d = os.path.join(folder, sub); os.makedirs(d, exist_ok=True)
            for i, im in enumerate(rezultat["rez"][1]):
                salveaza_jpg(imagine_social(claritate_finala(im.resize((1080, 1080), Image.LANCZOS)), W, H, t, st),
                             os.path.join(d, nume_poza(sku, i)), calitate=88, clar=False)
    meta = {"sku": sku, "categorie": rezultat["cat"], "note": rezultat["note"], "text": rezultat.get("text"),
            "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"), "fisiere": fis, "surse": list(surse or [])}
    with open(os.path.join(folder, "_info.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    return fis

def produse_de_aprobat(iesire):
    """Lista (rel, sku, info) din folderul _IN_VERIFICARE."""
    baza = os.path.join(iesire, FOLDER_VERIFICARE); lst = []
    for p in glob.glob(os.path.join(baza, "**", "_info.json"), recursive=True):
        folder = os.path.dirname(p); sku = os.path.basename(folder)
        rel = os.path.relpath(os.path.dirname(folder), baza); rel = "" if rel == "." else rel
        try:
            with open(p, encoding="utf-8") as f: info = json.load(f)
        except Exception:
            info = {"note": [], "fisiere": []}
        lst.append((rel, sku, info))
    return sorted(lst, key=lambda x: cheie_sku(x[1]))

def aproba(iesire, rel, sku):
    """Muta pozele din _IN_VERIFICARE in PROCESAT, PROCESAT_FARA_TEXT si SOCIAL."""
    src = dest_verificare(iesire, rel, sku)
    try:
        with open(os.path.join(src, "_info.json"), encoding="utf-8") as f: info = json.load(f)
    except Exception:
        info = {}
    for sub, dst in destinatii(iesire, rel, sku):
        d = os.path.join(src, sub) if sub else src
        jpg = [f for f in os.listdir(d) if f.lower().endswith(".jpg")] if os.path.isdir(d) else []
        if not jpg: continue
        if os.path.isdir(dst): shutil.rmtree(dst, ignore_errors=True)
        os.makedirs(dst, exist_ok=True)
        for f in jpg: shutil.move(os.path.join(d, f), os.path.join(dst, f))
    shutil.rmtree(src, ignore_errors=True)
    _curata_goale(os.path.join(iesire, FOLDER_VERIFICARE))
    idx = citeste_index(iesire)
    idx[sku] = {"rel": rel, "sursa": "colaj", "fisiere": info.get("fisiere") or [], "categorie": info.get("categorie"),
                "text": info.get("text"), "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"), "predat": False}
    scrie_index(iesire, idx)
    return dest_final(iesire, rel, sku)

def respinge(iesire, rel, sku):
    """Sterge pozele generate. Cu copie completa, in PROCESAT raman pozele originale ale produsului."""
    src = dest_verificare(iesire, rel, sku)
    try:
        with open(os.path.join(src, "_info.json"), encoding="utf-8") as f: surse = json.load(f).get("surse") or []
    except Exception:
        surse = []
    shutil.rmtree(src, ignore_errors=True)
    _curata_goale(os.path.join(iesire, FOLDER_VERIFICARE))
    surse = [p for p in surse if os.path.exists(p)]
    if CFG.get("copie_completa", True) and surse and not os.path.isdir(dest_final(iesire, rel, sku)):
        copiaza_original(iesire, sku, {"rel": rel, "poze": dict(enumerate(surse))}, sursa="respins")

def trebuie_aprobat(rezultat):
    a = CFG.get("aprobare") or "avertizari"
    if a == "toate": return True
    if a == "niciuna": return False
    return bool(rezultat.get("note"))

# ---------------- lista pentru site
def produse_pentru_site(iesire):
    idx = citeste_index(iesire)
    return sorted([(s, e) for s, e in idx.items() if e.get("sursa") == "colaj" and not e.get("predat")],
                  key=lambda x: cheie_sku(x[0]))

def scrie_lista_site(iesire, cale=None):
    """PENTRU_SITE_NOI.xlsx: produsele cu poze noi care nu au fost inca predate pentru site."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    lst = produse_pentru_site(iesire); cale = cale or os.path.join(iesire, "PENTRU_SITE_NOI.xlsx")
    if not lst:
        if os.path.exists(cale) and cale.endswith("_NOI.xlsx"): os.remove(cale)
        return None
    cat = _catalog_rapid()
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Pentru site"
    cap = ["Cod", "Cod produs", "Marcă", "Model", "Mărime", "Categorie", "Nr. poze", "Folder", "Procesat la"]
    ws.append(cap)
    for s, e in lst:
        r = cat.get(s) or {}
        ws.append([s, cod_scurt(s), r.get("marca", ""), r.get("model", ""), r.get("dimensiune", ""),
                   r.get("categorie") or NUME_CATEGORII.get(e.get("categorie"), ""), len(e.get("fisiere") or []),
                   os.path.join(FOLDER_SITE, e.get("rel") or "", s), e.get("data", "")])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1A237E")
        c.alignment = Alignment(horizontal="center")
    for i, row in enumerate(ws.iter_rows(min_row=2), 2):
        for c in row:
            c.fill = PatternFill("solid", fgColor="BBDEFB" if i % 2 else "E3F2FD"); c.font = Font(color="0D47A1")
    for col, w in zip("ABCDEFGHI", (14, 11, 14, 26, 11, 24, 9, 30, 17)): ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    try:
        wb.save(cale)
    except PermissionError:                 # fisierul e deschis in Excel
        return None
    return cale

def produse_fara_poze(catalog, grupuri):
    """Produsele din catalog (procesabile, cu stoc) care nu au niciun folder / nicio poza."""
    lst = []; scurte = {cod_scurt(k) for k in grupuri}       # 26B1 are poze daca exista folderul 26B1-265
    for sku, r in catalog.items():
        if sku in grupuri or not SKU_RE.match(sku or ""): continue
        if cod_scurt(sku) in grupuri or sku in scurte: continue
        if motiv_sarit(sku, r): continue
        lst.append((sku, r))
    return sorted(lst, key=lambda x: cheie_sku(x[0]))

def scrie_fara_poze(lst, cale):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Fără poze"
    ws.append(["Cod", "Cod produs", "Marcă", "Model", "Mărime", "Categorie", "Stoc", "Pozat?"])
    for s, r in lst:
        ws.append([s, cod_scurt(s), r.get("marca", ""), r.get("model", ""), r.get("dimensiune", ""),
                   r.get("categorie") or NUME_CATEGORII.get(categorie(s, r), ""), stoc(r) if stoc(r) is not None else "", ""])
    for c in ws[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1A237E")
    for i, row in enumerate(ws.iter_rows(min_row=2), 2):
        for c in row: c.fill = PatternFill("solid", fgColor="BBDEFB" if i % 2 else "E3F2FD")
    for col, w in zip("ABCDEFGH", (14, 11, 14, 26, 11, 26, 7, 9)): ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"; wb.save(cale); return cale

def marcheaza_predat(iesire):
    """Produsele din lista curenta sunt marcate ca predate; lista se pastreaza cu data de azi."""
    lst = produse_pentru_site(iesire)
    if not lst: return None, 0
    azi = datetime.datetime.now().strftime("%d.%m.%Y")
    cale = os.path.join(iesire, f"PENTRU_SITE_{azi}.xlsx"); k = 2
    while os.path.exists(cale): cale = os.path.join(iesire, f"PENTRU_SITE_{azi}_{k}.xlsx"); k += 1
    scrie_lista_site(iesire, cale)
    idx = citeste_index(iesire)
    for s, _ in lst: idx[s]["predat"] = azi
    scrie_index(iesire, idx)
    noi = os.path.join(iesire, "PENTRU_SITE_NOI.xlsx")
    if os.path.exists(noi):
        try: os.remove(noi)
        except OSError: pass
    return cale, len(lst)

def _curata_goale(baza):
    for d, _, _ in sorted(os.walk(baza), key=lambda x: -len(x[0])):
        try:
            if not os.listdir(d): os.rmdir(d)
        except OSError:
            pass

def scrie_raport(rezultate, iesire):
    acum = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
    p = os.path.join(iesire, f"RAPORT_{acum}.html")
    rows = []
    for r in rezultate:
        stare = "OK" if r["ok"] and not r["note"] else ("DE VERIFICAT" if r["ok"] else "EROARE")
        culoare = {"OK": "#2e7d32", "DE VERIFICAT": "#ef6c00", "EROARE": "#c62828"}[stare]
        baza = os.path.relpath(r["folder"], iesire).replace(os.sep, "/") if r.get("folder") and os.path.isdir(r["folder"]) else ""
        thumbs = "".join(f'<img src="{html.escape(baza)}/{html.escape(f)}" loading="lazy">' for f in r["fisiere"])
        note = "<br>".join(html.escape(n) for n in r["note"])
        rows.append(f'<tr><td><b>{html.escape(r["sku"])}</b><br>{html.escape(NUME_CATEGORII.get(r["cat"], "-"))}<br><small>{html.escape(r.get("rel") or "")}</small></td>'
                    f'<td style="color:{culoare};font-weight:bold">{stare}</td><td>{note}</td><td class="t">{thumbs}</td></tr>')
    n_ok = sum(1 for r in rezultate if r["ok"] and not r["note"])
    doc = f"""<!DOCTYPE html><html lang="ro"><head><meta charset="utf-8"><title>Raport SkiFoto {acum}</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#0D47A1}}h1{{background:linear-gradient(90deg,#1A237E,#1565C0);color:#fff;padding:12px 16px;border-radius:8px}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #BBDEFB;padding:8px;vertical-align:top;text-align:left}}
tr:nth-child(even){{background:#E3F2FD}}.t img{{height:110px;margin:2px;border:1px solid #ccc}}</style></head><body>
<h1>Raport SkiFoto — {acum}</h1><p>{len(rezultate)} produse procesate: {n_ok} OK, {len(rezultate)-n_ok} de verificat sau cu erori.</p>
<table><tr><th>SKU</th><th>Stare</th><th>Observații</th><th>Poze generate</th></tr>{''.join(rows)}</table></body></html>"""
    os.makedirs(iesire, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: f.write(doc)
    return p

# ============================================================ LINIA DE COMANDA (teste)
def main():
    cfg = incarca_setari(); configureaza(cfg)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for a in sys.argv[1:]:
        if a.startswith("--poze="): cfg["folder_poze"] = a.split("=", 1)[1]
        if a.startswith("--rezultate="): cfg["folder_rezultate"] = a.split("=", 1)[1]
        if a.startswith("--catalog="): print("Catalog importat:", importa_catalog(a.split("=", 1)[1])[0], "produse")
    poze_dir, iesire = cfg["folder_poze"], folder_rezultate(cfg)
    if not os.path.isdir(poze_dir):
        print("Folderul cu poze nu există:", poze_dir); return 1
    catalog = incarca_catalog(); grupuri, gresite = gaseste_poze(poze_dir, iesire)
    doar = [a.upper() for a in args]
    if doar: grupuri = {k: v for k, v in grupuri.items() if k in doar}
    rezultate = []
    for i, sku in enumerate(sorted(grupuri, key=cheie_sku), 1):
        g = grupuri[sku]
        if not doar and stare_produs(iesire, g["rel"], sku) != "nou": continue
        mt = motiv_sarit(sku, catalog.get(sku))
        if mt:
            print(f"[{i}] {sku:<10} SĂRIT: {mt}"); continue
        t = time.time()
        try:
            r = proceseaza_produs(sku, g, catalog)
            folder = dest_verificare(iesire, g["rel"], sku)
            fis = salveaza_produs(r, folder, sku, [g["poze"][k] for k in sorted(g["poze"])]) if r["ok"] else []
            if r["ok"] and not trebuie_aprobat(r): folder = aproba(iesire, g["rel"], sku)
            if not r["ok"] and CFG.get("copie_completa", True): copiaza_original(iesire, sku, g, "eroare")
            rezultate.append(dict(sku=sku, cat=r["cat"], rel=g["rel"], ok=r["ok"], note=r["note"], fisiere=fis, folder=folder))
            print(flush=True); print(f"[{i}] {sku:<10} {'OK' if r['ok'] else 'LIPSA'} {time.time()-t:.0f}s {'; '.join(r['note'])}")
        except Exception as e:
            traceback.print_exc(); rezultate.append(dict(sku=sku, cat=categorie(sku), rel=g["rel"], ok=False, note=[f"Eroare: {e}"], fisiere=[]))
    n = sincronizeaza_copii(iesire, grupuri if not doar else {}, [] if doar else gresite, poze_dir)
    if n: print(f"Copiate neschimbat în {FOLDER_SITE}: {n}")
    scrie_lista_site(iesire)
    if rezultate: print("Raport:", scrie_raport(rezultate, iesire))
    return 0

if __name__ == "__main__":
    sys.exit(main())
