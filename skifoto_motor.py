# -*- coding: utf-8 -*-
"""
SkiFoto - motorul de procesare a pozelor (folosit de fereastra SkiFoto si din linia de comanda)
Versiune 2.2.6 (2026-12-12) – verificarea finală, boots V1, seturi mai puține

Categorii (dupa prefixul din SKU):
  SCHIURI          SA SF SFS SFR SC SCF SCR ST SN   1 poza  -> 7 poze
  CLAPARI          CA CC CT CN                      3 poze  -> 4 poze
  PLACI SNOWBOARD  WA WC WN W                       4 poze  -> 5 poze
  BOOTS SNOWBOARD  LS BA BC BN B                    3 poze  -> 4 poze

Rezultate (langa folderul cu poze):
  PROCESAT/SITE/<produs>/COD-1.jpg ...     pozele pentru site, cu burtiera (~300 KB)
  PROCESAT/FARA_TEXT/<produs>/...          aceleasi, fara burtiera (eBay, Campsider)
  PROCESAT/GOOGLE/<produs>/COD-1.jpg       prima poza curata (Google Shopping)
  PROCESAT/WEBP/<produs>/...               pozele pentru site in format WebP
  PROCESAT/INSTAGRAM/<produs>/...          1080x1350
  PROCESAT/TIKTOK/<produs>/...             1080x1920
  PENTRU_SITE_NOI.xlsx                     produsele noi de urcat pe site

Linia de comanda (pentru teste):  python skifoto_motor.py [SKU ...]
"""
import os, sys, re, io, csv, json, glob, time, html, shutil, difflib, unicodedata, traceback, datetime, threading
import numpy as np
import cv2
from PIL import Image, ImageOps, ImageEnhance, ImageFilter, ImageDraw, ImageFont
try:                                   # poze .heic / .heif de pe iPhone
    from pillow_heif import register_heif_opener
    register_heif_opener(); HEIC = True
except Exception:
    HEIC = False
try:                                   # coduri de bare (Code 128) de pe etichetele din DEPOZIT
    import zxingcpp; COD_BARE = True
except Exception:
    COD_BARE = False
Image.MAX_IMAGE_PIXELS = 200_000_000

# context pe produs (fiecare fir de lucru are al lui: produsele se pot procesa in paralel)
_CTX = threading.local()
def ctx_nou():
    _CTX.castig = {}; _CTX.raport = []; _CTX.margini = set()
def nota_raport(t):
    """Observatie doar pentru raport: nu opreste produsul la „De aprobat”."""
    if not hasattr(_CTX, "raport"): ctx_nou()
    if t not in _CTX.raport: _CTX.raport.append(t)
_LOCK = threading.RLock()

def context_ssl():
    """Certificatele pentru HTTPS (pe Mac, Python nu le gaseste singur)."""
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()              # indexul si mutarile de foldere: un singur fir odata

VERSIUNE = "2.2.6"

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
    "set_social": False,           # 2.2.6: pozele pentru retele le face programul de postari, din SITE
    "aprobare": "avertizari",      # avertizari = doar cele cu ⚠ asteapta; toate = toate asteapta; niciuna = direct
    "copie_completa": True,        # PROCESAT contine si produsele sarite (pozele originale)
    "uniformizare": "burtiera",    # burtiera = burtiera pe toate pozele; spatiu = acelasi loc liber, fara burtiera
    "stil_culori": "luminos_viu",  # luminos_viu / natural / luminos / mediu / viu
    "sterge_sfoara": True,
    "surse_poze": [],
    "folder_catalog": "",          # folder (ex. EXPORTURI din Google Drive) din care catalogul se incarca singur
    "catalog_auto": {},            # fisier -> data modificarii la ultima incarcare automata              # alte foldere unde se cauta poze cand un produs are sub 3 (in ordine)
    "verificare_inainte": True,
    "lungime_schi_implicita_cm": 160,
    "calitate_jpg": 92,
    "github_repo": "",
    "sari_stoc_zero": False,       # 2.2.2: si produsele cu stoc 0 se proceseaza
    "text_social": "SCHIURIDEVANZARE.RO",  # textul de jos de pe pozele pentru Instagram / TikTok
    "set_google": False,           # 2.2.6: Google foloseste FARA_TEXT (curate)
    "set_webp": True,              # PROCESAT_WEBP: pozele pentru site in format WebP
    "procesari_paralele": 0,       # 0 = automat dupa procesor
    "culori_mod": "automat",       # automat = dupa produs; personalizat = culorile de mai jos
    "culoare_banda": "", "culoare_rame": "", "culoare_text": "",
    "actualizare_automata": True,  # la pornire, versiunea noua de pe GitHub se instaleaza singura
    "verificare_vizuala": True,    # verificarea finala compara pozele procesate cu originalele
    "versiune_setari": 222,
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
    if int(cfg.get("versiune_setari") or 0) < 221:          # 2.2.1: textul de pe pozele social
        if (cfg.get("text_social") or "").upper() in ("", "SKIDISCOUNTS.COM"): cfg["text_social"] = "SCHIURIDEVANZARE.RO"
        cfg["versiune_setari"] = 221
    if int(cfg.get("versiune_setari") or 0) < 222:          # 2.2.2: fara istoric, stoc 0 procesat
        cfg["sari_stoc_zero"] = False
        cfg["versiune_setari"] = 222
    if int(cfg.get("versiune_setari") or 0) < 226:          # 2.2.6: doar SITE, FARA_TEXT, WEBP
        cfg["set_google"] = False; cfg["set_social"] = False
        cfg["versiune_setari"] = 226
    cfg["folder_rezultate"] = rezultate_corectat(cfg.get("folder_rezultate"))
    # prefixele noi adaugate in versiuni noi ajung si la cei cu setari vechi
    for cat, lst in SETARI_IMPLICITE["prefixe"].items():
        for pr in lst:
            if pr not in cfg["prefixe"].setdefault(cat, []):
                cfg["prefixe"][cat].append(pr)
    return cfg

def salveaza_setari(cfg):
    with open(cale_setari(), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

def rezultate_corectat(p):
    """Protectie: daca la „Rezultate” s-a ales chiar folderul PROCESAT (sau unul care contine SITE / FARA_TEXT),
    rezultatele ar ajunge in PROCESAT/PROCESAT. Se foloseste folderul de deasupra."""
    if not p: return p
    q = os.path.normpath(p)
    for _ in range(2):
        if os.path.basename(q).upper() == "PROCESAT" or os.path.isdir(os.path.join(q, "SITE")) \
                or os.path.isdir(os.path.join(q, "FARA_TEXT")):
            q = os.path.dirname(q)
    return q

def folder_rezultate(cfg):
    """Folderul in care se fac PROCESAT, PROCESAT_FARA_TEXT, SOCIAL: implicit langa folderul cu poze."""
    if cfg.get("folder_rezultate"):
        return rezultate_corectat(cfg["folder_rezultate"])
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
    with urllib.request.urlopen(MODEL_URL, timeout=60, context=context_ssl()) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0); citit = 0
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b); citit += len(b)
            if progres and total: progres(citit / total)
    os.replace(tmp, dest)
    return dest

def paralele():
    """Cate produse se proceseaza deodata (0 in Setari = automat dupa procesor)."""
    p = int(CFG.get("procesari_paralele") or 0)
    return p if p > 0 else max(1, min(3, (os.cpu_count() or 2) // 4))

def fire_ai():
    """Nucleele impartite corect: fiecare produs procesat deodata primeste partea lui, nu toate nucleele."""
    return max(1, (os.cpu_count() or 2) // paralele())

def _optiuni_ai(ort):
    o = ort.SessionOptions(); o.log_severity_level = 3
    o.intra_op_num_threads = fire_ai(); o.inter_op_num_threads = 1
    try: cv2.setNumThreads(fire_ai())
    except Exception: pass
    return o

_SESS = None
def sesiune_ai():
    global _SESS
    if _SESS is None:
      with _LOCK:
       if _SESS is None:
        import onnxruntime as ort
        p = cale_model() or descarca_model()
        _SESS = ort.InferenceSession(p, sess_options=_optiuni_ai(ort), providers=["CPUExecutionProvider"])
    return _SESS

def masca_ai(rgb):
    """Masca produsului (0/255), acelasi rezultat ca rembg isnet-general-use cu post-procesare."""
    sess = sesiune_ai()
    im = np.array(rgb.convert("RGB").resize((1024, 1024), Image.LANCZOS)).astype(np.float64)
    im = im / max(im.max(), 1e-6)
    x = ((im - 0.5) / 1.0).transpose(2, 0, 1)[None].astype(np.float32)
    try:
        pred = sess.run(None, {sess.get_inputs()[0].name: x})[0][:, 0, :, :]
    except Exception:                       # rar, pe Mac, cand doua produse se decupeaza deodata: reincerc singur
        with _LOCK:
            pred = sess.run(None, {sess.get_inputs()[0].name: x})[0][:, 0, :, :]
    ma, mi = pred.max(), pred.min()
    pred = np.squeeze((pred - mi) / max(ma - mi, 1e-9))
    m = Image.fromarray((pred * 255).astype(np.uint8), "L").resize(rgb.size, Image.LANCZOS)
    m = np.array(m)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3)))
    m = cv2.GaussianBlur(m.astype(np.float64), (17, 17), 2)
    return np.where(m < 127, 0, 255).astype(np.uint8)

def masca_fundal_alb(a):
    """Pe pozele facute deja pe fundal alb (PhotoRoom): ce NU e alb legat de margine = produs.
    Intoarce masca sau None daca poza nu e pe fundal alb."""
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    alb = ((hsv[..., 2] > 236) & (hsv[..., 1] < 20)).astype(np.uint8)
    margine = np.concatenate([alb[0], alb[-1], alb[:, 0], alb[:, -1]])
    if margine.mean() < 0.55: return None
    n, lb = cv2.connectedComponents(alb)
    e = np.unique(np.concatenate([lb[0], lb[-1], lb[:, 0], lb[:, -1]]))
    fundal = np.isin(lb, e[e > 0])
    # umbrele (gri deschis, fara culoare) nu sunt produs
    umbra = (hsv[..., 1] < 28) & (hsv[..., 2] > 185)
    return ((~fundal) & (~umbra)).astype(np.uint8) * 255

_CACHE_DEC = {}; _CACHE_ORD = []

def decupeaza_ai(rgb):
    """Decupare cu AI. Aceeasi poza (ex. 25B1 copiata la toate marimile 25B1-24 … 25B1-30) se decupeaza o singura
    data: rezultatul se pastreaza in memorie si se refoloseste (burtiera difera, decupajul nu)."""
    import hashlib
    a = np.array(rgb.convert("RGB"))
    k = hashlib.blake2b(a.tobytes(), digest_size=16).hexdigest() + str(a.shape) + str(CFG.get("sterge_sfoara"))
    with _LOCK:
        if k in _CACHE_DEC:
            r = _CACHE_DEC[k]
            if hasattr(_CTX, "margini"): _CTX.margini = set(r[1])
            for n_ in r[2]: nota_raport(n_)
            return r[0].copy()
    rap0 = list(getattr(_CTX, "raport", []))
    o = _decupeaza_ai(rgb, a)
    with _LOCK:
        _CACHE_DEC[k] = (o.copy(), set(getattr(_CTX, "margini", set())),
                         [x for x in getattr(_CTX, "raport", []) if x not in rap0])
        _CACHE_ORD.append(k)
        while len(_CACHE_ORD) > 24: _CACHE_DEC.pop(_CACHE_ORD.pop(0), None)
    return o

def _decupeaza_ai(rgb, a):
    """Decupare cu AI; pe fundal alb se adauga si ce AI-ul ar sterge gresit (placi verzi, grafica colorata)."""
    m = masca_ai(rgb)
    mf = masca_fundal_alb(a)
    if mf is not None:
        mf = cv2.morphologyEx(mf, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        # pastrez doar bucatile de produs lipite de ce a gasit AI-ul (nu pete izolate)
        n, lb, st, _ = cv2.connectedComponentsWithStats(mf)
        atins = np.unique(lb[(m > 0) & (mf > 0)])
        mf = np.isin(lb, atins[atins > 0]).astype(np.uint8) * 255
        m = np.maximum(m, mf)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    m = curata_masca(m, a)
    out = np.dstack([np.where(m[..., None] > 0, a, 0), m]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")

def curata_masca(m, a):
    """Dupa decupare: scoate obiectele straine mici (mana, cutie, bucati de fundal), umple golurile din produs,
    curata marginea alba/gri din jurul produsului (halou) si noteaza daca produsul e taiat de marginea pozei."""
    H, W = m.shape
    b = (m > 127).astype(np.uint8)
    n, lb, st, _ = cv2.connectedComponentsWithStats(b, connectivity=8)
    if n > 2:
        arii = st[1:, 4]; mare = arii.max()
        pastrat = [i + 1 for i, x in enumerate(arii) if x >= 0.12 * mare]   # perechea (2 clapari, 2 schiuri) ramane
        scos = arii[[i for i, x in enumerate(arii) if x < 0.12 * mare]].sum()
        b = np.isin(lb, pastrat).astype(np.uint8)
        if scos > 0.004 * H * W: nota_raport("Am scos din poză obiecte străine sau bucăți de fundal")
    # goluri mici in produs (reflexii albe pe plastic) — nu si spatiile mari (intre clapari, intre legaturi)
    inv = (1 - b).astype(np.uint8); n2, lb2, st2, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    for i in range(1, n2):
        x, y, w, h, ar = st2[i]
        if x > 0 and y > 0 and x + w < W and y + h < H and ar < 0.0015 * H * W: b[lb2 == i] = 1
    # halou: pixelii aproape albi lipiti de margine nu sunt produs
    k = max(3, int(round(min(H, W) / 700)) * 2 + 1)
    # doar conturul exterior (nu marginile golurilor din produs: grafica alba de pe schiuri ramane)
    inv = (1 - b).astype(np.uint8); n3, lb3 = cv2.connectedComponents(inv, connectivity=4)
    e = np.unique(np.concatenate([lb3[0], lb3[-1], lb3[:, 0], lb3[:, -1]]))
    plin = (~np.isin(lb3, e[e > 0])).astype(np.uint8)
    inel = plin & (1 - cv2.erode(plin, np.ones((k, k), np.uint8))) & b
    lum = a.mean(2); sat = a.max(2) - a.min(2)
    b[(inel > 0) & (lum > 225) & (sat < 25)] = 0
    # produs taiat de marginea pozei
    prag = 0.012
    lat = {"sus": b[0].mean(), "jos": b[-1].mean(), "stanga": b[:, 0].mean(), "dreapta": b[:, -1].mean()}
    t = {k_ for k_, v in lat.items() if v > prag}
    if hasattr(_CTX, "margini"): _CTX.margini = t
    else: _CTX.margini = t
    if t: nota_raport("Produsul atinge marginea pozei (" + ", ".join(sorted(t)) + ") – a fost așezat lipit de margine")
    return (b * 255).astype(np.uint8)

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
    rgb = echilibru_alb(rgb)
    g = (getattr(_CTX, "castig", None) or {}).get(path)
    if g:                                  # aceeasi luminozitate pe toate pozele produsului
        rgb = Image.fromarray(np.clip(np.asarray(rgb).astype(np.float32) * g, 0, 255).astype(np.uint8))
    return rgb

def _lumina_produs(path):
    """Luminozitatea medie a produsului (ce nu e fundal alb), pe o copie mica a pozei."""
    im = Image.open(path); im.draft("RGB", (600, 600)); im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((500, 500)); a = np.asarray(echilibru_alb(im)).astype(np.float32)
    lum = a.mean(2); sat = a.max(2) - a.min(2)
    m = ~((lum > 228) & (sat < 22))
    h, w = m.shape; m[:int(h * .02)] = m[-int(h * .02):] = False
    return float(lum[m].mean()) if m.sum() > 0.04 * m.size else None

def egaleaza_lumina(poze):
    """Pozele aceluiasi produs ajung la aceeasi luminozitate (laterala luminoasa, spatele mai inchis…)."""
    if not hasattr(_CTX, "castig"): ctx_nou()
    v = {}
    for p in set(poze):
        try:
            x = _lumina_produs(p)
            if x: v[p] = x
        except Exception:
            pass
    if len(v) < 2: return
    tinta = float(np.median(list(v.values())))
    for p, x in v.items():
        g = float(np.clip(tinta / x, 0.88, 1.12))
        if abs(g - 1) > 0.03: _CTX.castig[p] = g

def echilibru_alb(rgb):
    """Fundalul alb/gri devine neutru: corecteaza tenta data de lumina din magazin."""
    a = np.asarray(rgb).astype(np.float32)
    mic = a[::4, ::4].reshape(-1, 3)
    lum = mic.mean(1); sat = mic.max(1) - mic.min(1)
    sel = mic[(lum > 170) & (sat < 45)]
    if len(sel) < 0.03 * len(mic): return rgb
    m = sel.mean(0); g = np.clip(m.mean() / np.maximum(m, 1), 0.85, 1.15)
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
        with _LOCK:
            if _SESS_MARIRE is None:
                import onnxruntime as ort
                _SESS_MARIRE = ort.InferenceSession(p, sess_options=_optiuni_ai(ort), providers=["CPUExecutionProvider"])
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

_CACHE_MAR = {}

def mareste_decupaj(rgba):
    """Dubleaza un decupaj (cu transparenta) cu AI: detaliile raman clare cand bucata e marita in lupa.
    Aceeasi bucata (poze identice la mai multe marimi) se mareste o singura data."""
    import hashlib
    k = hashlib.blake2b(np.asarray(rgba).tobytes(), digest_size=16).hexdigest() + str(rgba.size)
    if k in _CACHE_MAR: return _CACHE_MAR[k].copy()
    r = _mareste_decupaj(rgba)
    with _LOCK:
        if len(_CACHE_MAR) > 8: _CACHE_MAR.clear()
        _CACHE_MAR[k] = r.copy()
    return r

def _mareste_decupaj(rgba):
    try:
        if cale_model_marire() is None or rgba.width * rgba.height > 2_000_000: return rgba
        rgb = Image.new("RGB", rgba.size, "white"); rgb.paste(rgba, mask=rgba.getchannel("A"))
        mare = mareste_ai(rgb)
        a = rgba.getchannel("A").resize(mare.size, Image.LANCZOS)
        mare.putalpha(a); return mare
    except Exception as e:
        print("Marire decupaj:", e); return rgba

# ============================================================ CLARITATE SI SALVARE PENTRU SITE
def claritate_finala(im):
    """Claritate fina pe margini, fara sa intunece produsul si fara sa scoata in evidenta „nisipul” din poza.
    Puternica: in plus lumineaza zonele intunecate (clapari negri), fara sa atinga zonele deschise."""
    puternic = CFG.get("claritate") == "puternica"
    r = im.convert("RGB")
    if puternic:
        a = np.asarray(r)
        lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB); L = lab[..., 0].astype(np.float32)
        L2 = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(lab[..., 0]).astype(np.float32)
        umbra = np.clip((140 - L) / 60, 0, 1)                     # doar unde e intunecat
        lab[..., 0] = np.clip(L + np.maximum(L2 - L, 0) * umbra, 0, 255).astype(np.uint8)
        r = Image.fromarray(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB))
    f = _forta()
    if f <= 0 and not puternic: return r
    return r.filter(ImageFilter.UnsharpMask(radius=1.0, percent=int(min(30 + 25 * f, 90)) if not puternic else 60, threshold=4))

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
    os.makedirs(os.path.dirname(cale) or ".", exist_ok=True)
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
    jos = (CFG.get("text_social") or "").strip()
    if jos: d.text((W // 2, yj), jos, font=_font_potrivit(jos, W - 80, 52 if mare else 34), fill=inchis, anchor="mm")
    return c

def strans(o, prag=40):
    bb = o.getchannel("A").point(lambda v: 255 if v > prag else 0).getbbox()
    return o.crop(bb) if bb else o

# stilul culorilor: (luminozitate, contrast, saturatie, claritate) — se alege din Setari
STILURI_CULORI = {"natural": (1.00, 1.00, 1.00, 1.00), "luminos": (1.06, 1.04, 1.00, 1.15),
                  "mediu": (1.00, 1.10, 1.00, 1.25), "viu": (1.02, 1.15, 1.15, 1.30),
                  "luminos_viu": (1.05, 1.10, 1.08, 1.22)}
NUME_STILURI = [("Luminos + viu (recomandat)", "luminos_viu"), ("Natural (exact ca în poză)", "natural"), ("Luminos", "luminos"),
                ("Contrast mediu", "mediu"), ("Viu", "viu")]
def _stil():
    return STILURI_CULORI.get(CFG.get("stil_culori") or "natural", STILURI_CULORI["natural"])
def _forta():
    lum, con, sat, cl = _stil(); return max(cl - 1, con - 1, 0) * 4

def imbunatateste(o, contrast=None, culoare=None, claritate=None):
    """Aplica stilul de culori ales (valorile primite sunt ignorate: stilul e acelasi la toate produsele)."""
    lum, con, sat, cl = _stil()
    if (lum, con, sat, cl) == (1.0, 1.0, 1.0, 1.0): return o
    al = o.getchannel("A"); a = np.asarray(o.convert("RGB")).astype(np.float32)
    m = np.asarray(al) > 40
    medie = a[m].mean() if m.any() else 128.0                      # contrastul se face fata de produs, nu de fundal
    a = (a - medie) * con + medie
    a = a * lum + (lum - 1) * 30
    p = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if sat != 1.0: p = ImageEnhance.Color(p).enhance(sat)
    if cl != 1.0: p = ImageEnhance.Sharpness(p).enhance(cl)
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
def _hex(t):
    t = (t or "").strip().lstrip("#")
    if len(t) != 6: return None
    try: return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError: return None

def culoare_banda(col):
    """Culoarea burtierei: automat (dupa produs) sau cea aleasa in Setari → Aspect."""
    return (_hex(CFG.get("culoare_banda")) if CFG.get("culori_mod") == "personalizat" else None) or col

def culoare_rame(col):
    """Culoarea ramelor lupelor si a liniilor: automat (ca burtiera) sau cea aleasa."""
    return (_hex(CFG.get("culoare_rame")) if CFG.get("culori_mod") == "personalizat" else None) or culoare_banda(col)

def deseneaza_banda(c, text, sku, col):
    col = culoare_banda(col)
    d = ImageDraw.Draw(c); yb = S - M - BANDA_H
    d.rounded_rectangle((M, yb, S - M, S - M), radius=18, fill=col)
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]; tc = "white" if lum < 160 else (20, 20, 20)
    if CFG.get("culori_mod") == "personalizat" and _hex(CFG.get("culoare_text")): tc = _hex(CFG.get("culoare_text"))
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

def poza_simpla(o, text=None, sku="", col=(34, 34, 38), taiat_jos=False, taiat_sus=False, rezerva=False, lipit=()):
    """Produs pe patrat alb. Prim-planurile taiate de cadru se lipesc de margine, fara umbra.
    rezerva=True: lasa liber locul burtierei (produsul are aceeasi marime ca in pozele cu burtiera).
    lipit: marginile pe care produsul era taiat in poza originala (se aseaza lipit de marginea pozei finale)."""
    taiat_jos = taiat_jos or "jos" in lipit; taiat_sus = taiat_sus or "sus" in lipit
    Hc = inaltime_utila(bool(text) or rezerva); c = Image.new("RGB", (S, S), "white")
    if taiat_jos:
        s = min((S - 2 * M) * 0.97 / o.width, (Hc + M) / o.height)
    else:
        f = 0.97 if taiat_sus else 0.94
        s = min((S - 2 * M) * f / o.width, Hc * f / o.height)
    if "stanga" in lipit or "dreapta" in lipit: s = min(s * 1.02, (S - M) / o.width)
    r = o.resize((int(o.width * s), int(o.height * s)), Image.LANCZOS); x = (S - r.width) // 2
    if "stanga" in lipit and "dreapta" not in lipit: x = 0
    elif "dreapta" in lipit and "stanga" not in lipit: x = S - r.width
    if taiat_jos: y = (M + Hc - r.height) if (text or rezerva) else (S - r.height)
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
    shift = int(gap - min(gaps))            # cea mai mica distanta (la varfuri) = gap: schiurile nu se ating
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
    if lab[..., 0][a > 200].mean() < 120 and _forta() > 0:          # contrast local doar pe schiuri inchise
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
        # varfurile sunt mai late decat mijlocul: schiurile nu au voie sa se atinga nicaieri pe lungime
        Al = np.array(left)[..., 3] > 40; Ar = np.array(right)[..., 3] > 40
        h_ = min(Al.shape[0], Ar.shape[0]); dmin = None
        for y in range(0, h_, 3):
            if Al[y].any() and Ar[y].any():
                d = np.nonzero(Al[y])[0].max() - np.nonzero(Ar[y])[0].min()
                dmin = d if dmin is None else max(dmin, d)
        if dmin is not None: xr = max(xr, int(dmin + max(GAP * 0.6, 8)))
        pair = Image.new("RGBA", (max(left.width, xr + right.width), max(left.height, right.height)), (0, 0, 0, 0))
        pair.alpha_composite(left, (0, 0)); pair.alpha_composite(right, (xr, 0)); front = pair
    else:
        raport.append("Nu am putut separa cele două schiuri")
        GAP = int(2.0 * front.height / cm)
    if front.height < (2600 if CFG.get("claritate") == "puternica" else 1400):   # marire AI: lupele raman clare
        h0 = front.height; front = mareste_decupaj(front); GAP = int(GAP * front.height / h0)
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
            c.paste(z_, (x, y), mk); d.rounded_rectangle((x, y, x + sw_, y + lh), radius=rr, outline=culoare_rame(COL), width=9)
            my = py0 + int(yc * sc); row = AP[int(np.clip(my - py0, 0, AP.shape[0] - 1))]; xs = np.nonzero(row)[0]
            ex = (px0 + xs.min() - 14) if side == "L" else (px0 + xs.max() + 14)
            sageata(d, x + sw_ if side == "L" else x, int(np.clip(my, y + 50, y + lh - 50)), ex, my, culoare_rame(COL))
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

    def cadru(o, cu_text):
        """Toate pozele simple in acelasi cadru: cu burtiera (sau locul ei liber) ca la colaje; fara burtiera = tot patratul."""
        Hc = inaltime_utila(cu_text); s_ = min((S - 2 * M) * .96 / o.width, Hc * .97 / o.height)
        r = o.resize((int(o.width * s_), int(o.height * s_)), Image.LANCZOS)
        c = Image.new("RGB", (S, S), "white"); c.paste(r, ((S - r.width) // 2, M + (Hc - r.height) // 2), r)
        if cu_text and CFG.get("uniformizare", "burtiera") == "burtiera": deseneaza_banda(c, text, sku, COL)
        return c
    VF = pereche_distantata(seg(0, b - 40 * pxcm), GAP)
    LG = pereche_distantata(seg(b - 44 * pxcm, b + 22 * pxcm), GAP)
    CD = pereche_distantata(seg(b - 5 * pxcm, front.height), GAP)
    cu = [d1(True), bc4(True), cadru(VF, True), cadru(LG, True), cadru(CD, True), diagonala(True), cadru(front, True)]
    fara = [d1(False), bc4(False), cadru(VF, False), cadru(LG, False), cadru(CD, False), diagonala(False), cadru(front, False)]
    if poze.get(9):                  # talpa: perechea vazuta de sus langa talpa (clientii vor sa vada starea talpii)
        try:
            T = schi_decupaj(incarca(poze[9]))
            def fata_talpa(cu_text):
                Hc = inaltime_utila(cu_text); c = Image.new("RGB", (S, S), "white"); d = ImageDraw.Draw(c); pw = (S - 2 * M - G) // 2
                Ht = min(min(Hc * 0.97, o.height * pw * 0.95 / o.width) for o in (front, T))
                for i, o in enumerate((front, T)):
                    x = M + i * (pw + G); d.rounded_rectangle((x, M, x + pw, M + Hc), radius=18, fill=PANEL)
                    sc = Ht / o.height; r = o.resize((int(o.width * sc), int(o.height * sc)), Image.LANCZOS)
                    c.paste(r, (x + (pw - r.width) // 2, M + (Hc - r.height) // 2), r)
                if cu_text: deseneaza_banda(c, text, sku, COL)
                return c
            # 7 poze: perechea de sus + talpa intr-o singura poza, in locul perechii simple
            cu[6] = fata_talpa(True); fara[6] = fata_talpa(False)
        except Exception as e:
            raport.append(f"Poza cu talpa nu a putut fi folosită: {e}")
    return (cu, fara), raport

# ============================================================ CLAPARI SI BOOTS
ZONE_CLAPARI = [("liner", 0.68, 0.10, 0.42), ("catarame", 0.52, 0.37, 0.72), ("manseta", 0.84, 0.60, 0.34)]
ZONE_BOOTS = [("siret", 0.48, 0.30, 0.42), ("logo", 0.66, 0.70, 0.62), ("talpa", 0.78, 0.93, 0.42)]

# Clapari: zonele lupelor in colajul V1, ca fractiuni din conturul claparului vazut din lateral (varful in stanga):
# (x0, y0, x1, y1) zona marita, (ax, ay) punctul de pe clapar din care pleaca linia
ZONE_CLAPARI_V1 = [((.35, .135, .92, .54), (.58, .305)),     # mansea + catarama de sus
                   ((.13, .53, .63, .89), (.35, .68)),       # cataramele de pe picior
                   ((-.01, .80, .36, 1.01), (.10, .96)),     # varful talpii
                   ((.64, .80, 1.01, 1.01), (.82, .97))]     # calcaiul talpii

# Boots: aceleasi 4 lupe ca la clapari (de sus in jos): partea de sus cu rotita BOA/siretul si botosul,
# panoul lateral, varful, calcaiul
ZONE_BOOTS_V1 = [((.27, .10, .90, .48), (.37, .34)),
                 ((.40, .44, .95, .68), (.66, .55)),
                 ((-.01, .62, .42, 1.01), (.14, .88)),
                 ((.60, .64, 1.01, 1.01), (.86, .92))]

def varf_in_dreapta(o):
    """Laterala claparului: varful (partea lunga si joasa) e in dreapta? Dupa forma conturului."""
    A = np.asarray(o.getchannel("A")) > 40; h, w = A.shape
    if h < 50 or w < 50: return False
    sus = A[int(h * .05):int(h * .40)]; xs = np.nonzero(sus.any(0))[0]
    jos = A[int(h * .80):int(h * .97)]; xj = np.nonzero(jos.any(0))[0]
    if not len(xs) or not len(xj): return False
    cx = (xs.min() + xs.max()) / 2
    return (xj.max() - cx) > (cx - xj.min()) * 1.15

def indreapta_talpa(o, max_grade=8):
    """Clapar / pereche de clapari usor inclinati: talpa ajunge orizontala."""
    A = np.asarray(o.getchannel("A")) > 40; h, w = A.shape
    cols = np.arange(w); jos = np.array([np.nonzero(A[:, x])[0].max() if A[:, x].any() else -1 for x in cols])
    ok = jos > h * .7
    st = cols[ok & (cols < w * .38)]; dr = cols[ok & (cols > w * .62)]
    if len(st) < 10 or len(dr) < 10: return o
    ys = np.percentile(jos[st], 90); yd = np.percentile(jos[dr], 90)
    ang = np.degrees(np.arctan2(yd - ys, np.median(dr) - np.median(st)))
    if abs(ang) < 0.6 or abs(ang) > max_grade: return o
    return strans(o.rotate(ang, expand=True, resample=Image.BICUBIC), 40)

def gaseste_eticheta_marime(o):
    """Pe poza din spate a claparilor: eticheta cu marimea (ex. 245 / 288mm / 104mm). Intoarce cutia sau None."""
    a = np.asarray(o.convert("RGB")); al = np.asarray(o.getchannel("A")) > 40
    g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY); H, W = g.shape
    k = max(9, int(H * 0.02)) | 1
    bh = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    m = ((bh > 60) & (g < 110) & al).astype(np.uint8)
    m &= (cv2.blur(g, (k * 2 + 1, k * 2 + 1)) > 150).astype(np.uint8)
    n, lb, st, _ = cv2.connectedComponentsWithStats(m)
    ch = np.zeros_like(m)
    for i in range(1, n):
        x, y, w, h, ar = st[i]
        if 0.006 * H < h < 0.05 * H and w < 0.06 * W and ar > 12 and w < 2.5 * h and y < 0.6 * H: ch[lb == i] = 1
    blk = cv2.dilate(ch, cv2.getStructuringElement(cv2.MORPH_RECT, (max(3, int(H * .025)), max(3, int(H * .012)))))
    n, lb, st, _ = cv2.connectedComponentsWithStats(blk); best = None
    for i in range(1, n):
        x, y, w, h, ar = st[i]
        if h > 1.6 * w or w > 4 * h: continue                 # scrisul vertical (ROSSIGNOL) sau text lung
        sub = cv2.connectedComponentsWithStats(ch[y:y + h, x:x + w])
        cnt = sub[0] - 1
        if cnt < 5: continue
        # cod de bare / eticheta de inchiriere: multe linii subtiri si inalte -> nu e eticheta cu marimea
        mz = m[y:y + h, x:x + w]; nb, _, sb, _ = cv2.connectedComponentsWithStats(mz)
        if sum(1 for j in range(1, nb) if sb[j, 3] > 3.5 * sb[j, 2] and sb[j, 3] > 0.01 * H) >= 6: continue
        if cnt > 24: continue
        reg = g[y:y + h, x:x + w]
        if np.percentile(reg, 60) < 170: continue          # eticheta e tiparita pe plastic deschis
        X0, Y0 = max(0, x - w), max(0, y - h); X1, Y1 = min(W, x + 2 * w), min(H, y + 2 * h)
        jur = g[Y0:Y1, X0:X1][al[Y0:Y1, X0:X1]]
        if len(jur) == 0 or np.median(jur) < 160: continue  # in jur: plasticul alb al claparului, nu clapar inchis
        sc = cnt * max(sub[2][1:, 3])
        if best is None or sc > best[0]: best = (sc, (x, y, x + w, y + h))
    return best[1] if best else None

def _pe_alb(o):
    w = Image.new("RGB", o.size, "white"); w.paste(o, mask=o.getchannel("A")); return w

def _decupeaza_zona(src, box, w, h):
    """Zona din poza, adusa la proportia lupei (completata cu alb daca iese din poza)."""
    x0, y0, x1, y1 = box; cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; bw, bh = max(x1 - x0, 4), max(y1 - y0, 4)
    if bw / bh > w / h: bh = bw * h / w
    else: bw = bh * w / h
    c = Image.new("RGB", (int(bw), int(bh)), "white"); c.paste(src, (int(-(cx - bw / 2)), int(-(cy - bh / 2))))
    return c.resize((w, h), Image.LANCZOS)

def _lupa(c, img, x, y, w, h, col):
    rr = int(min(w, h) * .1); mk = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mk).rounded_rectangle((0, 0, w - 1, h - 1), radius=rr, fill=255)
    c.paste(img, (x, y), mk); ImageDraw.Draw(c).rounded_rectangle((x, y, x + w, y + h), radius=rr, outline=col, width=8)

def _linie(c, p, q, col):
    d = ImageDraw.Draw(c); r = 15
    d.line([p, q], fill=col, width=6)
    d.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill="white", outline=col, width=6)

def gaseste_marime_tiparita(o):
    """Boots: marimea tiparita cu alb pe botos (ex. „9.5 / 27.5”), in jumatatea de sus a pozei din spate.
    Cauta cel putin 3 cifre albe, apropiate, pe material inchis. None daca nu o gaseste."""
    a = np.asarray(o.convert("RGB")); al = np.asarray(o.getchannel("A")) > 40
    H, W = al.shape; g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    zona = np.zeros_like(al); zona[:int(H * .5)] = True
    br = ((g > 185) & al & zona).astype(np.uint8)
    n, lb, st, cen = cv2.connectedComponentsWithStats(br, 8)
    cand = []
    for i in range(1, n):
        x, y, w, h, ar = st[i]
        if not (0.012 * H <= h <= 0.07 * H and 0.3 <= h / max(w, 1) <= 4.5 and ar >= 0.15 * w * h): continue
        # context intunecat in jur (cifre albe pe material negru)
        x0, y0, x1, y1 = max(x - w, 0), max(y - h // 2, 0), min(x + 2 * w, W), min(y + h + h // 2, H)
        inel = g[y0:y1, x0:x1][(lb[y0:y1, x0:x1] != i) & al[y0:y1, x0:x1]]
        if len(inel) < 20 or np.median(inel) > 95: continue
        cand.append((x, y, w, h))
    # grupuri: componente apropiate (cifre de pe aceeasi eticheta)
    grup = []
    for c in sorted(cand, key=lambda c: c[0]):
        for gg in grup:
            gx0 = min(t[0] for t in gg); gy0 = min(t[1] for t in gg); gx1 = max(t[0] + t[2] for t in gg); gy1 = max(t[1] + t[3] for t in gg)
            hm = np.median([t[3] for t in gg])
            if c[0] <= gx1 + 1.2 * hm and c[0] + c[2] >= gx0 - 1.2 * hm and c[1] <= gy1 + 1.6 * hm and c[1] + c[3] >= gy0 - 1.6 * hm \
                    and 0.5 <= c[3] / hm <= 2:
                gg.append(c); break
        else:
            grup.append([c])
    grup = [gg for gg in grup if len(gg) >= 3]
    if not grup: return None
    gg = max(grup, key=lambda gg: (len(gg), -min(t[0] for t in gg)))
    x0 = min(t[0] for t in gg); y0 = min(t[1] for t in gg); x1 = max(t[0] + t[2] for t in gg); y1 = max(t[1] + t[3] for t in gg)
    if (x1 - x0) > 0.4 * W or (y1 - y0) > 0.25 * H: return None
    return (int(x0), int(y0), int(x1), int(y1))

def proceseaza_incaltaminte(sku, poze, info, zone, varf_dreapta=None, inverseaza_fata_spate=False):
    raport = []
    if poze.get(0) is None: return None, ["Lipsă poza laterală (SKU.jpg)"]
    clapari = zone is ZONE_CLAPARI
    def pregateste(p):
        rgb = incarca(p)
        if CFG["sterge_sfoara"]:
            rgb, n = sterge_sfoara(rgb)
        return rgb
    def taie(p, drept=True):
        o = strans(imbunatateste(decupeaza_ai(pregateste(p)))); m = set(_CTX.margini)
        return (indreapta_talpa(o) if drept else o), m
    lat, m_lat = taie(poze[0]); COL = culoare_dominanta(lat); text = info.get("text")
    if varf_dreapta is None: varf_dreapta = varf_in_dreapta(lat)        # nebifat in „Refă”: il recunoaste singur
    bw, bh = lat.size
    ordine = ((1, "spate"), (2, "față")) if inverseaza_fata_spate else ((2, "spate"), (1, "față"))
    alte = {}
    for idx, nume in ordine:
        if poze.get(idx) is None:
            raport.append(f"Lipsă poza {nume} (SKU.{idx}.jpg)"); continue
        alte[nume] = taie(poze[idx])
    eticheta = None
    if "spate" in alte:                       # lupa pe marime (clapari si boots), daca o gasesc in poza din spate
        try:
            bx = gaseste_eticheta_marime(alte["spate"][0])
            if not bx and not clapari: bx = gaseste_marime_tiparita(alte["spate"][0])
            if bx:
                x0, y0, x1, y1 = bx; pw, ph = (x1 - x0) * .35, (y1 - y0) * .35
                eticheta = (x0 - pw, y0 - ph, x1 + pw, y1 + ph)
        except Exception as e:
            print("Eticheta marime:", e)

    def principala(cu_text):
        Hc = inaltime_utila(cu_text); s_ = min((S - 2 * M) * 0.96 / bw, Hc * 0.96 / bh)
        B = lat.resize((int(bw * s_), int(bh * s_)), Image.LANCZOS)
        c = Image.new("RGB", (S, S), "white"); x = (S - B.width) // 2; y = M + (Hc - B.height) // 2
        if "jos" in m_lat: y = M + Hc - B.height
        umbra(c, x + int(B.width * .06), x + int(B.width * .94), y + B.height); c.paste(B, (x, y), B)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def lupe_v1(cu_text):
        """Colajul V1: produsul mare in stanga, lupele una sub alta in dreapta, fara texte."""
        Hc = inaltime_utila(cu_text); c = Image.new("RGB", (S, S), "white")
        src = _pe_alb(lat); zz = []; COLR = culoare_rame(COL)
        for (x0, y0, x1, y1), (ax, ay) in (ZONE_CLAPARI_V1 if clapari else ZONE_BOOTS_V1):
            if varf_dreapta: x0, x1, ax = 1 - x1, 1 - x0, 1 - ax
            zz.append(((x0 * bw, y0 * bh, x1 * bw, y1 * bh), (ax, ay)))
        n = len(zz) + (1 if eticheta else 0); g = G + 6
        lw = int(S * 0.28); lh = (Hc - g * (n - 1)) // n; lx = S - M - lw
        zw = lx - M - 70; s_ = min(zw / bw, (Hc - 50) / bh)
        B = lat.resize((int(bw * s_), int(bh * s_)), Image.LANCZOS)
        bx0 = M + (zw - B.width) // 2; by0 = M + (Hc - B.height) // 2
        umbra(c, bx0 + int(B.width * .06), bx0 + int(B.width * .94), by0 + B.height); c.paste(B, (bx0, by0), B)
        for i, (box, (ax, ay)) in enumerate(zz):
            y = M + i * (lh + g)
            _lupa(c, _decupeaza_zona(src, box, lw, lh), lx, y, lw, lh, COLR)
            _linie(c, (bx0 + int(ax * B.width), by0 + int(ay * B.height)), (lx, y + lh // 2), COLR)
        if eticheta:
            y = M + len(zz) * (lh + g)
            _lupa(c, _decupeaza_zona(_pe_alb(alte["spate"][0]), eticheta, lw, lh), lx, y, lw, lh, COLR)
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def spate_fata(nume, cu_text):
        o, mg = alte[nume]
        c = poza_simpla(o, text if cu_text else None, sku, COL, lipit=mg)
        if nume == "spate" and eticheta:                 # lupa pe marime, in coltul din dreapta sus
            Hc = inaltime_utila(cu_text); s_ = min((S - 2 * M) * 0.94 / o.width, Hc * 0.94 / o.height)
            if "jos" in mg or "sus" in mg: s_ = min((S - 2 * M) * 0.97 / o.width, (Hc + M) / o.height)
            w_, h_ = int(S * .21), int(S * .15); x_, y_ = S - M - w_, M
            _lupa(c, _decupeaza_zona(_pe_alb(o), eticheta, w_, h_), x_, y_, w_, h_, culoare_rame(COL))
            ox = (S - int(o.width * s_)) // 2
            if "stanga" in mg and "dreapta" not in mg: ox = 0
            oy = M + (Hc - int(o.height * s_)) // 2 if not ("jos" in mg or "sus" in mg) else \
                ((M + Hc - int(o.height * s_)) if "jos" in mg else 0)
            ex = ox + int((eticheta[0] + eticheta[2]) / 2 * s_); ey = oy + int((eticheta[1] + eticheta[3]) / 2 * s_)
            _linie(c, (ex, ey), (x_, y_ + h_ // 2), culoare_rame(COL))
        return c

    # ordinea pozelor: laterala, colaj cu lupe, fata, spate (cu lupa pe marime)
    rez_cu = [principala(True), lupe_v1(True)]; rez_fara = [principala(False), lupe_v1(False)]
    for nume in ("față", "spate"):
        if nume in alte:
            rez_cu.append(spate_fata(nume, True)); rez_fara.append(spate_fata(nume, False))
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
    ys = np.array([y for y in ys if A[y].any()])
    k = np.polyfit(ys, [np.nonzero(A[y])[0].mean() for y in ys], 1)[0] if len(ys) > 10 else 0.0
    if not np.isfinite(k): k = 0.0
    unghi = float(np.clip(np.degrees(np.arctan(k)), -20, 20))
    B = strans(B.rotate(-unghi, expand=True, resample=Image.BICUBIC), 60); bw, bh = B.size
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
            c.paste(z_, (x, y), mk); d.rounded_rectangle((x, y, x + sw_, y + lh), radius=rr, outline=culoare_rame(COL), width=9)
            my = py0 + int(yc * scP); xs = np.nonzero(AP[int(np.clip(my - py0, 0, AP.shape[0] - 1))])[0]
            ex = (px0 + xs.min() - 14) if side == "L" else (px0 + xs.max() + 14)
            sageata(d, x + sw_ if side == "L" else x, int(np.clip(my, y + 50, y + lh - 50)), ex, my, culoare_rame(COL))
        if cu_text: deseneaza_banda(c, text, sku, COL)
        return c

    def prim_plan(p, cu_text, rezerva=False):
        rgb = incarca(p); o = decupeaza_auto(rgb); al = o.getchannel("A")
        bb = al.point(lambda v: 255 if v > 40 else 0).getbbox() or (0, 0, rgb.width, rgb.height); H0 = rgb.height
        o = strans(imbunatateste(o))
        return poza_simpla(o, text if cu_text else None, sku, COL, taiat_jos=bb[3] >= H0 - 4, taiat_sus=bb[1] <= 4, rezerva=rezerva)

    def fata_talpa(cu_text, T):
        Hc = inaltime_utila(cu_text); c = Image.new("RGB", (S, S), "white"); d = ImageDraw.Draw(c); pw = (S - 2 * M - G) // 2
        # aceeasi lungime pentru fata si talpa (pozele pot fi facute de la distante diferite), cat mai mare in panou
        Ht = min(min(Hc * 0.97, o.height * pw * 0.95 / o.width) for o in (B, T))
        for i, o in enumerate((B, T)):
            x = M + i * (pw + G); d.rounded_rectangle((x, M, x + pw, M + Hc), radius=18, fill=PANEL)
            sc = Ht / o.height; r = o.resize((int(o.width * sc), int(o.height * sc)), Image.LANCZOS)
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
        if CFG.get("uniformizare", "burtiera") == "burtiera": cu.append(prim_plan(P("legaturi"), True))
        else: cu.append(prim_plan(P("legaturi"), False, rezerva=True))
        fara.append(prim_plan(P("legaturi"), False))
    else: raport.append(f"{INFO}Lipsă poza cu legăturile (SKU.{rl['legaturi']}.jpg)")
    return (cu, fara), raport

# ============================================================ CATALOG
INFO = "ℹ "        # observatie doar pentru raport: produsul NU asteapta aprobarea din cauza ei
# cod nou: 26SA1 ; cod vechi din CRM: S99-156, C2-270, 25B1-24, 26CS3-L (codul produsului + marimea)
SKU_RE = re.compile(r"^(\d{2})?([A-Z]+)(\d+)(?:-([A-Z0-9]+))?$")

_SCURTE = {"id": None, "map": {}}
def din_catalog(catalog, sku):
    """Inregistrarea produsului; folderul W77 gaseste si W77-125 din catalog (daca e un singur produs cu acel cod)."""
    r = catalog.get(sku)
    if r is not None or not sku: return r
    if _SCURTE["id"] is not catalog:
        m = {}
        for k in catalog:
            if "-" in k: m.setdefault(k.rsplit("-", 1)[0], []).append(k)
        _SCURTE.update(id=catalog, map=m)
    l = _SCURTE["map"].get(sku) or []
    if len(l) == 1: return catalog[l[0]]
    return catalog.get(cod_scurt(sku)) if cod_scurt(sku) != sku else None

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
    if r is None: r = din_catalog(_catalog_rapid(), sku)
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
    if r is None: r = din_catalog(_catalog_rapid(), sku)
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
        try:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception:
            raise ValueError("Fișierul nu e un Excel .xlsx adevărat (poate e Numbers sau .xls vechi). "
                             "Deschide-l și salvează-l ca .xlsx sau .csv, apoi încarcă-l din nou.")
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

def catalog_automat(folder=None):
    """Incarca singur exporturile noi (.xlsx / .csv) din folderul de catalog (ex. EXPORTURI_2026 din Google Drive).
    Intoarce lista fisierelor incarcate acum."""
    folder = folder if folder is not None else CFG.get("folder_catalog")
    if not folder or not os.path.isdir(folder): return []
    vazute = dict(CFG.get("catalog_auto") or {}); noi = []
    fis = [os.path.join(folder, f) for f in os.listdir(folder)
           if f.lower().endswith((".xlsx", ".csv")) and not f.startswith(("~$", "."))]
    for p in sorted(fis, key=os.path.getmtime):
        t = os.path.getmtime(p)
        if vazute.get(p) and vazute[p] >= t: continue
        try:
            importa_catalog(p); vazute[p] = t; noi.append(os.path.basename(p))
        except Exception as e:
            print("Catalog automat", p, e); vazute[p] = t
    if noi or vazute != (CFG.get("catalog_auto") or {}):
        CFG["catalog_auto"] = vazute
        try:
            c = incarca_setari(); c["catalog_auto"] = vazute; salveaza_setari(c)
        except Exception as e:
            print("Setari", e)
    return noi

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

def marime_din_cod(sku, cat_):
    """25B1-265 -> 26.5 (Mondo), 25C52-27 -> 27, S99-156 -> 156 cm. None daca nu se poate."""
    m = SKU_RE.match(sku or "")
    if not m or not m.group(4) or not m.group(4).isdigit(): return None
    x = m.group(4)
    if cat_ in ("clapari", "boots"):
        v = int(x) / 10 if len(x) == 3 else float(x)
        return v if 10 <= v <= 35 else None
    if cat_ in ("schiuri", "placi"):
        v = float(x)
        return v if LIMITE[cat_][0] <= v <= LIMITE[cat_][1] else None
    return None

def text_banda(cat_, r, sku):
    if not r:
        v = marime_din_cod(sku, cat_)              # fara catalog: macar marimea din cod (25B1-265 -> 26,5)
        if v is None: return sku, None
        if cat_ in ("clapari", "boots"):
            return f"{v:g}".replace(".", ",") + (" Mondo" if cat_ == "clapari" else " cm"), None
        return f"{v:g} cm", v
    if not parse_dimensiune(r.get("dimensiune"))[0] and not re.search(r"\d\s*-\s*\d", r.get("dimensiune") or ""):
        v = marime_din_cod(sku, cat_)              # catalog fara marime: o iau din cod
        if v is not None: r = dict(r, dimensiune=f"{v:g}")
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
        m = NUME_RE.match(stem)
        if m and re.match(r"\d{2}", stem):  # poza cu propriul cod (25B5.jpg intr-un folder „SkiFoto 2025”): codul din nume
            baza, mar, idx = m.group(1), m.group(2), m.group(3)
            if mar and idx is None and mar.isdigit() and len(mar) == 1: mar, idx = None, mar
            return (f"{baza}-{mar}" if mar else baza), int(idx or 0)
        return f, None                 # orice alt nume in folderul produsului (IMG_1234, salomon-max…)
    m = NUME_RE.match(stem)
    if not m: return None, None
    baza, mar, idx = m.group(1), m.group(2), m.group(3)
    if mar and idx is None and mar.isdigit() and len(mar) == 1:     # 26SA1-2 = poza 2, nu marimea 2
        mar, idx = None, mar
    return (f"{baza}-{mar}" if mar else baza), int(idx or 0)
FOLDER_VERIFICARE = "_IN_VERIFICARE"
# Din 2.2.1 toate rezultatele stau intr-un singur folder PROCESAT, cu subfoldere:
FOLDER_PROCESAT = "PROCESAT"
FOLDER_SITE = os.path.join(FOLDER_PROCESAT, "SITE")              # cu burtiera (pentru site / Google Drive)
FOLDER_SITE_FT = os.path.join(FOLDER_PROCESAT, "FARA_TEXT")      # fara burtiera (eBay, Campsider)
FOLDER_GOOGLE = os.path.join(FOLDER_PROCESAT, "GOOGLE")          # prima poza, curata (Google Shopping)
FOLDER_WEBP = os.path.join(FOLDER_PROCESAT, "WEBP")              # pozele pentru site in format WebP
FOLDER_INSTAGRAM = os.path.join(FOLDER_PROCESAT, "INSTAGRAM"); FOLDER_TIKTOK = os.path.join(FOLDER_PROCESAT, "TIKTOK")
FOLDER_SOCIAL = "INSTAGRAM, TIKTOK"
SUBFOLDERE_PROCESAT = ("SITE", "FARA_TEXT", "GOOGLE", "WEBP", "INSTAGRAM", "TIKTOK")
# 2.2.2–2.2.3 mutau pozele originale in <folder poze>/_GATA. Din 2.2.4 folderul cu poze e DOAR CITIT:
# programul nu muta, nu copiaza si nu sterge nimic acolo; ce s-a mutat se pune inapoi (restaureaza_gata).
FOLDER_GATA = "_GATA"
FOLDERE_IGNORATE = {FOLDER_GATA,"PROCESATE", "PROCESAT", "PROCESAT_FARA_TEXT", "FARA_TEXT", "SOCIAL", "INSTAGRAM", "TIKTOK",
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
    fisiere_scanate_tot = fisiere is None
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
        g.setdefault("foldere", set()).add(os.path.dirname(p))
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
        g.setdefault("foldere", set()).add(os.path.dirname(p))
        g["auto"] = True
        g["poze"][max(list(g["poze"]) + [0]) + 1] = p
    if folder and fisiere_scanate_tot:
        # foldere de produs fara nicio poza (ex. 25B5-27 gol): pozele pot veni din „Alte surse de poze”
        for d, sub, fis in os.walk(folder):
            sub[:] = [x for x in sub if x.upper() not in FOLDERE_IGNORATE]
            nume = os.path.basename(d).upper().replace(" ", "")
            if d == folder or sub or not SKU_RE.match(nume) or nume in grupuri: continue
            if any(os.path.splitext(f)[1].lower() in EXT_POZE for f in fis): continue
            rel = os.path.relpath(os.path.dirname(d), folder)
            grupuri[nume] = {"poze": {}, "rel": "" if rel == "." else rel, "auto": stil_crm(nume), "foldere": {d}, "gol": True}
    return grupuri, gresite

def dest_final(iesire, rel, sku): return os.path.join(iesire, FOLDER_SITE, rel, sku)
def dest_verificare(iesire, rel, sku): return os.path.join(iesire, FOLDER_VERIFICARE, rel, sku)
def destinatii(iesire, rel, sku):
    """subfolder din _IN_VERIFICARE -> folderul final."""
    return [("", dest_final(iesire, rel, sku)),
            ("FARA_TEXT", os.path.join(iesire, FOLDER_SITE_FT, rel, sku)),
            ("WEBP", os.path.join(iesire, FOLDER_WEBP, rel, sku))]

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

def _mtime_max(fisiere):
    t = 0
    for p in fisiere:
        try: t = max(t, os.path.getmtime(p))
        except OSError: pass
    return t

def semnatura(poze):
    """Amprenta pozelor originale: nume, marime, data. Se schimba cand pui, scoti sau inlocuiesti o poza."""
    lst = poze.values() if isinstance(poze, dict) else (poze or [])
    out = []
    for p in lst:
        try: st = os.stat(p); out.append([os.path.basename(p), st.st_size, int(st.st_mtime)])
        except OSError: out.append([os.path.basename(p), -1, 0])
    return sorted(out)

def motiv_produs(iesire, rel, sku, poze=None):
    """(stare, motiv). stare: „de aprobat” / „procesat” / „nou”. motiv (pentru „nou”): de ce se proceseaza."""
    if os.path.isdir(dest_verificare(iesire, rel, sku)): return "de aprobat", ""
    d = dest_final(iesire, rel, sku)
    rez = [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(".jpg")] if os.path.isdir(d) else []
    err = citeste_erori(iesire).get(sku)
    if not rez:
        if err: return "nou", f"a avut eroare data trecută: {err.get('mesaj', '')}"
        return "nou", "produs nou (nu are încă poze în PROCESAT)"
    e = citeste_index(iesire).get(sku) or {}
    if e.get("de_refacut"): return "nou", "verificarea finală a găsit: " + e["de_refacut"]
    if (e.get("categorie") or categorie(sku)) in ("clapari", "boots") and e.get("sursa", "colaj") == "colaj" and not e.get("versiune"):
        return "nou", "clăpari / boots: ordinea nouă a pozelor și lupele noi (2.2.6)"
    if e.get("rel", rel) != rel: return "nou", "produsul a fost mutat în alt folder"
    if e.get("crm") is not None and e.get("sursa") == "colaj":           # din 2.2.6: evidenta exacta
        if float(e.get("ts") or 0) < float(CFG.get("reia_de_la") or 0): return "nou", "„Reia tot de la zero”"
        if e["crm"] != semnatura(poze or {}) and not (not poze and not e["crm"]):
            return "nou", "pozele originale s-au schimbat (adăugate, scoase sau înlocuite)"
        return "procesat", ""
    t = _mtime_max(rez)                                                  # produse procesate inainte de 2.2.6
    if t < float(CFG.get("reia_de_la") or 0): return "nou", "„Reia tot de la zero”"
    if t < _mtime_max((poze or {}).values()): return "nou", "pozele originale sunt mai noi decât cele procesate"
    return "procesat", ""

def stare_produs(iesire, rel, sku, poze=None):
    """„de aprobat” daca asteapta in _IN_VERIFICARE; „procesat” daca e in PROCESAT si pozele originale sunt
    aceleasi ca la procesare; altfel „nou”."""
    return motiv_produs(iesire, rel, sku, poze)[0]

# ---------------- erorile ultimei procesari (pentru „Reia doar erorile”)
def _cale_erori(iesire): return os.path.join(iesire, FOLDER_SITE, ".skifoto_erori.json")
def citeste_erori(iesire):
    try:
        with open(_cale_erori(iesire), encoding="utf-8") as f: return json.load(f)
    except Exception:
        return {}
def _scrie_erori(iesire, d):
    p = _cale_erori(iesire); os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False)
    os.replace(p + ".tmp", p)
def inregistreaza_eroare(iesire, sku, rel, mesaj):
    with _LOCK:
        d = citeste_erori(iesire)
        d[sku] = {"rel": rel, "mesaj": str(mesaj)[:300], "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M")}
        _scrie_erori(iesire, d)
def sterge_eroare(iesire, sku):
    with _LOCK:
        d = citeste_erori(iesire)
        if sku in d: d.pop(sku); _scrie_erori(iesire, d)

def restaureaza_gata(folder_poze=None):
    """Pune inapoi in folderul cu poze tot ce au mutat 2.2.2–2.2.3 in _GATA; unde pozele au fost inlocuite cu cele
    dintr-o sursa (_GATA/_INLOCUITE/<cod>), pune inapoi pozele originale si sterge copiile. Intoarce cate a mutat."""
    fp = os.path.abspath(folder_poze or CFG.get("folder_poze") or "")
    gata = os.path.join(fp, FOLDER_GATA)
    if not fp or not os.path.isdir(gata): return 0
    n = 0
    def muta(src, dst):
        nonlocal n
        if os.path.isdir(src):
            os.makedirs(dst, exist_ok=True)
            for x in os.listdir(src): muta(os.path.join(src, x), os.path.join(dst, x))
            try: os.rmdir(src)
            except OSError: pass
        elif not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.move(src, dst); n += 1
    with _LOCK:
        inloc = os.path.join(gata, "_INLOCUITE")
        for x in os.listdir(gata):
            if x != "_INLOCUITE": muta(os.path.join(gata, x), os.path.join(fp, x))
        if os.path.isdir(inloc):
            for sku in os.listdir(inloc):
                src = os.path.join(inloc, sku)
                if not os.path.isdir(src): continue
                tinta = None
                for d, sub, _ in os.walk(fp):
                    sub[:] = [y for y in sub if y.upper() not in FOLDERE_IGNORATE]
                    if os.path.basename(d).upper().replace(" ", "") == sku.upper(): tinta = d; break
                if tinta:                                   # copiile aduse din sursa pleaca, originalele revin
                    for f in os.listdir(tinta):
                        if os.path.splitext(f)[1].lower() in EXT_POZE: os.remove(os.path.join(tinta, f))
                else:
                    tinta = os.path.join(fp, sku)
                muta(src, tinta)
            try: os.rmdir(inloc)
            except OSError: pass
        _curata_goale(gata)
        try: os.rmdir(gata)
        except OSError: pass
    return n

# ---------------- _GATA: pozele originale ale produselor terminate
def folder_gata(folder_poze=None):
    fp = folder_poze or CFG.get("folder_poze") or ""
    return os.path.join(fp, FOLDER_GATA) if fp else None

# ---------------- alte surse de poze (doar citire)
MIN_POZE = 3

def scaneaza_surse(surse=None):
    """[(folder_sursa, {sku: [poze...]})] pentru fiecare sursa din Setari, in ordine."""
    rez = []
    for sursa in (surse if surse is not None else CFG.get("surse_poze") or []):
        if not sursa or not os.path.isdir(sursa): continue
        try:
            g, _ = gaseste_poze(sursa, None)
            rez.append((sursa, {k: [v["poze"][i] for i in sorted(v["poze"])] for k, v in g.items() if v["poze"]}))
        except Exception as e:
            print("Sursa", sursa, e)
    return rez

def plan_surse(grupuri, surse_scanate):
    """Pozele din folderul principal (CRM) au prioritate cand sunt cel putin 3. Altfel: prima sursa cu cel putin 3;
    daca nicio sursa nu are 3, setul cel mai mare (fara amestec). {sku: (folder_sursa, [poze])}"""
    plan = {}
    for sku, g in grupuri.items():
        n0 = len(g.get("poze") or {})
        if n0 >= MIN_POZE: continue
        best = None
        for sursa, idx in surse_scanate:
            p = idx.get(sku) or idx.get(cod_scurt(sku))       # 25B5-27 ia si pozele vechi „25B5” (fara marime)
            if not p: continue
            if len(p) >= MIN_POZE: best = (sursa, p); break
            if len(p) > n0 and (best is None or len(p) > len(best[1])): best = (sursa, p)
        if best: plan[sku] = best
    return plan

def grup_din_sursa(g, sursa, poze):
    """Grupul produsului cu pozele citite direct din sursa (nimic nu se copiaza in folderul cu poze)."""
    g2 = dict(g); g2["poze_crm"] = dict(g.get("poze") or {}); g2["poze"] = {i: p for i, p in enumerate(poze)}; g2["auto"] = True
    g2["din_sursa"] = os.path.basename(os.path.normpath(sursa)); g2.pop("gol", None)
    return g2

def aplica_plan(plan, grupuri):
    for sku, (sursa, p) in plan.items():
        if sku in grupuri: grupuri[sku] = grup_din_sursa(grupuri[sku], sursa, p)
    return grupuri

def reia_de_la_zero(iesire):
    """Toate produsele devin „de procesat” (se refac la urmatorul „Procesează”); lista „De aprobat” se goleste.
    Pozele din PROCESAT raman pana sunt inlocuite de cele noi."""
    CFG["reia_de_la"] = time.time()
    try:
        c = incarca_setari(); c["reia_de_la"] = CFG["reia_de_la"]; salveaza_setari(c)
    except Exception as e:
        print("Setari", e)
    with _LOCK:
        v = os.path.join(iesire, FOLDER_VERIFICARE)
        if os.path.isdir(v): shutil.rmtree(v, ignore_errors=True)
        try: os.remove(cale_index(iesire))
        except OSError: pass
        _INDEX.update(cale=None, mtime=None, date={})

def copiaza_original(iesire, sku, grup, sursa="original"):
    """Pune in PROCESAT pozele originale (produse sarite sau cu eroare), ca PROCESAT sa fie complet."""
    with _LOCK: _copiaza_original(iesire, sku, grup, sursa)

def _copiaza_original(iesire, sku, grup, sursa):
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
    n = 0; cat = _catalog_rapid()
    for sku, g in list(grupuri.items()):
        if motiv_sarit(sku, din_catalog(cat, sku)) and g.get("poze") and \
                stare_produs(iesire, g["rel"], sku, g["poze"]) == "nou":      # bete, casti…: neschimbate in PROCESAT
            try:
                copiaza_original(iesire, sku, g); n += 1
            except Exception as e: print("Copiere", sku, e)
    return n

def verifica(grupuri, catalog, gresite=()):
    """Ce trebuie corectat inainte de procesare."""
    rez = {"nume_gresite": list(gresite), "fara_categorie": [], "sarite": [], "lipsa_catalog": [], "date_suspecte": [], "poze_lipsa": []}
    for sku in sorted(grupuri, key=cheie_sku):
        r = din_catalog(catalog, sku); cat_ = categorie(sku, r)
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

def raport_inainte(grupuri, catalog, gresite=(), folder_poze=None, cu_poze=True, progres=None, plan=None, iesire_raport=None):
    """Ce gaseste programul in folderele cu poze si in catalog, inainte de procesare.
    Intoarce {"rezumat": {...}, "randuri": [(nivel, tip, cod, mesaj), ...]}
    nivel: "rosu" = nu se poate procesa, "portocaliu" = se proceseaza cu observatii, "gri" = informativ."""
    R = []; ok = set(); probleme = set(); copiate = set()
    inf = info_catalog()
    if not inf:
        R.append(("portocaliu", "Catalog", "", "Nu e încărcat niciun catalog: burtierele vor avea doar codul"))
    else:
        try:
            zile = (datetime.datetime.now() - datetime.datetime.strptime(inf["importat"], "%d.%m.%Y %H:%M")).days
            if zile >= 7: R.append(("portocaliu", "Catalog", "", f"Catalogul e încărcat de {zile} zile – încarcă unul nou din MASTER"))
        except Exception:
            pass
    for p in gresite:
        R.append(("rosu", "Nume greșit", "", f"{os.path.basename(p)} – nu știu la ce produs e (în {os.path.basename(os.path.dirname(p))})"))
    lista = sorted(grupuri, key=cheie_sku)
    for i, sku in enumerate(lista):
        if progres: progres(i + 1, len(lista), sku)
        g = grupuri[sku]; r = din_catalog(catalog, sku); cat_ = categorie(sku, r); greu = False
        if len(g.get("foldere") or ()) > 1:
            fl = sorted({os.path.relpath(f, folder_poze) if folder_poze else f for f in g["foldere"]})
            R.append(("portocaliu", "Cod dublat", sku, "Același cod în mai multe foldere: " + " · ".join(fl)))
        mt = motiv_sarit(sku, r)
        if mt:
            R.append(("gri", "Fără colaj", sku, f"{mt} – pozele se copiază neschimbate în PROCESAT")); copiate.add(sku); continue
        if not r:
            R.append(("portocaliu", "Nu e în catalog", sku, "nu există în catalog – burtiera va avea doar codul"))
        else:
            for p in verifica_inregistrare(sku, r):
                R.append(("portocaliu", "Date catalog", sku, p))
            cp = None
            m = SKU_RE.match(sku)
            if m:
                for c_, lst_ in CFG["prefixe"].items():
                    if m.group(2) in [x.upper() for x in lst_]: cp = c_
            cc = categorie_din_text(r.get("categorie") or "") if r.get("categorie") else None
            if cp and cc and cc not in ("sarit",) and cc != cp:
                R.append(("portocaliu", "Categorie", sku, f"în catalog e la {NUME_CATEGORII.get(cc, cc)}, "
                                                         f"codul arată {NUME_CATEGORII.get(cp, cp)}"))
            if stoc(r) == 0: R.append(("gri", "Stoc 0", sku, "stoc 0 în catalog – se procesează oricum"))
        poze = g["poze"]
        if iesire_raport:
            try:
                st_, mot = motiv_produs(iesire_raport, g["rel"], sku, g.get("poze_crm", poze))
                if mot: R.append(("gri", "De ce se procesează", sku, mot))
            except Exception as ex:
                print("Motiv", sku, ex)
        if plan and sku in plan:
            sursa, lst_ = plan[sku]
            R.append(("portocaliu", "Poze din sursă", sku, f"folderul principal are {len(poze)} {'poză' if len(poze) == 1 else 'poze'}; "
                      f"folosesc {len(lst_)} din {os.path.basename(os.path.normpath(sursa))} – verifică la „De aprobat”"))
            ok.add(sku); continue
        if g.get("gol") and not poze:
            R.append(("rosu", "Folder gol", sku, "folderul nu are poze și nu am găsit poze nici în celelalte surse" if CFG.get("surse_poze")
                      else "folderul nu are poze (adaugă poze sau o sursă de poze în Setări)")); probleme.add(sku); continue
        if len(poze) < MIN_POZE and (CFG.get("surse_poze") or []):
            R.append(("portocaliu", "Poze puține", sku, f"are {len(poze)} {'poză' if len(poze) == 1 else 'poze'}; nici în celelalte surse nu sunt mai multe – "
                      "se procesează cu ce are"))
        if g.get("auto") or stil_crm(sku):
            nec = 1 if cat_ == "schiuri" else 3
            if len(poze) < nec:
                R.append(("rosu" if not poze else "portocaliu", "Poze puține", sku, f"are {len(poze)} poze, trebuie cel puțin {nec}")); greu = not poze
        else:
            lipsa = [k for k in POZE_NECESARE[cat_] if k not in poze]
            if cat_ == "schiuri" and 0 in poze: lipsa = []
            if cat_ in ("placi", "schiuri"): lipsa = []          # rolurile pozelor se recunosc automat
            if 0 in lipsa:
                R.append(("rosu", "Poze lipsă", sku, f"lipsește poza principală {sku}.jpg (laterala)")); greu = True
            elif lipsa:
                R.append(("portocaliu", "Poze lipsă", sku, "lipsește: " + ", ".join(f"{sku}.{k}.jpg" for k in lipsa)))
        if cu_poze:
            try:
                for n_ in avertizari_poze(poze):
                    if n_.startswith("Poze duplicate"): R.append(("gri", "Poze duplicate", sku, n_ + " – a doua poză se sare"))
                    else: R.append(("portocaliu", "Calitate poze", sku, n_))
            except Exception:
                pass
        (probleme if greu else ok).add(sku)
    ordine = {"rosu": 0, "portocaliu": 1, "gri": 2}
    R.sort(key=lambda x: (ordine[x[0]], x[1], cheie_sku(x[2]) if x[2] else ("",)))
    cu_obs = {x[2] for x in R if x[0] == "portocaliu" and x[2]} & ok
    return {"rezumat": {"foldere": len(grupuri), "de_procesat": len(ok), "cu_observatii": len(cu_obs),
                        "nu_se_pot": len(probleme), "copiate": len(copiate), "nume_gresite": len(gresite)},
            "randuri": R, "de_procesat": sorted(ok, key=cheie_sku)}

def scrie_raport_inainte(rap, cale):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Verificare"
    ws.append(["Nivel", "Tip", "Cod", "Ce am găsit"])
    cul = {"rosu": "FFCDD2", "portocaliu": "FFE0B2", "gri": "ECEFF1"}
    num = {"rosu": "Nu se poate procesa", "portocaliu": "Observație", "gri": "Informativ"}
    for niv, tip, cod, msg in rap["randuri"]:
        ws.append([num[niv], tip, cod, msg])
        for c in ws[ws.max_row]: c.fill = PatternFill("solid", fgColor=cul[niv])
    for c in ws[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1A237E")
    for col, w in zip("ABCD", (20, 16, 14, 90)): ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"; wb.save(cale); return cale

_FORME = {}
def forma_obiect(p):
    """(alungire, obiecte_mari, simetrie) din masca AI pe poza micsorata; pastrata in memorie pe durata programului.
    simetrie ~0.9 = pereche vazuta din fata/spate, ~0.6 = un clapar din profil."""
    k = (p, os.path.getmtime(p) if os.path.exists(p) else 0)
    if k in _FORME: return _FORME[k]
    r = (0.0, 0, 1.0, 0.0)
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
            g = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2GRAY)
            interior = cv2.erode((m > 127).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
            lap = np.abs(cv2.Laplacian(g, cv2.CV_32F))
            dens = float(lap[interior].mean()) if interior.any() else 0.0      # legaturi, grafica = multe detalii
            r = (max(h / w, w / h), mari, float(sim), dens)
    except Exception as e:
        print("Forma", p, e)
    _FORME[k] = r
    return r

def alege_fata_talpa(cai):
    """Dintre pozele cu obiectul intreg (cele mai alungite): fata = cea cu legaturi si grafica (multe detalii),
    talpa = cea mai „curata”. Intoarce (fata, talpa sau None)."""
    if not cai: return None, None
    f = {p: forma_obiect(p) for p in cai}
    amax = max(v[0] for v in f.values())
    lungi = [p for p in cai if f[p][0] >= 0.8 * amax]
    if len(lungi) < 2: return max(cai, key=lambda p: f[p][0]), None
    lungi.sort(key=lambda p: f[p][3], reverse=True)
    fata, talpa = lungi[0], lungi[-1]
    if f[talpa][3] > 0.8 * f[fata][3]: return max(lungi, key=lambda p: f[p][0]), None   # nu se deosebesc sigur
    return fata, talpa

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
    auto = bool(grup.get("auto") or stil_crm(sku))
    if cat_ == "schiuri":
        fata, talpa = alege_fata_talpa([poze[k] for k in sorted(poze)])
        pz = {1: fata} if fata else {}
        if talpa: pz[9] = talpa
        return pz, None, auto
    if not auto:
        # nume dupa regula (COD.jpg, COD.1.jpg…): verific totusi ce arata fiecare poza, ca sa nu conteze ordinea
        ordine = [poze[k] for k in sorted(poze)]
        if cat_ in ("clapari", "boots") and len(ordine) > 1:
            sim = sorted((forma_obiect(p)[2], i, p) for i, p in enumerate(ordine))
            lat = sim[0][2] if (sim[0][0] < 0.8 and sim[1][0] - sim[0][0] > 0.06) else poze.get(0, ordine[0])
            rest = [poze[k] for k in sorted(poze) if poze[k] != lat]
            return {i: p for i, p in enumerate([lat] + rest)}, None, False
        if cat_ == "placi" and len(ordine) > 1:
            inv = {v: k for k, v in poze.items()}
            fata, tp = alege_fata_talpa(ordine)
            talpa = inv[tp] if tp else (3 if (3 in poze and len(poze) >= 4) else None)
            cand = [k for k in sorted(poze) if k != talpa]
            intreaga = inv[fata] if fata and inv[fata] in cand else max(cand, key=lambda k: forma_obiect(poze[k])[0])
            rest = [k for k in cand if k != intreaga]
            rl = {"intreaga": intreaga, "nose": rest[0] if rest else 99, "legaturi": rest[1] if len(rest) > 1 else 99,
                  "talpa": talpa if talpa is not None else 99}
            return poze, rl, False
        return poze, None, False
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
    # placi: placa intreaga = cea mai alungita (cu legaturi); talpa daca exista; din rest: nose, apoi legaturi
    intreaga, talpa = alege_fata_talpa(ordine) if len(ordine) > 1 else ((ordine[0] if ordine else None), None)
    rest = [p for p in ordine if p not in (intreaga, talpa)]
    pz = {1: intreaga}
    if rest: pz[0] = rest[0]
    if len(rest) > 1: pz[2] = rest[1]
    if talpa: pz[3] = talpa
    return pz, {"intreaga": 1, "nose": 0, "legaturi": 2, "talpa": 3 if talpa else 99}, True

def avertizari_poze(poze, dubluri=None):
    """Poze neclare (miscate), prea intunecate sau duplicate. dubluri (lista): aici se pun caile pozelor in plus."""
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
            h = cv2.resize(g, (17, 16), interpolation=cv2.INTER_AREA); hb = (h[:, 1:] > h[:, :-1]).flatten()
            cm = np.asarray(ImageOps.exif_transpose(im).convert("RGB").resize((48, 48))).reshape(-1, 3).mean(0) \
                if im.mode != "L" else np.array([g.mean()] * 3)
            for n2, h2, c2 in hashuri:     # aceeasi poza de doua ori: forma SI culorile aproape identice
                if np.count_nonzero(hb != h2) <= 8 and np.abs(cm - c2).max() < 6:
                    note.append(f"Poze duplicate: {n2} și {n}")
                    if dubluri is not None and p not in dubluri: dubluri.append(p)
            hashuri.append((n, hb, cm))
        except Exception as e:
            note.append(f"Nu pot citi poza {n}: {e}")
    return note

def _norm_cod(t): return re.sub(r"[^A-Z0-9]", "", (t or "").upper())

def coduri_bare(path):
    """Codurile de bare / QR citite din poza (etichetele tiparite din DEPOZIT)."""
    if not COD_BARE: return []
    im = Image.open(path); im.draft("RGB", (3000, 3000)); im = ImageOps.exif_transpose(im).convert("RGB")
    if max(im.size) > 3000: im.thumbnail((3000, 3000))
    try:
        return [r.text for r in zxingcpp.read_barcodes(im) if r.text]
    except Exception:
        return []

def verifica_cod_bare(sku, poze):
    """Daca pe produs e eticheta cu cod de bare, codul trebuie sa fie cel al folderului."""
    gasite = []
    for k in sorted(poze):
        try: gasite += coduri_bare(poze[k])
        except Exception: pass
        if gasite: break
    # doar etichetele noastre (cod cu litere, ex. 25B1-24); codurile numerice ale producatorului / de la
    # inchirieri (ex. 300004029156) nu spun nimic despre produs
    gasite = [t for t in gasite if re.search(r"[A-Za-z]", t) and re.search(r"\d", t) and len(_norm_cod(t)) <= 16]
    if not gasite: return []
    s1, s2 = _norm_cod(sku), _norm_cod(cod_scurt(sku))
    for t in gasite:
        n = _norm_cod(t)
        if n in (s1, s2) or (s2 and n.startswith(s2)) or (n and s1.startswith(n)): return []
    return [f"Codul de pe etichetă ({gasite[0]}) nu se potrivește cu folderul {sku}"]

def _amprenta(path):
    im = Image.open(path); im.draft("RGB", (400, 400)); im = ImageOps.exif_transpose(im).convert("RGB"); im.thumbnail((300, 300))
    a = np.asarray(echilibru_alb(im)); hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    fundal = (hsv[..., 2] > 228) & (hsv[..., 1] < 25)
    mk = (~fundal).astype(np.uint8)
    if mk.sum() < 0.04 * mk.size: return None
    h = cv2.calcHist([hsv], [0, 1, 2], mk, [12, 4, 4], [0, 180, 0, 256, 0, 256])
    return cv2.normalize(h, h).flatten()

def poze_straine(poze):
    """O poza care nu seamana (culori) cu celelalte poze ale produsului: probabil e de la alt produs."""
    if len(poze) < 3: return []
    am = {}
    for k in sorted(poze):
        try:
            x = _amprenta(poze[k])
            if x is not None: am[poze[k]] = x
        except Exception:
            pass
    if len(am) < 3: return []
    ks = list(am); d = {}
    for p in ks:
        d[p] = sorted(cv2.compareHist(am[p], am[q], cv2.HISTCMP_BHATTACHARYYA) for q in ks if q != p)
    note = []
    for p in ks:
        altii = [q for q in ks if q != p]
        intre = [cv2.compareHist(am[a], am[b], cv2.HISTCMP_BHATTACHARYYA) for i, a in enumerate(altii) for b in altii[i + 1:]]
        if d[p][0] > 0.62 and d[p][0] > max(intre) + 0.25:
            note.append(f"{INFO}Poza {os.path.basename(p)} pare de la alt produs (culori diferite de celelalte)")
    return note

def proceseaza_produs(sku, grup, catalog, optiuni=None):
    """Proceseaza un produs. optiuni (din fereastra „Refă”): lungime, text, varf_dreapta, inverseaza_fata_spate, roluri."""
    o = optiuni or {}
    r = din_catalog(catalog, sku); cat_ = categorie(sku, r)
    if cat_ is None:
        return {"ok": False, "note": ["Prefix sau categorie neacceptată (ex. bețe, căști, mănuși)"], "rez": None, "cat": None}
    text, L = text_banda(cat_, r, sku)
    if o.get("text"): text = o["text"]
    if o.get("lungime"): L = float(o["lungime"])
    note = [] if r else (["Lipsă în catalog: banda conține codul și mărimea din cod"] if text != sku
                         else ["Lipsă în catalog: banda conține doar SKU-ul"])
    if r and not o.get("text"):
        note += [p for p in verifica_inregistrare(sku, r) if not p.startswith("Lungime necitită") or not o.get("lungime")]
    info = {"text": text, "lungime": L}
    ctx_nou()
    if grup.get("din_sursa"): note.append(f"Poze din {grup['din_sursa']} (nu din folderul principal) – verifică că e același produs")
    dub = []
    note += [f"{INFO}{x} – a doua poză a fost sărită" if x.startswith("Poze duplicate") else x
             for x in avertizari_poze(grup["poze"], dub)]
    if dub and len(grup["poze"]) - len(dub) >= 1:                # aceeasi poza de doua ori: o folosesc o singura data
        grup = dict(grup); grup["poze"] = {k: v for k, v in grup["poze"].items() if v not in dub}
    note += verifica_cod_bare(sku, grup["poze"])
    poze, roluri, crm = poze_pentru_procesare(sku, cat_, grup)
    if cat_ in ("clapari", "boots"):               # acelasi produs din mai multe parti: aceeasi lumina
        note += poze_straine(grup["poze"]); egaleaza_lumina(list(poze.values()))
    if o.get("roluri"):
        if crm:            # rolurile alese in „Refă” se refera la pozele originale ale produsului
            poze = dict(grup["poze"]); roluri = dict({"intreaga": 99, "nose": 99, "legaturi": 99, "talpa": 99}, **o["roluri"])
        else:
            roluri = dict(roluri or {}, **o["roluri"])
    sb = cod_scurt(sku)                       # pe banda: S99, nu S99-156
    if cat_ == "schiuri": rez, n = proceseaza_schiuri(sb, poze, info)
    elif cat_ == "clapari": rez, n = proceseaza_incaltaminte(sb, poze, info, ZONE_CLAPARI, o.get("varf_dreapta") or None, o.get("inverseaza_fata_spate"))
    elif cat_ == "boots": rez, n = proceseaza_incaltaminte(sb, poze, info, ZONE_BOOTS, o.get("varf_dreapta") or None, o.get("inverseaza_fata_spate"))
    else: rez, n = proceseaza_placi(sb, poze, info, roluri)
    n = [x for x in n if ".99." not in x]            # rol fara poza (ex. produs cu 3 poze): nu e o greseala
    if crm:
        n = [x for x in n if "talpa" not in x]
        n = [re.sub(r"\s*\(SKU[^)]*\)", "", x) for x in n]
    else:
        n = [x.replace("(SKU", f"({sku}") for x in n]
    return {"ok": rez is not None, "note": note + n, "rez": rez, "cat": cat_, "text": text, "lungime": L, "r": r,
            "raport": list(getattr(_CTX, "raport", []))}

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

def salveaza_produs(rezultat, folder, sku, surse=None, crm=None):
    """Scrie pozele intr-un folder temporar si abia la final il pune in locul lui: daca programul sau curentul
    se opreste la mijloc, produsul ramane „nou” si se reia de la capat la pornirea urmatoare."""
    tmp = folder + ".tmp"
    if os.path.isdir(tmp): shutil.rmtree(tmp, ignore_errors=True)
    cu, fara = rezultat["rez"]
    fis = _salveaza_lista(cu, tmp, sku)
    if CFG["set_fara_banda"]: _salveaza_lista(fara, os.path.join(tmp, "FARA_TEXT"), sku)
    if CFG.get("set_webp", True):
        d = os.path.join(tmp, "WEBP"); os.makedirs(d, exist_ok=True); dim = int(CFG.get("dimensiune") or 1600)
        for i, im in enumerate(cu):
            w = im.resize((dim, round(im.height * dim / im.width)), Image.LANCZOS) if im.width != dim else im
            os.makedirs(d, exist_ok=True)
            claritate_finala(w).convert("RGB").save(os.path.join(d, nume_poza(sku, i)[:-4] + ".webp"), "WEBP", quality=78, method=5)
    meta = {"sku": sku, "categorie": rezultat["cat"], "note": rezultat["note"], "raport": rezultat.get("raport") or [],
            "text": rezultat.get("text"), "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"),
            "fisiere": fis, "surse": list(surse or []), "crm": crm if crm is not None else semnatura(surse or []),
            "versiune": VERSIUNE}
    with open(os.path.join(tmp, "_info.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    if os.path.isdir(folder): shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    os.replace(tmp, folder)
    return fis

def migreaza_structura(iesire):
    """Trecerea de la 2.2.0: PROCESAT/<produse>, PROCESAT_FARA_TEXT, SOCIAL/INSTAGRAM, SOCIAL/TIKTOK
    ajung in PROCESAT/SITE, PROCESAT/FARA_TEXT, PROCESAT/INSTAGRAM, PROCESAT/TIKTOK. Nu se sterge nimic."""
    if not iesire or not os.path.isdir(iesire): return 0
    n = 0
    with _LOCK:
        def muta_continut(src, dst):
            nonlocal n
            if not os.path.isdir(src): return
            os.makedirs(dst, exist_ok=True)
            for x in os.listdir(src):
                if os.path.abspath(os.path.join(src, x)) == os.path.abspath(dst): continue
                t = os.path.join(dst, x)
                if os.path.exists(t):
                    if os.path.isdir(t) and os.path.isdir(os.path.join(src, x)):
                        muta_continut(os.path.join(src, x), t); continue
                    continue
                shutil.move(os.path.join(src, x), t); n += 1
        pr = os.path.join(iesire, FOLDER_PROCESAT)
        if os.path.isdir(pr):
            vechi = [x for x in os.listdir(pr) if x not in SUBFOLDERE_PROCESAT]
            if vechi:
                site = os.path.join(iesire, FOLDER_SITE); os.makedirs(site, exist_ok=True)
                for x in vechi:
                    t = os.path.join(site, x)
                    if not os.path.exists(t): shutil.move(os.path.join(pr, x), t); n += 1
        muta_continut(os.path.join(iesire, "PROCESAT_FARA_TEXT"), os.path.join(iesire, FOLDER_SITE_FT))
        muta_continut(os.path.join(iesire, "SOCIAL", "INSTAGRAM"), os.path.join(iesire, FOLDER_INSTAGRAM))
        muta_continut(os.path.join(iesire, "SOCIAL", "TIKTOK"), os.path.join(iesire, FOLDER_TIKTOK))
        for d in ("PROCESAT_FARA_TEXT", "SOCIAL"):
            p = os.path.join(iesire, d)
            if os.path.isdir(p): _curata_goale(p)
        if n: _INDEX.update(cale=None, mtime=None, date={})
    return n

def curata_neterminate(iesire):
    """Folderele .tmp ramase dupa o oprire brusca."""
    for p in glob.glob(os.path.join(iesire, FOLDER_VERIFICARE, "**", "*.tmp"), recursive=True):
        if os.path.isdir(p): shutil.rmtree(p, ignore_errors=True)

def produse_de_aprobat(iesire):
    """Lista (rel, sku, info) din folderul _IN_VERIFICARE."""
    baza = os.path.join(iesire, FOLDER_VERIFICARE); lst = []
    for p in glob.glob(os.path.join(baza, "**", "_info.json"), recursive=True):
        folder = os.path.dirname(p); sku = os.path.basename(folder)
        if sku.endswith(".tmp"): continue
        rel = os.path.relpath(os.path.dirname(folder), baza); rel = "" if rel == "." else rel
        try:
            with open(p, encoding="utf-8") as f: info = json.load(f)
        except Exception:
            info = {"note": [], "fisiere": []}
        lst.append((rel, sku, info))
    return sorted(lst, key=lambda x: cheie_sku(x[1]))

def aproba(iesire, rel, sku):
    """Muta pozele din _IN_VERIFICARE in PROCESAT, PROCESAT_FARA_TEXT, SOCIAL, EBAY, GOOGLE si PROCESAT_WEBP."""
    with _LOCK: return _aproba(iesire, rel, sku)

def _aproba(iesire, rel, sku):
    src = dest_verificare(iesire, rel, sku)
    try:
        with open(os.path.join(src, "_info.json"), encoding="utf-8") as f: info = json.load(f)
    except Exception:
        info = {}
    for sub, dst in destinatii(iesire, rel, sku):
        d = os.path.join(src, sub) if sub else src
        jpg = [f for f in os.listdir(d) if f.lower().endswith((".jpg", ".webp"))] if os.path.isdir(d) else []
        if not jpg: continue
        if os.path.isdir(dst): shutil.rmtree(dst, ignore_errors=True)
        os.makedirs(dst, exist_ok=True)
        for f in jpg: shutil.move(os.path.join(d, f), os.path.join(dst, f))
    shutil.rmtree(src, ignore_errors=True)
    _curata_goale(os.path.join(iesire, FOLDER_VERIFICARE))
    idx = citeste_index(iesire)
    idx[sku] = {"rel": rel, "sursa": "colaj", "fisiere": info.get("fisiere") or [], "categorie": info.get("categorie"),
                "text": info.get("text"), "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"), "predat": False,
                # evidenta: din ce poze s-a facut produsul (verificarea finala si „ce e de procesat” se bazeaza pe ea)
                "ts": time.time(), "crm": info.get("crm"), "surse": info.get("surse") or [], "versiune": info.get("versiune"),
                "note": info.get("note") or []}
    scrie_index(iesire, idx); sterge_eroare(iesire, sku)
    try: scrie_lista_zilei(iesire)
    except Exception as e: print("Lista site", e)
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
    # pozele originale raman in folderul de lucru: refaci pozele si procesezi din nou

def trebuie_aprobat(rezultat):
    a = CFG.get("aprobare") or "avertizari"
    if a == "toate": return True
    if a == "niciuna": return False
    return any(not str(n).startswith(INFO) for n in (rezultat.get("note") or []))

# ============================================================ VERIFICAREA FINALA (2.2.6)
# Compara folderul cu poze (CRM, doar citit) cu PROCESAT, produs cu produs. Nimic nu se sterge:
#   grav   -> produsul iese din PROCESAT si asteapta la „De aprobat” (sa nu ajunga gresit pe site)
#   marunt -> ramane in PROCESAT, apare in raport si se reface singur la procesarea urmatoare
#   info   -> doar in raport
# Produsele din PROCESAT care nu mai exista in folderul cu poze (orfani) si fisierele straine -> _DE_STERS.
FOLDER_DE_STERS = "_DE_STERS"
SETURI_VECHI = ("GOOGLE", "INSTAGRAM", "TIKTOK")
PRAG_VIZUAL = 0.40          # distanta de culori peste care pozele procesate „nu seamana” cu originalele

def _loc_de_sters(iesire, *parti):
    baza = os.path.join(iesire, FOLDER_DE_STERS, datetime.datetime.now().strftime("%Y-%m-%d"), *parti)
    d, k = baza, 2
    while os.path.exists(d): d = f"{baza} ({k})"; k += 1
    os.makedirs(os.path.dirname(d), exist_ok=True)
    return d

def muta_de_sters(iesire, rel, sku):
    """Toate pozele produsului din PROCESAT (toate seturile) -> _DE_STERS/<data>/<set>/... Nu se sterge nimic."""
    n = 0
    with _LOCK:
        for sub in ("SITE", "FARA_TEXT", "WEBP") + SETURI_VECHI:
            src = os.path.join(iesire, FOLDER_PROCESAT, sub, rel, sku)
            if os.path.isdir(src):
                shutil.move(src, _loc_de_sters(iesire, sub, rel, sku)); n += 1
        idx = citeste_index(iesire)
        if idx.get(sku, {}).get("rel", rel) == rel and sku in idx: idx.pop(sku); scrie_index(iesire, idx)
    return n

def muta_fisier_de_sters(iesire, cale):
    rel = os.path.relpath(cale, os.path.join(iesire, FOLDER_PROCESAT))
    with _LOCK: shutil.move(cale, _loc_de_sters(iesire, rel))

def retrage_seturi_vechi(iesire):
    """2.2.6 nu mai face GOOGLE, INSTAGRAM, TIKTOK: folderele vechi (cu ordinea veche a pozelor) -> _DE_STERS."""
    n = 0
    if not iesire: return 0
    with _LOCK:
        for sub in SETURI_VECHI:
            src = os.path.join(iesire, FOLDER_PROCESAT, sub)
            if os.path.isdir(src):
                shutil.move(src, _loc_de_sters(iesire, sub)); n += 1
    return n

def retrage(iesire, rel, sku, motiv):
    """Produs cu problema grava: iese din PROCESAT si asteapta la „De aprobat” (Aprobă = inapoi in PROCESAT)."""
    with _LOCK:
        dst = dest_verificare(iesire, rel, sku)
        if os.path.isdir(dst): return False
        e = citeste_index(iesire).get(sku) or {}
        for sub, src in destinatii(iesire, rel, sku):
            if not os.path.isdir(src): continue
            d = os.path.join(dst, sub) if sub else dst; os.makedirs(d, exist_ok=True)
            for f in os.listdir(src): shutil.move(os.path.join(src, f), os.path.join(d, f))
            shutil.rmtree(src, ignore_errors=True)
        os.makedirs(dst, exist_ok=True)
        info = {"sku": sku, "categorie": e.get("categorie"), "text": e.get("text"), "fisiere": e.get("fisiere") or [],
                "surse": e.get("surse") or [], "crm": e.get("crm"), "versiune": e.get("versiune"),
                "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"), "raport": [],
                "note": [f"Verificarea finală: {motiv}"] + [n for n in (e.get("note") or []) if not str(n).startswith("Verificarea finală")]}
        with open(os.path.join(dst, "_info.json"), "w", encoding="utf-8") as f: json.dump(info, f, ensure_ascii=False)
        idx = citeste_index(iesire)
        if sku in idx: idx.pop(sku); scrie_index(iesire, idx)
    return True

# ---------------- blocare: Mac-ul si PC-ul nu proceseaza deodata aceleasi foldere
def _cale_blocare(iesire): return os.path.join(iesire, FOLDER_PROCESAT, ".skifoto_lucru.json")
def blocheaza(iesire):
    """(True, None) daca se poate procesa; (False, cine) daca alt calculator proceseaza acum (semn de viata < 15 min)."""
    import socket
    p = _cale_blocare(iesire); eu = socket.gethostname()
    try:
        with open(p, encoding="utf-8") as f: d = json.load(f)
        if d.get("host") != eu and time.time() - float(d.get("ts") or 0) < 900: return False, d
    except Exception:
        pass
    improspateaza_blocare(iesire); return True, None
def improspateaza_blocare(iesire):
    import socket
    try:
        p = _cale_blocare(iesire); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"host": socket.gethostname(), "pid": os.getpid(), "ts": time.time(),
                       "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M")}, f)
    except Exception as e:
        print("Blocare", e)
def elibereaza(iesire):
    import socket
    try:
        p = _cale_blocare(iesire)
        with open(p, encoding="utf-8") as f: d = json.load(f)
        if d.get("host") == socket.gethostname(): os.remove(p)
    except Exception:
        pass

# ---------------- verificarea
def _amprenta_viz(path):
    """Amprenta de culori tolerantă (pentru verificarea vizuala): nuanta x saturatie x luminozitate, netezita,
    ca stilul de culori (mai viu / mai luminos) sa nu para „alt produs”."""
    im = Image.open(path); im.draft("RGB", (400, 400)); im = ImageOps.exif_transpose(im).convert("RGB"); im.thumbnail((240, 240))
    hsv = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2HSV)
    mk = (~((hsv[..., 2] > 228) & (hsv[..., 1] < 25))).astype(np.uint8)
    if mk.sum() < 0.03 * mk.size: return None
    h = cv2.calcHist([hsv], [0, 1, 2], mk, [18, 3, 3], [0, 180, 0, 256, 0, 256]).astype(np.float32)
    h = h / max(h.sum(), 1)
    h = 0.5 * h + 0.25 * np.roll(h, 1, 0) + 0.25 * np.roll(h, -1, 0)          # nuante vecine (circular)
    h = 0.6 * h + 0.2 * np.roll(h, 1, 1) + 0.2 * np.roll(h, -1, 1)              # saturatie apropiata
    h = 0.6 * h + 0.2 * np.roll(h, 1, 2) + 0.2 * np.roll(h, -1, 2)              # luminozitate apropiata
    return (h / max(h.sum(), 1e-9)).flatten()

def _dhash(path):
    im = Image.open(path); im.draft("L", (300, 300)); g = np.asarray(im.convert("L").resize((9, 8), Image.LANCZOS), np.int16)
    return int("".join("1" if b else "0" for b in (g[:, 1:] > g[:, :-1]).flatten()), 2)

def _numere(t):
    return [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", t or "")]

def verificare_finala(iesire, grupuri, catalog=None, aplica=True, progres=None):
    """Verifica toate produsele. Intoarce {"rezumat", "randuri": [dict(nivel, tip, sku, rel, mesaj, actiune)]}."""
    R = []
    def rand(niv, tip, sku, rel, msg, act=""): R.append(dict(nivel=niv, tip=tip, sku=sku, rel=rel, mesaj=msg, actiune=act))
    idx = dict(citeste_index(iesire)); erori = citeste_erori(iesire)
    site = os.path.join(iesire, FOLDER_SITE); ft_b = os.path.join(iesire, FOLDER_SITE_FT); wp_b = os.path.join(iesire, FOLDER_WEBP)
    vizual = CFG.get("verificare_vizuala", True); webp = CFG.get("set_webp", True)
    grave, refacut, orfani, straine = {}, {}, [], []
    # 1) ce e in PROCESAT/SITE
    in_site = {}
    if os.path.isdir(site):
        for d, subs, fis in os.walk(site):
            if os.path.basename(d).endswith(".tmp"): continue
            if any(f.lower().endswith((".jpg", ".jpeg", ".png")) for f in fis) and d != site:
                rel = os.path.relpath(os.path.dirname(d), site); in_site[(("" if rel == "." else rel), os.path.basename(d))] = d
    for (rel, sku), d in sorted(in_site.items(), key=lambda x: cheie_sku(x[0][1])):
        g = grupuri.get(sku)
        if g is None:
            orfani.append((rel, sku)); rand("info", "Orfan", sku, rel, "e în PROCESAT, dar nu mai există în folderul cu poze",
                                            "mutat în _DE_STERS" if aplica else "de mutat în _DE_STERS")
        elif g["rel"] != rel:
            orfani.append((rel, sku)); rand("info", "Mutat", sku, rel, f"în folderul cu poze e acum în „{g['rel'] or '(rădăcină)'}”",
                                            "pozele vechi mutate în _DE_STERS; se procesează la locul nou")
    # 2) fiecare produs din folderul cu poze
    hashuri = {}; lista = sorted(grupuri, key=cheie_sku)
    for i, sku in enumerate(lista):
        if progres: progres(i + 1, len(lista), sku)
        g = grupuri[sku]; rel = g["rel"]; poze = g.get("poze") or {}
        for fo in sorted(g.get("foldere") or ()):
            nm = os.path.basename(fo)
            if nm != sku and nm.strip().upper() == sku:
                rand("info", "Nume folder", sku, rel, f"folderul se numește „{nm}” (spații sau litere mici) – folosesc codul {sku}")
        if len(g.get("foldere") or ()) > 1:
            rand("info", "Cod dublat", sku, rel, "același cod în mai multe foldere: " + " · ".join(sorted(os.path.basename(os.path.dirname(f)) for f in g["foldere"])))
        d = dest_final(iesire, rel, sku)
        if (rel, sku) not in in_site:
            if os.path.isdir(dest_verificare(iesire, rel, sku)): rand("info", "De aprobat", sku, rel, "așteaptă la „De aprobat”")
            elif sku in erori: rand("marunt", "Eroare", sku, rel, f"a avut eroare: {erori[sku].get('mesaj', '')}", "se reia la procesarea următoare")
            elif not poze: rand("info", "Folder gol", sku, rel, "folderul nu are poze")
            else: rand("marunt", "Neprocesat", sku, rel, "nu are încă poze în PROCESAT", "se procesează la procesarea următoare")
            continue
        e = idx.get(sku) or {}; colaj = e.get("sursa") == "colaj"
        if not colaj and e:                       # bete, casti…: pozele originale copiate neschimbate
            continue
        fis = sorted(f for f in os.listdir(d) if f.lower().endswith((".jpg", ".jpeg", ".png")))
        bune = sorted((f for f in fis if re.fullmatch(re.escape(sku) + r"-\d+\.jpg", f, re.I)),
                      key=lambda f: int(re.search(r"-(\d+)\.jpg$", f, re.I).group(1)))
        for f in fis:
            if f not in bune and colaj:
                straine.append(os.path.join(d, f))
                rand("marunt", "Fișier străin", sku, rel, f"{f} nu e o poză a produsului (alt nume)", "mutat în _DE_STERS" if aplica else "")
        nr = [int(re.search(r"-(\d+)\.jpg$", f, re.I).group(1)) for f in bune]
        if nr != list(range(1, len(nr) + 1)):
            refacut[sku] = "pozele nu sunt numerotate în ordine (lipsește un număr)"
        if e.get("fisiere") and sorted(e["fisiere"]) != sorted(bune) and e.get("sursa") == "colaj":
            refacut[sku] = f"în SITE sunt {len(bune)} poze, la procesare au fost {len(e['fisiere'])}"
        if colaj or not e:
            fd = os.path.join(ft_b, rel, sku); wd = os.path.join(wp_b, rel, sku)
            nft = len([f for f in os.listdir(fd) if f.lower().endswith(".jpg")]) if os.path.isdir(fd) else 0
            if CFG.get("set_fara_banda", True) and nft != len(bune):
                refacut[sku] = f"FARA_TEXT are {nft} poze, SITE are {len(bune)}"
            if webp:
                nw = len([f for f in os.listdir(wd) if f.lower().endswith(".webp")]) if os.path.isdir(wd) else 0
                if nw != len(bune) and sku not in refacut: refacut[sku] = f"WEBP are {nw} poze, SITE are {len(bune)}"
        else:
            fd = None
        for f in bune + ([os.path.join(fd, x) for x in os.listdir(fd)] if fd and os.path.isdir(fd) else []):
            pth = f if os.path.isabs(f) else os.path.join(d, f)
            try:
                if os.path.getsize(pth) < 1024: raise ValueError("fișier gol")
                with Image.open(pth) as im: im.verify()
            except Exception as ex:
                grave[sku] = f"poză stricată: {os.path.basename(pth)} ({ex})"; break
        cat_ = e.get("categorie") or categorie(sku)
        if e.get("text") and cat_ in ("clapari", "boots", "schiuri", "placi"):
            v = marime_din_cod(sku, cat_); nums = _numere(e["text"])
            if v and nums and not any(abs(x - v) < 0.01 for x in nums) and sku not in grave:
                grave[sku] = f"pe burtieră scrie „{e['text']}”, dar codul arată mărimea {f'{v:g}'.replace('.', ',')}"
        if e.get("crm") is not None and e.get("sursa") == "colaj" and e["crm"] != semnatura(poze) and poze:
            rand("marunt", "Poze schimbate", sku, rel, "pozele originale s-au schimbat după procesare", "se reface la procesarea următoare")
        prima = os.path.join(fd, bune[0]) if fd and bune and os.path.exists(os.path.join(fd or "", bune[0])) else (os.path.join(d, bune[0]) if bune else None)
        if prima and (colaj or not e):
            try: hashuri.setdefault(_dhash(prima), []).append((sku, rel))
            except Exception: pass
            if vizual and sku not in grave:
                orig = [p for p in (e.get("surse") or []) if os.path.exists(p)] or list(poze.values())
                try:
                    ap = _amprenta_viz(prima); ao = [x for x in (_amprenta_viz(p) for p in orig[:4]) if x is not None]
                    if ap is not None and ao:
                        dist = min(cv2.compareHist(ap, x, cv2.HISTCMP_BHATTACHARYYA) for x in ao)
                        if dist > PRAG_VIZUAL:
                            grave[sku] = f"pozele procesate nu seamănă cu pozele originale (culori diferite, {dist:.2f}) – poate sunt de la alt produs"
                except Exception as ex:
                    print("Vizual", sku, ex)
    # 3) aceleasi poze la produse diferite
    for h, lst in hashuri.items():
        coduri = {cod_scurt(s_) for s_, _ in lst}
        if len(coduri) > 1:
            for s_, r_ in lst:
                if s_ not in grave:
                    grave[s_] = "aceleași poze ca la " + ", ".join(sorted(x for x, _ in lst if x != s_))
    # 4) catalogul
    if catalog:
        try:
            for x in produse_fara_poze(catalog, grupuri)[:500]:
                cod = x[0] if isinstance(x, (list, tuple)) else (x.get("sku") if isinstance(x, dict) else str(x))
                rand("info", "Fără poze", cod, "", "e în catalog (cu stoc), dar nu are folder cu poze")
        except Exception as ex:
            print("Catalog", ex)
    # 5) actiunile
    for sku, msg in grave.items():
        g = grupuri[sku]; ok = aplica and retrage(iesire, g["rel"], sku, msg)
        rand("grav", "Problemă gravă", sku, g["rel"], msg, "mutat la „De aprobat”" if ok else "")
    for sku, msg in refacut.items():
        if sku in grave: continue
        rand("marunt", "Incomplet", sku, grupuri[sku]["rel"], msg, "se reface la procesarea următoare")
    if aplica:
        for rel, sku in orfani:
            try: muta_de_sters(iesire, rel, sku)
            except Exception as ex: print("Orfan", sku, ex)
        for p in straine:
            try:
                if os.path.exists(p): muta_fisier_de_sters(iesire, p)
            except Exception as ex: print("Strain", p, ex)
        if refacut:
            with _LOCK:
                idx = citeste_index(iesire)
                for sku, msg in refacut.items():
                    if sku in idx and sku not in grave: idx[sku]["de_refacut"] = msg
                scrie_index(iesire, idx)
    ordine = {"grav": 0, "marunt": 1, "info": 2}
    R.sort(key=lambda x: (ordine[x["nivel"]], x["tip"], cheie_sku(x["sku"]) if x["sku"] else ("",)))
    cu_prob = {x["sku"] for x in R if x["nivel"] in ("grav", "marunt")}
    rez = {"grav": len({x["sku"] for x in R if x["nivel"] == "grav"}), "marunt": len({x["sku"] for x in R if x["nivel"] == "marunt"}),
           "orfani": len(orfani), "straine": len(straine), "produse": len(grupuri),
           "ok": len([s_ for s_ in grupuri if (grupuri[s_]["rel"], s_) in in_site and s_ not in cu_prob])}
    return {"rezumat": rez, "randuri": R, "data": datetime.datetime.now().strftime("%d.%m.%Y %H:%M")}

def scrie_verificare_excel(verif, cale):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Verificare finală"
    ws.append(["Nivel", "Tip", "Cod", "Folder", "Ce am găsit", "Ce s-a făcut"])
    cul = {"grav": "FFCDD2", "marunt": "FFE0B2", "info": "ECEFF1"}
    num = {"grav": "Grav", "marunt": "Mărunt", "info": "Informativ"}
    for c in ws[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1A237E")
    for x in verif["randuri"]:
        ws.append([num[x["nivel"]], x["tip"], x["sku"], x["rel"], x["mesaj"], x["actiune"]])
        for c in ws[ws.max_row]: c.fill = PatternFill("solid", fgColor=cul[x["nivel"]])
    for col, w in zip("ABCDEF", (12, 18, 16, 28, 90, 40)): ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"; os.makedirs(os.path.dirname(cale), exist_ok=True); wb.save(cale)
    return cale

def html_verificare(verif):
    r = verif["rezumat"]
    rows = "".join(f'<tr><td style="color:{ {"grav": "#c62828", "marunt": "#ef6c00", "info": "#607d8b"}[x["nivel"]] };font-weight:bold">'
                   f'{ {"grav": "GRAV", "marunt": "mărunt", "info": "info"}[x["nivel"]] }</td><td>{html.escape(x["tip"])}</td>'
                   f'<td><b>{html.escape(x["sku"])}</b><br><small>{html.escape(x["rel"])}</small></td><td>{html.escape(x["mesaj"])}</td>'
                   f'<td>{html.escape(x["actiune"])}</td></tr>' for x in verif["randuri"][:1500])
    return (f'<h2>Verificarea finală — {verif["data"]}</h2><p>🟢 <b>{r["ok"]}</b> produse în regulă · 🔴 <b>{r["grav"]}</b> cu probleme grave '
            f'(mutate la „De aprobat”) · 🟡 <b>{r["marunt"]}</b> cu probleme mărunte (se refac singure data viitoare) · '
            f'{r["orfani"]} orfani și {r["straine"]} fișiere străine mutate în _DE_STERS.</p>'
            f'<table><tr><th>Nivel</th><th>Tip</th><th>Cod</th><th>Ce am găsit</th><th>Ce s-a făcut</th></tr>{rows}</table>')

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
    return _scrie_xlsx_site(lst, cale)

def _scrie_xlsx_site(lst, cale):
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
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

def scrie_lista_zilei(iesire):
    """PROCESAT/PENTRU_SITE_<azi>.xlsx: produsele aprobate azi (se actualizeaza la fiecare aprobare)."""
    azi = datetime.datetime.now().strftime("%d.%m.%Y")
    idx = citeste_index(iesire)
    lst = sorted([(s, e) for s, e in idx.items() if e.get("sursa") == "colaj" and (e.get("data") or "").startswith(azi)],
                 key=lambda x: cheie_sku(x[0]))
    if not lst: return None
    cale = os.path.join(iesire, FOLDER_PROCESAT, f"PENTRU_SITE_{azi}.xlsx")
    os.makedirs(os.path.dirname(cale), exist_ok=True)
    return _scrie_xlsx_site(lst, cale)

def produse_fara_poze(catalog, grupuri):
    """Produsele din catalog (procesabile, cu stoc) care nu au niciun folder / nicio poza."""
    grupuri = dict(grupuri)
    try:
        for _, idx in scaneaza_surse():                           # pozele din celelalte surse conteaza
            for k in idx: grupuri.setdefault(k, {})
    except Exception as e:
        print("Surse", e)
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
    """Sterge folderele goale. NU atinge folderele .tmp: acolo alt produs tocmai isi scrie pozele
    (procesare in paralel + aprobare automata stergeau subfolderele abia create -> „No such file … .tmp”)."""
    for d, _, _ in sorted(os.walk(baza), key=lambda x: -len(x[0])):
        if any(p.endswith(".tmp") for p in os.path.relpath(d, baza).split(os.sep)): continue
        try:
            if not os.listdir(d): os.rmdir(d)
        except OSError:
            pass

def _are_atentionari(r):
    return any(not str(n).startswith(INFO) for n in (r.get("note") or []))

def _durata(sec):
    sec = int(sec or 0)
    return f"{sec // 3600} h {sec % 3600 // 60:02d} min" if sec >= 3600 else (f"{sec // 60} min {sec % 60:02d} s" if sec >= 60 else f"{sec} s")

def scrie_raport(rezultate, iesire, verif=None, durata=None):
    """Raportul procesarii (HTML). verif: rezultatul verificarii finale (sectiune separata)."""
    acum = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
    p = os.path.join(iesire, f"RAPORT_{acum}.html")
    rows = []
    for r in rezultate:
        stare = "OK" if r["ok"] and not _are_atentionari(r) else ("DE VERIFICAT" if r["ok"] else "EROARE")
        culoare = {"OK": "#2e7d32", "DE VERIFICAT": "#ef6c00", "EROARE": "#c62828"}[stare]
        baza = os.path.relpath(r["folder"], iesire).replace(os.sep, "/") if r.get("folder") and os.path.isdir(r["folder"]) else ""
        thumbs = "".join(f'<img src="{html.escape(baza)}/{html.escape(f)}" loading="lazy">' for f in r["fisiere"])
        note = "<br>".join(f'<span style="color:#78909c">{html.escape(n)}</span>' if str(n).startswith(INFO) else html.escape(n)
                           for n in r["note"])
        if r.get("raport"):
            note += ("<br>" if note else "") + "<br>".join(f'<span style="color:#78909c">ℹ {html.escape(n)}</span>' for n in r["raport"])
        rows.append(f'<tr><td><b>{html.escape(r["sku"])}</b><br>{html.escape(NUME_CATEGORII.get(r["cat"], "-"))}<br><small>{html.escape(r.get("rel") or "")}</small></td>'
                    f'<td style="color:{culoare};font-weight:bold">{stare}<br><small style="color:#607d8b;font-weight:normal">'
                    f'{_durata(r.get("secunde"))}</small></td><td>{note}</td><td class="t">{thumbs}</td></tr>')
    n_ok = sum(1 for r in rezultate if r["ok"] and not _are_atentionari(r))
    n_err = sum(1 for r in rezultate if not r["ok"])
    med = (sum(r.get("secunde") or 0 for r in rezultate) / len(rezultate)) if rezultate else 0
    timp = (f"<p>Durata totală: <b>{_durata(durata)}</b> · în medie <b>{_durata(med)}</b> pe produs.</p>" if durata else "")
    sect = html_verificare(verif) if verif else ""
    doc = f"""<!DOCTYPE html><html lang="ro"><head><meta charset="utf-8"><title>Raport SkiFoto {acum}</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#0D47A1}}h1,h2{{background:linear-gradient(90deg,#1A237E,#1565C0);color:#fff;padding:12px 16px;border-radius:8px}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #BBDEFB;padding:8px;vertical-align:top;text-align:left}}
tr:nth-child(even){{background:#E3F2FD}}.t img{{height:110px;margin:2px;border:1px solid #ccc}}</style></head><body>
<h1>Raport SkiFoto {VERSIUNE} — {acum}</h1><p>{len(rezultate)} produse procesate: <b>{n_ok}</b> OK, <b>{len(rezultate) - n_ok - n_err}</b> de verificat, <b>{n_err}</b> cu erori.</p>{timp}
{sect}
<table><tr><th>SKU</th><th>Stare · timp</th><th>Observații</th><th>Poze generate</th></tr>{''.join(rows)}</table></body></html>"""
    os.makedirs(iesire, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: f.write(doc)
    return p

# ============================================================ TEST COMPLET (GitHub, inainte de fiecare versiune)
def test_complet(baza=None):
    """Proceseaza 4 produse de test (schi, clapari, boots, placa) desenate de program, de la folderul cu poze
    pana la verificarea finala. Daca ceva nu merge, ridica AssertionError: versiunea nu se publica."""
    import tempfile
    baza = baza or tempfile.mkdtemp(prefix="skifoto_test_")
    poze = os.path.join(baza, "POZE"); os.makedirs(poze, exist_ok=True)
    vechi = dict(CFG); linii = []
    try:
        CFG.update(folder_poze=poze, folder_rezultate=baza, surse_poze=[], aprobare="niciuna", folder_catalog="",
                   reia_de_la=0, set_webp=True, set_fara_banda=True, culori_mod="automat")
        def poza(cale, desen, fundal=(244, 244, 242), mar=(1500, 2000)):
            im = Image.new("RGB", mar, fundal); d = ImageDraw.Draw(im); desen(d, *mar); im.save(cale, quality=92)
        def schi(d, W, H):
            for x in (W * .3, W * .55):
                d.rounded_rectangle((x, H * .05, x + W * .14, H * .95), radius=60, fill=(200, 30, 40))
                d.rectangle((x + W * .03, H * .45, x + W * .11, H * .58), fill=(30, 30, 30))
        def clapar(d, W, H, c=(30, 70, 190)):
            d.polygon([(W * .25, H * .15), (W * .6, H * .1), (W * .65, H * .65), (W * .85, H * .78), (W * .85, H * .9),
                       (W * .15, H * .9), (W * .2, H * .6)], fill=c)
            d.rectangle((W * .3, H * .3, W * .55, H * .34), fill=(200, 200, 200))
        def pereche(d, W, H, c=(30, 70, 190)):
            for x in (W * .18, W * .52): d.rounded_rectangle((x, H * .15, x + W * .3, H * .9), radius=50, fill=c)
        def placa(d, W, H):
            d.rounded_rectangle((W * .35, H * .04, W * .65, H * .96), radius=200, fill=(240, 190, 40))
            for y in (H * .3, H * .62): d.rectangle((W * .38, y, W * .62, y + H * .08), fill=(25, 25, 25))
        prod = {"26SA1-160": [schi, schi], "26CA1-27": [clapar, pereche, pereche],
                "26BA1-27": [lambda d, W, H: clapar(d, W, H, (150, 40, 40)), lambda d, W, H: pereche(d, W, H, (150, 40, 40)),
                             lambda d, W, H: pereche(d, W, H, (150, 40, 40))],
                "26WA1-150": [placa, placa, placa, placa]}
        for sku, desene in prod.items():
            os.makedirs(os.path.join(poze, sku), exist_ok=True)
            for i, f in enumerate(desene, 1): poza(os.path.join(poze, sku, f"{sku}-{i}.jpg"), f)
        grupuri, _ = gaseste_poze(poze, baza)
        assert sorted(grupuri) == sorted(prod), f"scanarea a gasit {sorted(grupuri)}"
        for sku in sorted(grupuri):
            g = grupuri[sku]
            assert motiv_produs(baza, g["rel"], sku, g["poze"])[0] == "nou", f"{sku}: ar trebui sa fie nou"
            r = proceseaza_produs(sku, g, {}, None)
            assert r["ok"], f"{sku}: procesarea a esuat: {r['note']}"
            fis = salveaza_produs(r, dest_verificare(baza, g["rel"], sku), sku, [g["poze"][k] for k in sorted(g["poze"])],
                                  semnatura(g["poze"]))
            aproba(baza, g["rel"], sku)
            assert fis == [nume_poza(sku, i) for i in range(len(fis))], f"{sku}: nume gresite {fis}"
            assert motiv_produs(baza, g["rel"], sku, g["poze"])[0] == "procesat", f"{sku}: nu apare ca procesat"
            for sub in (FOLDER_SITE, FOLDER_SITE_FT, FOLDER_WEBP):
                n = len(os.listdir(os.path.join(baza, sub, g["rel"], sku)))
                assert n == len(fis), f"{sku}: {sub} are {n} poze, trebuiau {len(fis)}"
            linii.append(f"{sku}: {len(fis)} poze, {categorie(sku)}")
        v = verificare_finala(baza, grupuri, {}, aplica=True)
        assert v["rezumat"]["grav"] == 0 and v["rezumat"]["marunt"] == 0, f"verificarea finala: {v['randuri']}"
        linii.append(f"verificare finala: {v['rezumat']}")
        return linii
    finally:
        CFG.clear(); CFG.update(vechi)
        if baza and "skifoto_test_" in baza: shutil.rmtree(baza, ignore_errors=True)

# ============================================================ LINIA DE COMANDA (teste)
def main():
    cfg = incarca_setari(); configureaza(cfg)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for a in sys.argv[1:]:
        if a.startswith("--poze="): cfg["folder_poze"] = a.split("=", 1)[1]
        if a.startswith("--rezultate="): cfg["folder_rezultate"] = a.split("=", 1)[1]
        if a.startswith("--catalog="): print("Catalog importat:", importa_catalog(a.split("=", 1)[1])[0], "produse")
    configureaza(cfg)
    poze_dir, iesire = cfg["folder_poze"], folder_rezultate(cfg)
    if not os.path.isdir(poze_dir):
        print("Folderul cu poze nu există:", poze_dir); return 1
    catalog = incarca_catalog(); migreaza_structura(iesire); curata_neterminate(iesire); grupuri, gresite = gaseste_poze(poze_dir, iesire)
    restaureaza_gata(poze_dir)
    grupuri, gresite = gaseste_poze(poze_dir, iesire)
    plan = plan_surse(grupuri, scaneaza_surse())
    if plan:
        print("Poze din alte surse:", ", ".join(f"{k} ({os.path.basename(v[0])})" for k, v in plan.items()))
        aplica_plan(plan, grupuri)
    doar = [a.upper() for a in args]
    if doar: grupuri = {k: v for k, v in grupuri.items() if k in doar}
    rezultate = []
    for i, sku in enumerate(sorted(grupuri, key=cheie_sku), 1):
        g = grupuri[sku]
        if not doar and stare_produs(iesire, g["rel"], sku, g["poze"]) != "nou": continue
        mt = motiv_sarit(sku, din_catalog(catalog, sku))
        if mt:
            print(f"[{i}] {sku:<10} SĂRIT: {mt}"); continue
        t = time.time()
        try:
            r = proceseaza_produs(sku, g, catalog)
            folder = dest_verificare(iesire, g["rel"], sku)
            fis = salveaza_produs(r, folder, sku, [g["poze"][k] for k in sorted(g["poze"])]) if r["ok"] else []
            if r["ok"] and not trebuie_aprobat(r): folder = aproba(iesire, g["rel"], sku)
            pass                                    # erori: pozele raman in folderul de lucru
            rezultate.append(dict(sku=sku, cat=r["cat"], rel=g["rel"], ok=r["ok"], note=r["note"], fisiere=fis, folder=folder,
                                  raport=r.get("raport") or []))
            print(flush=True); print(f"[{i}] {sku:<10} {'OK' if r['ok'] else 'LIPSA'} {time.time()-t:.0f}s {'; '.join(r['note'])}")
        except Exception as e:
            traceback.print_exc(); rezultate.append(dict(sku=sku, cat=categorie(sku), rel=g["rel"], ok=False, note=[f"Eroare: {e}"], fisiere=[]))
    n = sincronizeaza_copii(iesire, grupuri if not doar else {}, [] if doar else gresite, poze_dir)
    if n: print(f"Copiate neschimbat în {FOLDER_SITE}: {n}")
    if rezultate: print("Raport:", scrie_raport(rezultate, iesire))
    return 0

if __name__ == "__main__":
    sys.exit(main())
