# -*- coding: utf-8 -*-
"""
SkiFoto - motorul de procesare a pozelor (folosit de fereastra SkiFoto si din linia de comanda)
Versiune 2.0 (2026-11-23)

Categorii (dupa prefixul din SKU):
  SCHIURI          SA SF SFS SFR SC SCF SCR ST SN   1 poza  -> 7 poze
  CLAPARI          CA CC CT CN                      3 poze  -> 4 poze
  PLACI SNOWBOARD  WA WC WN W                       4 poze  -> 5 poze
  BOOTS SNOWBOARD  LS BA BC BN B                    3 poze  -> 4 poze

Linia de comanda (pentru teste):  python skifoto_motor.py [SKU ...]
"""
import os, sys, re, csv, json, glob, time, html, shutil, difflib, unicodedata, traceback, datetime
import numpy as np
import cv2
from PIL import Image, ImageOps, ImageEnhance, ImageFilter, ImageDraw, ImageFont

VERSIUNE = "2.0.0"

# ============================================================ FOLDERE SI SETARI
def folder_date():
    """Unde tine programul setarile si catalogul (nu langa .exe, ca sa nu se piarda la actualizare)."""
    if os.name == "nt":
        baza = os.environ.get("APPDATA") or os.path.expanduser("~")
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
    "dimensiune": 2000,
    "set_fara_banda": True,
    "sterge_sfoara": True,
    "verificare_inainte": True,
    "lungime_schi_implicita_cm": 160,
    "calitate_jpg": 92,
    "github_repo": "",
    "prefixe": {"schiuri": ["SA", "SF", "SFS", "SFR", "SC", "SCF", "SCR", "ST", "SN"],
                "clapari": ["CA", "CC", "CT", "CN"],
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
    if cfg.get("folder_rezultate"):
        return cfg["folder_rezultate"]
    if cfg.get("folder_poze"):
        return os.path.join(os.path.dirname(os.path.normpath(cfg["folder_poze"])), "PROCESATE")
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
def incarca(path):
    """Imagine RGB; transparenta devine alb."""
    im = ImageOps.exif_transpose(Image.open(path))
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white"); bg.paste(im, mask=im.getchannel("A"))
        return bg
    return im.convert("RGB")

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
    cand = (["arialbd.ttf", "C:/Windows/Fonts/arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf",
             "/usr/share/fonts/opentype/inter/Inter-Bold.otf"] if bold else
            ["arial.ttf", "C:/Windows/Fonts/arial.ttf", "segoeui.ttf", "DejaVuSans.ttf",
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
SKU_RE = re.compile(r"^(\d{2})([A-Z]+)(\d+)$")
NUME_CATEGORII = {"schiuri": "Schiuri", "clapari": "Clăpari", "placi": "Plăci snowboard", "boots": "Boots snowboard"}
POZE_NECESARE = {"schiuri": [1], "clapari": [0, 1, 2], "boots": [0, 1, 2], "placi": [0, 1, 2, 3]}
LIMITE = {"schiuri": (70, 215, "cm"), "placi": (80, 185, "cm"), "clapari": (14, 34, "mondo"), "boots": (14, 34, "mondo")}
MARCI_CUNOSCUTE = ["Rossignol", "Salomon", "Atomic", "Head", "Fischer", "Volkl", "Nordica", "Elan", "Blizzard",
                   "Dynastar", "Scott", "Burton", "Nitro", "K2", "Nidecker", "Lange", "Tecnica", "Dalbello", "Drake",
                   "Flow", "Northwave", "Deeluxe", "Raven", "Hammer", "Yes", "Scarpa", "Movement", "Kerma", "Leki",
                   "Roxa", "Rocket", "DreamScape", "Lib Tech", "Ride", "Arbor", "Jones", "Capita", "GNU", "Never Summer",
                   "Stöckli", "Kästle", "Line", "Armada", "Faction", "Black Crows", "Full Tilt", "Roxy", "DC", "ThirtyTwo",
                   "Vans", "Union", "Fischer", "Hart", "Kneissl", "Augment", "Völkl"]

def categorie(sku):
    m = SKU_RE.match(sku or "")
    if not m: return None
    pref = m.group(2)
    for cat, lst in CFG["prefixe"].items():
        if pref in [p.upper() for p in lst]: return cat
    return None

def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]", "", s.upper())

COLOANE = {"sku": ["SKU", "COD"], "marca": ["MARCA", "BRAND"], "model": ["MODEL"],
           "dimensiune": ["DIMENSIUNE", "MARIME", "LUNGIME", "LUNGIMECM", "MONDO"], "flex": ["FLEX"],
           "categorie": ["CATEGORIE"]}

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
            if any("SKU" in [_norm(c) for c in r] for r in randuri[:15]):
                wb.close(); return randuri, ws.title
        wb.close()
        raise ValueError("Nu am găsit foaia CATALOG (o foaie cu coloana SKU) în fișier.")
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        txt = f.read()
    prima = txt[:5000]
    delim = max(["\t", ";", ","], key=lambda d: prima.count(d))
    return [[_text_celula(c) for c in r] for r in csv.reader(txt.splitlines(), delimiter=delim)], os.path.basename(path)

def importa_catalog(path):
    """Citeste CATALOG din MASTER (xlsx sau csv) si il salveaza in folderul programului.
    Intoarce (numar_produse, probleme)."""
    randuri, foaie = _citeste_randuri(path)
    hi = next((i for i, r in enumerate(randuri[:15]) if "SKU" in [_norm(c) for c in r]), None)
    if hi is None: raise ValueError("Nu am găsit rândul de antet cu coloana SKU.")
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
    date = {"fisier": os.path.basename(path), "foaie": foaie,
            "importat": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"), "produse": cat}
    with open(os.path.join(folder_date(), "catalog.json"), "w", encoding="utf-8") as f:
        json.dump(date, f, ensure_ascii=False)
    probleme = []
    for sku, r in sorted(cat.items(), key=lambda kv: cheie_sku(kv[0])):
        for p in verifica_inregistrare(sku, r):
            probleme.append((sku, p))
    return len(cat), probleme

def info_catalog():
    p = os.path.join(folder_date(), "catalog.json")
    if not os.path.exists(p): return None
    try:
        with open(p, encoding="utf-8") as f: d = json.load(f)
        return {"fisier": d.get("fisier"), "importat": d.get("importat"), "produse": len(d.get("produse", {}))}
    except Exception:
        return None

def incarca_catalog():
    """Catalogul importat + corecturile facute in program (au prioritate)."""
    cat = {}
    p = os.path.join(folder_date(), "catalog.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f: cat = json.load(f).get("produse", {})
        except Exception:
            cat = {}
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
    cat_ = categorie(sku); pr = []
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
    return (m.group(2), int(m.group(3))) if m else (sku, 0)

# ============================================================ POZE SI STARE PRODUSE
EXT_POZE = (".jpg", ".jpeg", ".png", ".webp")
NUME_RE = re.compile(r"^(\d{2}[A-Z]+\d+)(?:[._-](\d+))?$")
FOLDER_VERIFICARE = "_IN_VERIFICARE"
FOLDERE_IGNORATE = {"PROCESATE", "FARA_TEXT", FOLDER_VERIFICARE.upper()}

def gaseste_poze(folder, iesire, fisiere=None):
    """Grupeaza pozele pe SKU. Intoarce (grupuri, nume_gresite)."""
    grupuri = {}; gresite = []
    if fisiere is None:
        fisiere = glob.glob(os.path.join(folder, "**", "*"), recursive=True)
    io = os.path.abspath(iesire) if iesire else None
    for p in fisiere:
        if io and os.path.abspath(p).startswith(io + os.sep): continue
        if any(x.upper() in FOLDERE_IGNORATE for x in os.path.normpath(p).split(os.sep)[:-1]): continue
        if os.path.splitext(p)[1].lower() not in EXT_POZE: continue
        stem = os.path.splitext(os.path.basename(p))[0].upper().replace(" ", "")
        m = NUME_RE.match(stem)
        if not m:
            gresite.append(p); continue
        sku = m.group(1)
        try:
            rel = os.path.relpath(os.path.dirname(p), folder) if folder else "."
        except ValueError:
            rel = "."
        parti = [] if rel == "." or rel.startswith("..") else rel.split(os.sep)
        if parti and parti[-1].upper() == sku: parti = parti[:-1]      # folder propriu al produsului
        g = grupuri.setdefault(sku, {"poze": {}, "rel": os.path.join(*parti) if parti else ""})
        g["poze"][int(m.group(2) or 0)] = p
    return grupuri, gresite

def dest_final(iesire, rel, sku): return os.path.join(iesire, rel, sku)
def dest_verificare(iesire, rel, sku): return os.path.join(iesire, FOLDER_VERIFICARE, rel, sku)

def stare_produs(iesire, rel, sku):
    if os.path.isdir(dest_verificare(iesire, rel, sku)): return "de aprobat"
    if os.path.isdir(dest_final(iesire, rel, sku)): return "procesat"
    return "nou"

def verifica(grupuri, catalog, gresite=()):
    """Ce trebuie corectat inainte de procesare."""
    rez = {"nume_gresite": list(gresite), "fara_categorie": [], "lipsa_catalog": [], "date_suspecte": [], "poze_lipsa": []}
    for sku in sorted(grupuri, key=cheie_sku):
        cat_ = categorie(sku)
        if cat_ is None:
            rez["fara_categorie"].append(sku); continue
        r = catalog.get(sku)
        if not r: rez["lipsa_catalog"].append(sku)
        else:
            for p in verifica_inregistrare(sku, r): rez["date_suspecte"].append((sku, p))
        lipsa = [i for i in POZE_NECESARE[cat_] if i not in grupuri[sku]["poze"]]
        if cat_ == "schiuri" and 0 in grupuri[sku]["poze"]: lipsa = []
        if lipsa: rez["poze_lipsa"].append((sku, ", ".join(f"{sku}.jpg" if i == 0 else f"{sku}.{i}.jpg" for i in lipsa)))
    return rez

def proceseaza_produs(sku, grup, catalog, optiuni=None):
    """Proceseaza un produs. optiuni (din fereastra „Refă”): lungime, text, varf_dreapta, inverseaza_fata_spate, roluri."""
    o = optiuni or {}
    cat_ = categorie(sku)
    if cat_ is None:
        return {"ok": False, "note": ["Prefix SKU neacceptat (ex. bețe, căști, loturi)"], "rez": None, "cat": None}
    r = catalog.get(sku); text, L = text_banda(cat_, r, sku)
    if o.get("text"): text = o["text"]
    if o.get("lungime"): L = float(o["lungime"])
    note = [] if r else ["Lipsă în catalog: banda conține doar SKU-ul"]
    if r and not o.get("text"):
        note += [p for p in verifica_inregistrare(sku, r) if not p.startswith("Lungime necitită") or not o.get("lungime")]
    info = {"text": text, "lungime": L}
    if cat_ == "schiuri": rez, n = proceseaza_schiuri(sku, grup["poze"], info)
    elif cat_ == "clapari": rez, n = proceseaza_incaltaminte(sku, grup["poze"], info, ZONE_CLAPARI, o.get("varf_dreapta"), o.get("inverseaza_fata_spate"))
    elif cat_ == "boots": rez, n = proceseaza_incaltaminte(sku, grup["poze"], info, ZONE_BOOTS, o.get("varf_dreapta"), o.get("inverseaza_fata_spate"))
    else: rez, n = proceseaza_placi(sku, grup["poze"], info, o.get("roluri"))
    return {"ok": rez is not None, "note": note + n, "rez": rez, "cat": cat_, "text": text, "lungime": L}

def _salveaza_lista(imgs, folder, sku):
    os.makedirs(folder, exist_ok=True); fis = []
    dim = int(CFG["dimensiune"])
    for i, im in enumerate(imgs):
        n = f"{sku}.jpg" if i == 0 else f"{sku}.{i}.jpg"
        if dim != im.width: im = im.resize((dim, dim), Image.LANCZOS)
        im.save(os.path.join(folder, n), quality=int(CFG["calitate_jpg"]), optimize=True); fis.append(n)
    return fis

def salveaza_produs(rezultat, folder, sku):
    if os.path.isdir(folder): shutil.rmtree(folder, ignore_errors=True)
    fis = _salveaza_lista(rezultat["rez"][0], folder, sku)
    if CFG["set_fara_banda"]: _salveaza_lista(rezultat["rez"][1], os.path.join(folder, "FARA_TEXT"), sku)
    meta = {"sku": sku, "categorie": rezultat["cat"], "note": rezultat["note"], "text": rezultat.get("text"),
            "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"), "fisiere": fis}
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
    src = dest_verificare(iesire, rel, sku); dst = dest_final(iesire, rel, sku)
    if os.path.isdir(dst): shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    _curata_goale(os.path.join(iesire, FOLDER_VERIFICARE))
    return dst

def respinge(iesire, rel, sku):
    shutil.rmtree(dest_verificare(iesire, rel, sku), ignore_errors=True)
    _curata_goale(os.path.join(iesire, FOLDER_VERIFICARE))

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
        baza = os.path.relpath(r["folder"], iesire).replace(os.sep, "/") if r.get("folder") else ""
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
    catalog = incarca_catalog(); grupuri, _ = gaseste_poze(poze_dir, iesire)
    doar = [a.upper() for a in args]
    if doar: grupuri = {k: v for k, v in grupuri.items() if k in doar}
    rezultate = []
    for i, sku in enumerate(sorted(grupuri, key=cheie_sku), 1):
        g = grupuri[sku]
        if not doar and stare_produs(iesire, g["rel"], sku) != "nou": continue
        t = time.time()
        try:
            r = proceseaza_produs(sku, g, catalog)
            folder = (dest_verificare if cfg["verificare_inainte"] else dest_final)(iesire, g["rel"], sku)
            fis = salveaza_produs(r, folder, sku) if r["ok"] else []
            rezultate.append(dict(sku=sku, cat=r["cat"], rel=g["rel"], ok=r["ok"], note=r["note"], fisiere=fis, folder=folder))
            print(flush=True); print(f"[{i}] {sku:<10} {'OK' if r['ok'] else 'LIPSA'} {time.time()-t:.0f}s {'; '.join(r['note'])}")
        except Exception as e:
            traceback.print_exc(); rezultate.append(dict(sku=sku, cat=categorie(sku), rel=g["rel"], ok=False, note=[f"Eroare: {e}"], fisiere=[]))
    if rezultate: print("Raport:", scrie_raport(rezultate, iesire))
    return 0

if __name__ == "__main__":
    sys.exit(main())
