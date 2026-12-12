# -*- coding: utf-8 -*-
"""
SkiFoto 2.2 - fereastra programului (Windows si macOS)
Porneste cu dublu-click pe SkiFoto.exe / SkiFoto.app (sau: python skifoto_app.py)
"""
import os, sys, re, json, time, queue, threading, tempfile, subprocess, traceback, logging, urllib.request, datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser
from PIL import Image, ImageTk

import numpy as np
import skifoto_motor as M

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    DND = True
except Exception:
    DND = False
try:
    import build_info                      # scris automat la construirea .exe (repo GitHub + versiune)
except Exception:
    build_info = None

VERSIUNE = getattr(build_info, "VERSIUNE", None) or M.VERSIUNE
REPO = getattr(build_info, "REPO", None) or ""

# ------------------------------------------------------------ culori SkiDiscounts
BLEU_INCHIS = "#1A237E"; BLEU = "#1565C0"; TEXT = "#0D47A1"
RAND1 = "#E3F2FD"; RAND2 = "#BBDEFB"; FUNDAL = "#F5F8FC"
VERDE = "#2E7D32"; PORTOCALIU = "#EF6C00"; ROSU = "#C62828"; GRI = "#607D8B"
MAC = sys.platform == "darwin"
FONT = "Segoe UI" if os.name == "nt" else ("Helvetica Neue" if MAC else "DejaVu Sans")

logging.basicConfig(filename=os.path.join(M.folder_date(), "skifoto.log"), level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
log = logging.getLogger("skifoto")

def deschide(cale):
    """Deschide un fisier sau folder cu programul implicit din Windows."""
    try:
        if os.name == "nt": os.startfile(cale)
        elif sys.platform == "darwin": subprocess.Popen(["open", cale])
        else: subprocess.Popen(["xdg-open", cale], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        messagebox.showerror("SkiFoto", f"Nu pot deschide:\n{cale}\n\n{e}")

def atn(note):
    """Doar atentionarile adevarate (cele cu „ℹ” sunt doar pentru raport)."""
    return [n for n in (note or []) if not str(n).startswith(M.INFO)]

def versiune_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")[:3]) or (0,)

def miniatura(cale, lat):
    im = Image.open(cale); im.draft("RGB", (lat * 2, lat * 2)); im = im.convert("RGB")
    im.thumbnail((lat, lat), Image.LANCZOS); return im

# ============================================================ PROCESARE IN FUNDAL
class Procesare(threading.Thread):
    """Lucreaza in fundal ca fereastra sa nu se blocheze. Trimite mesaje prin coada."""
    def __init__(self, lucrari, catalog, iesire, coada, sinc=None):
        super().__init__(daemon=True)
        self.lucrari = lucrari; self.catalog = catalog; self.iesire = iesire; self.q = coada
        self.sinc = sinc            # (grupuri, gresite, folder_poze) pentru copia completa in PROCESAT
        self.pauza = threading.Event(); self.pauza.set(); self.oprit = False

    def run(self):
        rezultate = []; t0 = time.time()
        try:
            if M.cale_model() is None:
                self.q.put(("info", "Descarc modelul AI (180 MB, doar o dată)…"))
                M.descarca_model(lambda f: self.q.put(("info", f"Descarc modelul AI… {f*100:.0f}%")))
            self.q.put(("info", "Pornesc modelul AI…")); M.sesiune_ai()
        except Exception as e:
            self.q.put(("fatal", f"Modelul AI nu a putut fi pornit:\n{e}")); return
        n = len(self.lucrari)
        try: M.curata_neterminate(self.iesire)
        except Exception: pass
        stare = {"facute": 0}; blocaj = threading.Lock()
        treaz = None
        if MAC:                       # Mac-ul nu adoarme si nu franeaza programul cat timp proceseaza
            try: treaz = subprocess.Popen(["caffeinate", "-i", "-m", "-w", str(os.getpid())])
            except Exception as e: log.info("caffeinate: %s", e)

        def unul(i, sku, grup, optiuni):
            self.pauza.wait()
            if self.oprit: return None
            self.q.put(("start", sku, i, n))
            t = time.time()
            folder = M.dest_verificare(self.iesire, grup["rel"], sku); aprobat = False
            try:
                M.improspateaza_blocare(self.iesire)
                r = M.proceseaza_produs(sku, grup, self.catalog, optiuni)
                fis = M.salveaza_produs(r, folder, sku, [grup["poze"][k] for k in sorted(grup["poze"])],
                                        M.semnatura(grup.get("poze_crm", grup["poze"]))) if r["ok"] else []
                if not r["ok"]: M.inregistreaza_eroare(self.iesire, sku, grup["rel"], "; ".join(r["note"])[:300])
                else: M.sterge_eroare(self.iesire, sku)
                if optiuni and r["ok"]:
                    with open(os.path.join(folder, "_info.json"), encoding="utf-8") as f: inf = json.load(f)
                    inf["optiuni"] = optiuni
                    with open(os.path.join(folder, "_info.json"), "w", encoding="utf-8") as f: json.dump(inf, f, ensure_ascii=False)
                thumbs = [os.path.join(folder, x) for x in fis[:4]]
                if r["ok"] and not optiuni and not M.trebuie_aprobat(r):
                    folder = M.aproba(self.iesire, grup["rel"], sku); aprobat = True
                    thumbs = [os.path.join(folder, x) for x in fis[:4]]
                rez = dict(sku=sku, cat=r["cat"], rel=grup["rel"], ok=r["ok"], note=r["note"], fisiere=fis,
                           folder=folder, secunde=time.time() - t, aprobat=aprobat, raport=r.get("raport") or [])
            except Exception as e:
                log.error("Eroare la %s:\n%s", sku, traceback.format_exc())
                try: M.inregistreaza_eroare(self.iesire, sku, grup["rel"], e)
                except Exception: pass
                thumbs = []
                rez = dict(sku=sku, cat=M.categorie(sku), rel=grup["rel"], ok=False, note=[f"Eroare: {e}"],
                           fisiere=[], folder=None, secunde=time.time() - t, aprobat=False)
            try: mici = [miniatura(p, 150) for p in thumbs]
            except Exception: mici = []
            with blocaj:
                rezultate.append(rez); stare["facute"] += 1; k = stare["facute"]
            self.q.put(("gata", rez, mici, k, n))
            return rez

        par = M.paralele()
        if par == 1 or n == 1:
            for i, (sku, grup, optiuni) in enumerate(self.lucrari, 1):
                if self.oprit: break
                unul(i, sku, grup, optiuni)
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=par) as ex:
                for i, (sku, grup, optiuni) in enumerate(self.lucrari, 1):
                    ex.submit(unul, i, sku, grup, optiuni)
        try:
            if self.sinc and not self.oprit:
                self.q.put(("info", "Copiez în PROCESAT produsele fără colaj (bețe, căști…)…"))
                M.sincronizeaza_copii(self.iesire, *self.sinc)
            M.scrie_lista_zilei(self.iesire)
        except Exception:
            log.error(traceback.format_exc())
        verif = None
        if not self.oprit and rezultate:
            try:
                self.q.put(("info", "Verificarea finală: compar folderul cu poze cu PROCESAT…"))
                grupuri, _ = M.gaseste_poze(M.CFG["folder_poze"], self.iesire)
                verif = M.verificare_finala(self.iesire, grupuri, self.catalog, aplica=True,
                                            progres=lambda i, k, s_: self.q.put(("info", f"Verificarea finală… {i}/{k}")) if i % 100 == 0 else None)
                verif["excel"] = M.scrie_verificare_excel(verif, os.path.join(self.iesire, f"VERIFICARE_{datetime.datetime.now():%Y-%m-%d_%H-%M}.xlsx"))
            except Exception:
                log.error(traceback.format_exc())
        raport = M.scrie_raport(rezultate, self.iesire, verif, time.time() - t0) if rezultate else None
        M.elibereaza(self.iesire)
        if treaz:
            try: treaz.terminate()
            except Exception: pass
        self.q.put(("final", rezultate, raport, time.time() - t0, self.oprit, verif))

# ============================================================ COMPONENTE
class Derulant(tk.Frame):
    """Cadru cu bara de derulare (pentru liste de miniaturi si formulare)."""
    def __init__(self, parinte, bg="white", **kw):
        super().__init__(parinte, bg=bg, **kw)
        self.cv = tk.Canvas(self, bg=bg, highlightthickness=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.interior = tk.Frame(self.cv, bg=bg)
        self.interior.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self._id_fer = self.cv.create_window((0, 0), window=self.interior, anchor="nw")
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self._id_fer, width=e.width))
        self.cv.configure(yscrollcommand=sb.set)
        self.cv.pack(side="left", fill="both", expand=True); sb.pack(side="right", fill="y")
        for w in (self.cv, self.interior):
            w.bind("<Enter>", lambda e: self.cv.bind_all("<MouseWheel>", self._roata))
            w.bind("<Leave>", lambda e: self.cv.unbind_all("<MouseWheel>"))
    def _roata(self, e):
        self.cv.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")
    def sus(self): self.cv.yview_moveto(0)

class ButonMac(tk.Label):
    """Pe macOS tk.Button ignora culoarea de fundal; butonul colorat e facut dintr-o eticheta."""
    def __init__(self, parinte, text, cmd, bg, fg, mare, **kw):
        kw.pop("activebackground", None); kw.pop("activeforeground", None)
        super().__init__(parinte, text=text, bg=bg, fg=fg, cursor="hand2", font=(FONT, 12 if mare else 11, "bold"),
                         padx=14, pady=9 if mare else 6, anchor="w" if mare else "center", **kw)
        self._cmd = cmd; self._bg = bg; self._fg = fg; self._stare = "normal"
        self.bind("<Button-1>", self._apasat)
        self.bind("<Enter>", lambda e: self._stare == "normal" and super(ButonMac, self).configure(bg=BLEU_INCHIS))
        self.bind("<Leave>", lambda e: super(ButonMac, self).configure(bg=self._bg if self._stare == "normal" else "#B0BEC5"))
    def _apasat(self, e):
        if self._stare == "normal" and self._cmd: self.after(1, self._cmd)
    def configure(self, cnf=None, **kw):
        if "command" in kw: self._cmd = kw.pop("command")
        if "bg" in kw: self._bg = kw["bg"]
        if "state" in kw:
            self._stare = kw.pop("state")
            kw["bg"] = self._bg if self._stare == "normal" else "#B0BEC5"
            kw["fg"] = self._fg if self._stare == "normal" else "#ECEFF1"
        return super().configure(cnf, **kw)
    config = configure
    def invoke(self):
        if self._stare == "normal" and self._cmd: self._cmd()

def buton(parinte, text, cmd, bg=BLEU, fg="white", mare=False, **kw):
    if MAC: return ButonMac(parinte, text, cmd, bg, fg, mare, **kw)
    b = tk.Button(parinte, text=text, command=cmd, bg=bg, fg=fg, activebackground=BLEU_INCHIS, activeforeground="white",
                  relief="flat", bd=0, cursor="hand2", font=(FONT, 11 if mare else 10, "bold"),
                  padx=14, pady=9 if mare else 6, anchor="w" if mare else "center", **kw)
    return b

def titlu(parinte, text, sub=None):
    f = tk.Frame(parinte, bg=FUNDAL)
    tk.Label(f, text=text, font=(FONT, 17, "bold"), fg=BLEU_INCHIS, bg=FUNDAL).pack(anchor="w")
    if sub: tk.Label(f, text=sub, font=(FONT, 10), fg=GRI, bg=FUNDAL, justify="left", wraplength=820).pack(anchor="w", pady=(2, 0))
    return f

def arbore(parinte, coloane, latimi, inaltime=12):
    """Tabel cu randuri alternante #E3F2FD / #BBDEFB."""
    fr = tk.Frame(parinte, bg=FUNDAL)
    t = ttk.Treeview(fr, columns=coloane, show="headings", height=inaltime, selectmode="browse")
    for c, w in zip(coloane, latimi):
        t.heading(c, text=c); t.column(c, width=w, anchor="w", stretch=(w > 200))
    t.tag_configure("r1", background=RAND1); t.tag_configure("r2", background=RAND2)
    t.tag_configure("atentie", foreground=PORTOCALIU); t.tag_configure("eroare", foreground=ROSU)
    sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview); t.configure(yscrollcommand=sb.set)
    t.pack(side="left", fill="both", expand=True); sb.pack(side="right", fill="y")
    return fr, t

# ============================================================ FEREASTRA PRINCIPALA
class App:
    def __init__(self, root):
        self.root = root
        self.cfg = M.incarca_setari(); M.configureaza(self.cfg)
        self.q = queue.Queue(); self.lucru = None; self.pagina = None
        self.ultimul_raport = self.cfg.get("ultim_raport")
        root.title(f"SkiFoto {VERSIUNE}")
        root.geometry("1240x800"); root.minsize(1040, 680); root.configure(bg=FUNDAL)
        try:
            ico = os.path.join(M.folder_program(), "skifoto.ico")
            if os.path.exists(ico): root.iconbitmap(ico)
        except Exception:
            pass
        self._stil()
        self._construieste()
        root.protocol("WM_DELETE_WINDOW", self.inchide)
        root.report_callback_exception = self._eroare_tk
        if DND:
            root.drop_target_register(DND_FILES); root.dnd_bind("<<Drop>>", self.la_drop)
        self.root.after(150, self._citeste_coada)
        self.arata("start")
        threading.Thread(target=self._verifica_actualizare, daemon=True).start()
        self.root.after(600, self._verifica_rezultate)
        if not self.cfg.get("folder_poze"):
            self.root.after(400, lambda: self.setari(prima_data=True))

    def _verifica_rezultate(self):
        """Daca la „Rezultate” era ales chiar folderul PROCESAT, setarea a fost corectata: o salvez si anunt o data."""
        try:
            with open(M.cale_setari(), encoding="utf-8") as f: brut = json.load(f).get("folder_rezultate") or ""
        except Exception:
            return
        if brut and os.path.normpath(brut) != os.path.normpath(self.cfg.get("folder_rezultate") or brut):
            M.salveaza_setari(self.cfg)
            messagebox.showinfo("SkiFoto", f"La „Rezultate” era ales chiar folderul PROCESAT:\n{brut}\n\n"
                                f"Am corectat în:\n{self.cfg['folder_rezultate']}\n\n(PROCESAT se face în interiorul lui.)")

    # ---------------------------------------------------------------- stil si schelet
    def _stil(self):
        st = ttk.Style()
        try: st.theme_use("clam")
        except Exception: pass
        st.configure("Treeview", font=(FONT, 10), rowheight=28, foreground=TEXT, fieldbackground="white", background="white")
        st.configure("Treeview.Heading", font=(FONT, 10, "bold"), background=BLEU, foreground="white", relief="flat")
        st.map("Treeview.Heading", background=[("active", BLEU_INCHIS)])
        st.map("Treeview", background=[("selected", BLEU)], foreground=[("selected", "white")])
        st.configure("Horizontal.TProgressbar", troughcolor=RAND1, background=BLEU, thickness=22)
        st.configure("TCombobox", padding=4); st.configure("TCheckbutton", background="white", foreground=TEXT, font=(FONT, 10))

    def _construieste(self):
        # antet cu degrade #1A237E -> #1565C0
        self.antet = tk.Canvas(self.root, height=64, highlightthickness=0, bg=BLEU_INCHIS)
        self.antet.pack(fill="x"); self.antet.bind("<Configure>", self._deseneaza_antet)
        self.btn_update = buton(self.antet, "", self.actualizeaza, bg="#FFB300", fg="#1A237E")
        corp = tk.Frame(self.root, bg=FUNDAL); corp.pack(fill="both", expand=True)
        meniu = tk.Frame(corp, bg="white", width=300); meniu.pack(side="left", fill="y"); meniu.pack_propagate(False)
        tk.Frame(corp, bg=RAND2, width=1).pack(side="left", fill="y")
        self.continut = tk.Frame(corp, bg=FUNDAL); self.continut.pack(side="left", fill="both", expand=True, padx=24, pady=18)
        self.butoane = {}
        def b(cheie, text, cmd, bg=BLEU):
            x = buton(meniu, text, cmd, bg=bg, mare=True); x.pack(fill="x", padx=12, pady=4); self.butoane[cheie] = x
        tk.Label(meniu, text="PROCESARE", font=(FONT, 9, "bold"), fg=GRI, bg="white").pack(anchor="w", padx=16, pady=(16, 2))
        b("tot", "▶   Procesează", self.proceseaza_tot, bg=VERDE)
        b("aproba", "🖼   De aprobat", lambda: self.arata("aproba"))
        b("rezultate", "📁   Rezultate", self.deschide_rezultate)
        b("setari", "⚙   Setări", self.setari)
        ajutor = tk.Label(meniu, text="🆘  Raportează o problemă", font=(FONT, 10, "underline"), fg=ROSU, bg="white", cursor="hand2")
        ajutor.pack(side="bottom", anchor="w", padx=16, pady=(0, 14)); ajutor.bind("<Button-1>", lambda e: self.raporteaza_problema())
        self.lbl_catalog = tk.Label(meniu, text="", font=(FONT, 9), fg=GRI, bg="white", justify="left", wraplength=240)
        self.lbl_catalog.pack(side="bottom", anchor="w", padx=16, pady=(14, 6))
        # bara de jos
        self.bara = tk.Label(self.root, text="", anchor="w", bg=RAND1, fg=TEXT, font=(FONT, 9), padx=12, pady=4)
        self.bara.pack(fill="x", side="bottom")
        self.pagini = {}
        self.actualizeaza_catalog_info()

    def _deseneaza_antet(self, e=None):
        c = self.antet; c.delete("all"); w = c.winfo_width(); h = 64
        a = (0x1A, 0x23, 0x7E); b = (0x15, 0x65, 0xC0)
        for i in range(0, w, 4):
            f = i / max(w, 1); col = "#%02x%02x%02x" % tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3))
            c.create_rectangle(i, 0, i + 4, h, fill=col, outline=col)
        c.create_text(24, 32, text="⛷  SkiFoto", anchor="w", fill="white", font=(FONT, 20, "bold"))
        c.create_text(210, 36, text=f"versiunea {VERSIUNE}  ·  poze automate SkiDiscounts", anchor="w", fill="#BBDEFB", font=(FONT, 10))
        if self.btn_update.cget("text"):
            c.create_window(w - 20, 32, window=self.btn_update, anchor="e")

    def stare(self, text): self.bara.configure(text=text)

    def actualizeaza_catalog_info(self):
        inf = M.info_catalog()
        if inf:
            self.lbl_catalog.configure(text=f"Catalog: {inf['produse']} produse\nîncărcat {inf['importat']}\n({inf['fisier']})", fg=GRI)
        else:
            self.lbl_catalog.configure(text="Catalog neîncărcat!\nApasă „Încarcă catalog”.", fg=ROSU)
        try:
            n = len(M.produse_de_aprobat(self.iesire)) if self.iesire else 0
        except Exception:
            n = 0
        self.butoane["aproba"].configure(text=f"🖼   De aprobat ({n})" if n else "🖼   De aprobat")

    @property
    def iesire(self): return M.folder_rezultate(self.cfg)

    def _eroare_tk(self, exc, val, tb):
        log.error("Eroare fereastra:\n%s", "".join(traceback.format_exception(exc, val, tb)))
        self.eroare(f"A apărut o eroare în program:\n{val}")

    def eroare(self, text):
        """Mesaj de eroare pe înțeles + butonul care trimite detaliile."""
        d = DialogIntrebare(self.root, "Ceva nu a mers", text + "\n\nApasă „Raportează problema” și trimite detaliile pe WhatsApp sau e-mail.",
                            [("🆘  Raportează problema", "raport"), ("Închide", None)])
        if d.raspuns == "raport": self.raporteaza_problema()

    def raporteaza_problema(self):
        """Adună detaliile (versiune, sistem, setări, ultimele rânduri din jurnal), le copiază și le salvează într-un fișier."""
        import platform
        cale_log = os.path.join(M.folder_date(), "skifoto.log")
        try:
            with open(cale_log, encoding="utf-8", errors="replace") as f: jurnal = f.readlines()[-250:]
        except Exception:
            jurnal = ["(jurnal gol)\n"]
        cfg = {k: v for k, v in self.cfg.items() if k != "prefixe"}
        text = (f"RAPORT PROBLEMĂ SkiFoto {VERSIUNE}\n{time.strftime('%d.%m.%Y %H:%M')}\n"
                f"Sistem: {platform.platform()} · Python {platform.python_version()} · HEIC: {'da' if M.HEIC else 'nu'}\n"
                f"Catalog: {M.info_catalog()}\nSetări: {json.dumps(cfg, ensure_ascii=False)}\n\n--- jurnal ---\n" + "".join(jurnal))
        cale = os.path.join(M.folder_date(), f"SkiFoto_problema_{time.strftime('%Y-%m-%d_%H-%M')}.txt")
        try:
            with open(cale, "w", encoding="utf-8") as f: f.write(text)
        except Exception:
            cale = None
        try:
            self.root.clipboard_clear(); self.root.clipboard_append(text); self.root.update()
        except Exception:
            pass
        tasta = "Cmd+V" if MAC else "Ctrl+V"
        d = DialogIntrebare(self.root, "Detaliile sunt copiate",
                            f"Am copiat detaliile problemei. Deschide WhatsApp sau e-mailul și apasă {tasta} ca să le lipești.\n\n"
                            f"Le-am salvat și în fișierul:\n{cale or '(nu am putut salva fișierul)'}",
                            [("📁  Arată fișierul", "f"), ("Gata", None)])
        if d.raspuns == "f" and cale: deschide(os.path.dirname(cale))

    # ---------------------------------------------------------------- pagini
    def arata(self, nume, **kw):
        if self.lucru and self.lucru.is_alive() and nume != "progres":
            if nume not in ("aproba",):
                messagebox.showinfo("SkiFoto", "Procesarea rulează. Așteaptă să termine sau apasă Stop."); return
        for w in self.continut.winfo_children(): w.destroy()
        self.pagina = nume
        getattr(self, "pagina_" + nume)(**kw)
        self.actualizeaza_catalog_info()

    def _scaneaza(self):
        if not self.cfg.get("folder_poze") or not os.path.isdir(self.cfg["folder_poze"]):
            return None, []
        return M.gaseste_poze(self.cfg["folder_poze"], self.iesire)

    # ---- START
    def pagina_start(self):
        p = self.continut
        titlu(p, "Bun venit!", "1. Pune folderele cu pozele produselor în folderul cu poze.   2. Apasă „Procesează”.   "
              "3. Uită-te doar la ce e în „De aprobat”. Pozele tale originale nu sunt niciodată mutate sau modificate.").pack(anchor="w", fill="x")
        cifre = tk.Frame(p, bg=FUNDAL); cifre.pack(fill="x", pady=(18, 8))
        self.cutii = {}
        for i, (k, t, col) in enumerate([("nou", "De procesat", VERDE), ("de aprobat", "De aprobat", PORTOCALIU)]):
            c = tk.Frame(cifre, bg="white", highlightbackground=RAND2, highlightthickness=1)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 12, 0)); cifre.columnconfigure(i, weight=1)
            v = tk.Label(c, text="…", font=(FONT, 30, "bold"), fg=col, bg="white"); v.pack(anchor="w", padx=18, pady=(12, 0))
            tk.Label(c, text=t, font=(FONT, 11), fg=TEXT, bg="white").pack(anchor="w", padx=18, pady=(0, 14))
            self.cutii[k] = v
        self.lbl_foto = tk.Label(p, text="📷  Ce trebuie fotografiat…", font=(FONT, 11, "underline"), fg=BLEU, bg=FUNDAL, cursor="hand2")
        self.lbl_foto.pack(anchor="w", pady=(0, 6)); self.lbl_foto.bind("<Button-1>", lambda e: self.arata("fara"))
        ba = tk.Frame(p, bg=FUNDAL); ba.pack(anchor="w", pady=(0, 8))
        self.btn_erori = buton(ba, "🔁  Reia doar erorile", self.reia_erori, bg=PORTOCALIU); self.btn_erori.pack(side="left")
        buton(ba, "🔍  Verifică tot", self.verifica_tot, bg=BLEU).pack(side="left", padx=8)
        zona = tk.Frame(p, bg=RAND1, highlightbackground=BLEU, highlightthickness=2)
        zona.pack(fill="both", expand=True, pady=(6, 0))
        tk.Label(zona, text="⬇", font=(FONT, 40), fg=BLEU, bg=RAND1).pack(pady=(40, 4))
        tk.Label(zona, text="Trage aici foldere cu poze sau catalogul (.xlsx / .csv)" if DND else
                 "Folosește butoanele din stânga", font=(FONT, 14, "bold"), fg=TEXT, bg=RAND1).pack()
        fp = self.cfg.get('folder_poze') or ''
        tk.Label(zona, text="Folderele trase aici se procesează imediat.\n"
                 f"Folder cu poze (doar citit): {fp or '(nesetat)'}\n"
                 f"Rezultate: {os.path.join(self.iesire, M.FOLDER_PROCESAT) if self.iesire else '(nesetat)'}  "
                 "(SITE · FARA_TEXT · WEBP)",
                 font=(FONT, 10), fg=GRI, bg=RAND1, justify="center").pack(pady=(8, 30))
        threading.Thread(target=self._numara, daemon=True).start()

    def _numara(self):
        try:
            ocupat = bool(self.lucru and self.lucru.is_alive())
            if not ocupat and not getattr(self, "_curatat", False):
                # doar o data, la pornire, si niciodata in timpul procesarii (altfel sterge pozele care tocmai se scriu)
                try:
                    if M.migreaza_structura(self.iesire): log.info("Rezultatele vechi au fost mutate in PROCESAT/…")
                    nr = M.restaureaza_gata(self.cfg.get("folder_poze"))
                    if nr: log.info("Am pus inapoi din _GATA %s fisiere", nr)
                    M.curata_neterminate(self.iesire); self._curatat = True
                    if M.retrage_seturi_vechi(self.iesire): log.info("GOOGLE/INSTAGRAM/TIKTOK vechi mutate in _DE_STERS")
                    noi = M.catalog_automat()
                    if noi: self.q.put(("catalog_auto", noi))
                except Exception:
                    log.error(traceback.format_exc())
            grupuri, gresite = self._scaneaza()
            if grupuri is None:
                self.q.put(("cifre", {"nou": "–", "de aprobat": "–"})); return
            n = {"nou": 0, "de aprobat": 0, "procesat": 0}
            for sku, g in grupuri.items():
                n[M.stare_produs(self.iesire, g["rel"], sku, g["poze"])] += 1
            self.q.put(("cifre", n))
            try:
                ne = len([s_ for s_ in M.citeste_erori(self.iesire) if s_ in grupuri])
                self.q.put(("cifre", {"_erori": ne}))
            except Exception:
                log.error(traceback.format_exc())
            try:
                nf = len(M.produse_fara_poze(M.incarca_catalog(), grupuri))
                self.q.put(("cifre", {"_foto": nf}))
            except Exception:
                log.error(traceback.format_exc())
        except Exception:
            log.error(traceback.format_exc())

    # ---- PROGRES
    def pagina_progres(self, n=0):
        p = self.continut
        titlu(p, "Procesez pozele…", "Poți lucra în altă parte; primești o notificare la final.").pack(anchor="w")
        self.lbl_curent = tk.Label(p, text="Pregătesc…", font=(FONT, 13, "bold"), fg=TEXT, bg=FUNDAL)
        self.lbl_curent.pack(anchor="w", pady=(14, 4))
        self.pb = ttk.Progressbar(p, maximum=max(n, 1), style="Horizontal.TProgressbar"); self.pb.pack(fill="x")
        self.lbl_timp = tk.Label(p, text="", font=(FONT, 10), fg=GRI, bg=FUNDAL); self.lbl_timp.pack(anchor="w", pady=(4, 8))
        bt = tk.Frame(p, bg=FUNDAL); bt.pack(anchor="w", pady=(0, 10))
        self.btn_pauza = buton(bt, "⏸  Pauză", self.pauza, bg=PORTOCALIU); self.btn_pauza.pack(side="left")
        buton(bt, "⏹  Stop", self.stop, bg=ROSU).pack(side="left", padx=8)
        self.cadru_thumbs = tk.Frame(p, bg=FUNDAL, height=160); self.cadru_thumbs.pack(fill="x", pady=(0, 10))
        fr, self.t_log = arbore(p, ("SKU", "Rezultat", "Timp", "Observații"), (110, 110, 70, 600), 10)
        fr.pack(fill="both", expand=True)
        self._thumb_refs = []

    # ---- ALEGE PRODUSE
    def pagina_alege(self):
        p = self.continut
        titlu(p, "Alege produsele de procesat", "Bifează produsele (click pe rând). Cele bifate se procesează din nou, "
              "chiar dacă au fost deja procesate.").pack(anchor="w", fill="x")
        filtre = tk.Frame(p, bg=FUNDAL); filtre.pack(fill="x", pady=10)
        tk.Label(filtre, text="Caută:", bg=FUNDAL, fg=TEXT, font=(FONT, 10)).pack(side="left")
        self.f_text = tk.StringVar(); e = ttk.Entry(filtre, textvariable=self.f_text, width=18); e.pack(side="left", padx=(4, 14))
        tk.Label(filtre, text="Categorie:", bg=FUNDAL, fg=TEXT, font=(FONT, 10)).pack(side="left")
        self.f_cat = ttk.Combobox(filtre, state="readonly", width=16, values=["Toate"] + list(M.NUME_CATEGORII.values()))
        self.f_cat.current(0); self.f_cat.pack(side="left", padx=(4, 14))
        tk.Label(filtre, text="Stare:", bg=FUNDAL, fg=TEXT, font=(FONT, 10)).pack(side="left")
        self.f_stare = ttk.Combobox(filtre, state="readonly", width=12, values=["Toate", "nou", "de aprobat", "procesat"])
        self.f_stare.current(0); self.f_stare.pack(side="left", padx=4)
        fr, self.t_alege = arbore(p, ("✓", "SKU", "Categorie", "Folder", "Poze", "Stare", "Catalog"),
                                  (40, 100, 130, 260, 60, 100, 330), 16)
        self.t_alege.column("✓", anchor="center")
        fr.pack(fill="both", expand=True)
        jos = tk.Frame(p, bg=FUNDAL); jos.pack(fill="x", pady=(10, 0))
        buton(jos, "Bifează tot ce se vede", lambda: self._bifeaza(True), bg=GRI).pack(side="left")
        buton(jos, "Debifează tot", lambda: self._bifeaza(False), bg=GRI).pack(side="left", padx=8)
        self.btn_proc_sel = buton(jos, "▶  Procesează selectate (0)", self.proceseaza_selectate, bg=VERDE)
        self.btn_proc_sel.pack(side="right")
        self.bifate = set(); self.grupuri_alege = {}
        self.t_alege.bind("<Button-1>", self._click_alege)
        for v in (self.f_text,): v.trace_add("write", lambda *a: self._umple_alege())
        self.f_cat.bind("<<ComboboxSelected>>", lambda e: self._umple_alege())
        self.f_stare.bind("<<ComboboxSelected>>", lambda e: self._umple_alege())
        self.stare("Caut pozele…")
        def scan():
            g, _ = self._scaneaza(); self.q.put(("alege", g or {}))
        threading.Thread(target=scan, daemon=True).start()

    def _umple_alege(self):
        t = self.t_alege; t.delete(*t.get_children()); cat = M.incarca_catalog() if not hasattr(self, "_cat_cache") else self._cat_cache
        txt = self.f_text.get().strip().upper(); fc = self.f_cat.get(); fs = self.f_stare.get()
        for i, sku in enumerate(sorted(self.grupuri_alege, key=M.cheie_sku)):
            g = self.grupuri_alege[sku]; c = M.categorie(sku)
            if c is None or not M.procesabil(sku): continue
            st = g["_stare"]
            if txt and txt not in sku and txt not in g["rel"].upper(): continue
            if fc != "Toate" and M.NUME_CATEGORII[c] != fc: continue
            if fs != "Toate" and st != fs: continue
            r = cat.get(sku); txtcat = (r.get("marca", "") + " " + r.get("model", "") + " · " + r.get("dimensiune", "")) if r else "LIPSĂ"
            t.insert("", "end", iid=sku, values=("☑" if sku in self.bifate else "☐", sku, M.NUME_CATEGORII[c], g["rel"] or "—",
                                                  len(g["poze"]), st, txtcat), tags=("r1" if i % 2 else "r2",) + (() if r else ("atentie",)))
        self.btn_proc_sel.configure(text=f"▶  Procesează selectate ({len(self.bifate)})")

    def _click_alege(self, e):
        row = self.t_alege.identify_row(e.y)
        if not row or self.t_alege.identify_region(e.x, e.y) == "heading": return
        if row in self.bifate: self.bifate.discard(row)
        else: self.bifate.add(row)
        self.t_alege.set(row, "✓", "☑" if row in self.bifate else "☐")
        self.btn_proc_sel.configure(text=f"▶  Procesează selectate ({len(self.bifate)})")

    def _bifeaza(self, da):
        for row in self.t_alege.get_children():
            (self.bifate.add if da else self.bifate.discard)(row)
            self.t_alege.set(row, "✓", "☑" if da else "☐")
        self.btn_proc_sel.configure(text=f"▶  Procesează selectate ({len(self.bifate)})")

    def proceseaza_selectate(self):
        if not self.bifate: messagebox.showinfo("SkiFoto", "Nu ai bifat niciun produs."); return
        lucrari = [(s, self.grupuri_alege[s], None) for s in sorted(self.bifate, key=M.cheie_sku)]
        self.porneste(lucrari, verificare=True)

    # ---- VERIFICARE
    def pagina_verifica(self):
        p = self.continut
        titlu(p, "Verificare înainte de procesare", "Ce trebuie corectat la produsele noi, ca pozele să iasă bine din prima.").pack(anchor="w", fill="x")
        bt = tk.Frame(p, bg=FUNDAL); bt.pack(fill="x", pady=10)
        buton(bt, "↻  Verifică din nou", lambda: self.arata("verifica"), bg=GRI).pack(side="left")
        self.btn_corect = buton(bt, "✎  Completează / corectează datele", self.corecteaza_date, bg=PORTOCALIU)
        self.btn_corect.pack(side="left", padx=8)
        buton(bt, "📁  Folderul cu poze", lambda: deschide(self.cfg.get("folder_poze", "")), bg=GRI).pack(side="left")
        self.chk_toate = tk.BooleanVar(value=getattr(self, "_ver_toate", False))
        def comuta():
            self._ver_toate = self.chk_toate.get(); self.arata("verifica")
        tk.Checkbutton(p, text="Verifică și produsele deja procesate", variable=self.chk_toate, bg=FUNDAL, fg=TEXT,
                       font=(FONT, 10), command=comuta, activebackground=FUNDAL).pack(anchor="w", pady=(0, 6))
        fr, self.t_ver = arbore(p, ("Tip", "SKU / fișier", "Ce e de făcut"), (190, 260, 560), 18)
        fr.pack(fill="both", expand=True)
        self.t_ver.bind("<Double-1>", self._dublu_ver)
        self.stare("Verific…")
        toate = getattr(self, "_ver_toate", False)
        def lucru():
            g, gr = self._scaneaza()
            if g is None: self.q.put(("verif", None)); return
            if not toate: g = {k: v for k, v in g.items() if M.stare_produs(self.iesire, v["rel"], k, v["poze"]) == "nou"}
            self.q.put(("verif", (M.verifica(g, M.incarca_catalog(), gr), g)))
        threading.Thread(target=lucru, daemon=True).start()

    def _umple_ver(self, rez):
        t = self.t_ver; t.delete(*t.get_children()); i = 0
        if rez is None:
            t.insert("", "end", values=("Setări", "Folder poze", "Alege folderul cu poze din Setări."), tags=("eroare",)); return
        v, g = rez; self._ver_grupuri = g; self._ver = v
        def add(tip, cine, ce, tag):
            nonlocal i; t.insert("", "end", values=(tip, cine, ce), tags=("r1" if i % 2 else "r2", tag)); i += 1
        for f in v["nume_gresite"]: add("Fără cod", os.path.basename(f), f"Mută poza într-un folder cu codul produsului (ex. S99-156) — {os.path.dirname(f)}", "eroare")
        for s in v["fara_categorie"]: add("Categorie neacceptată", s, "Prefixul nu e pentru schiuri, clăpari, plăci sau boots: se sare", "atentie")
        for s, mt in v.get("sarite", []): add("Sărit", s, mt + ": nu se procesează", "atentie")
        for s in v["lipsa_catalog"]: add("Lipsă din catalog", s, "Încarcă un catalog nou sau completează datele (dublu-click)", "eroare")
        for s, pr in v["date_suspecte"]: add("Date suspecte", s, pr + " (dublu-click pentru corectare)", "atentie")
        for s, f in v["poze_lipsa"]: add("Poze lipsă", s, f, "atentie")
        n = i
        if n == 0: add("✓ Totul e în regulă", f"{len(g)} produse", "Poți procesa.", "")
        self.btn_corect.configure(state="normal" if (v["lipsa_catalog"] or v["date_suspecte"]) else "disabled")
        self.stare(f"Verificare: {len(g)} produse, {n} lucruri de corectat.")

    def _dublu_ver(self, e):
        row = self.t_ver.identify_row(e.y)
        if row and self.t_ver.set(row, "Tip") in ("Lipsă din catalog", "Date suspecte"):
            self.corecteaza_date([self.t_ver.set(row, "SKU / fișier")])

    def corecteaza_date(self, skus=None):
        v = getattr(self, "_ver", None)
        if skus is None:
            if not v: return
            skus = list(dict.fromkeys(v["lipsa_catalog"] + [s for s, _ in v["date_suspecte"]]))
        probleme = {}
        if v:
            for s in v["lipsa_catalog"]: probleme.setdefault(s, []).append("Lipsă din catalog")
            for s, pr in v["date_suspecte"]: probleme.setdefault(s, []).append(pr)
        DialogDate(self.root, skus, probleme, la_salvare=lambda: self.arata("verifica") if self.pagina == "verifica" else None)

    # ---- DE APROBAT
    def pagina_aproba(self, selecteaza=None):
        p = self.continut
        titlu(p, "De aprobat", "Taste: Enter = aprobă  ·  Delete = șterge  ·  R = refă  ·  ↑ ↓ = alt produs. "
              "„Aprobă” mută pozele în PROCESAT (SITE, FARA_TEXT, GOOGLE, WEBP, INSTAGRAM, TIKTOK).").pack(anchor="w", fill="x")
        corp = tk.Frame(p, bg=FUNDAL); corp.pack(fill="both", expand=True, pady=(10, 0))
        st = tk.Frame(corp, bg=FUNDAL, width=330); st.pack(side="left", fill="y"); st.pack_propagate(False)
        fr, self.t_apr = arbore(st, ("SKU", "Categorie", "!"), (100, 150, 40), 8)
        self.t_apr.column("!", anchor="center"); fr.pack(fill="both", expand=True)
        b1 = tk.Frame(st, bg=FUNDAL); b1.pack(fill="x", pady=(8, 0))
        buton(b1, "✓ Aprobă toate fără ⚠", lambda: self.aproba_toate(False), bg=VERDE).pack(fill="x")
        buton(b1, "✓ Aprobă toate", lambda: self.aproba_toate(True), bg=GRI).pack(fill="x", pady=(6, 0))
        dr = tk.Frame(corp, bg=FUNDAL); dr.pack(side="left", fill="both", expand=True, padx=(18, 0))
        sus = tk.Frame(dr, bg=FUNDAL); sus.pack(fill="x")
        self.lbl_apr = tk.Label(sus, text="", font=(FONT, 13, "bold"), fg=TEXT, bg=FUNDAL, anchor="w", justify="left")
        self.lbl_apr.pack(side="left", fill="x", expand=True)
        self.lbl_note = tk.Label(dr, text="", font=(FONT, 10), fg=PORTOCALIU, bg=FUNDAL, anchor="w", justify="left", wraplength=780)
        self.lbl_note.pack(fill="x", pady=(2, 6))
        bt = tk.Frame(dr, bg=FUNDAL); bt.pack(fill="x", pady=(0, 8))
        buton(bt, "✓  Aprobă", self.aproba_unul, bg=VERDE).pack(side="left")
        buton(bt, "↻  Refă…", self.refa, bg=PORTOCALIU).pack(side="left", padx=8)
        buton(bt, "✗  Șterge", self.sterge_unul, bg=ROSU).pack(side="left")
        buton(bt, "📁", lambda: self._produs_sel() and deschide(self._folder_sel()), bg=GRI).pack(side="left", padx=8)
        self.var_vedere = tk.StringVar(value=getattr(self, "_vedere", ""))
        vd = tk.Frame(dr, bg=FUNDAL); vd.pack(fill="x", pady=(0, 6))
        tk.Label(vd, text="Arată pozele:", font=(FONT, 10, "bold"), fg=TEXT, bg=FUNDAL).pack(side="left", padx=(0, 6))
        for et, v in (("Site", ""), ("Fără bandă", "FARA_TEXT"), ("Instagram", "INSTAGRAM"), ("TikTok", "TIKTOK")):
            tk.Radiobutton(vd, text=et, value=v, variable=self.var_vedere, bg=FUNDAL, fg=TEXT, font=(FONT, 10), selectcolor="white",
                           activebackground=FUNDAL, command=self._arata_produs).pack(side="left", padx=(0, 8))
        self.galerie = Derulant(dr, bg="white"); self.galerie.pack(fill="both", expand=True)
        self.t_apr.bind("<<TreeviewSelect>>", lambda e: self._arata_produs())
        self._umple_apr(selecteaza)
        self._leaga_taste()

    def _leaga_taste(self):
        def tasta(fn):
            def h(e):
                if self.pagina != "aproba" or e.widget.winfo_toplevel() is not self.root: return
                if isinstance(e.widget, (tk.Entry, ttk.Entry)): return
                if e.keysym in ("Up", "Down") and isinstance(e.widget, ttk.Treeview): return
                fn(); return "break"
            return h
        for k, fn in (("<Return>", self.aproba_unul), ("<KP_Enter>", self.aproba_unul), ("<Delete>", lambda: self.sterge_unul(False)),
                      ("<BackSpace>", lambda: self.sterge_unul(False)), ("<r>", self.refa), ("<R>", self.refa),
                      ("<Up>", lambda: self._muta_sel(-1)), ("<Down>", lambda: self._muta_sel(1))):
            self.root.bind(k, tasta(fn))
        self.t_apr.focus_set()

    def _muta_sel(self, d):
        kids = list(self.t_apr.get_children()); sku = self._produs_sel()
        if not kids: return
        i = kids.index(sku) + d if sku in kids else 0
        if 0 <= i < len(kids): self.t_apr.selection_set(kids[i]); self.t_apr.see(kids[i])

    def _umple_apr(self, selecteaza=None):
        t = self.t_apr; t.delete(*t.get_children()); self._apr = {}
        for i, (rel, sku, info) in enumerate(M.produse_de_aprobat(self.iesire)):
            self._apr[sku] = (rel, info); n = len(atn(info.get("note")))
            t.insert("", "end", iid=sku, values=(sku, M.NUME_CATEGORII.get(info.get("categorie"), "?"), "⚠" if n else "✓"),
                     tags=("r1" if i % 2 else "r2",) + (("atentie",) if n else ()))
        kids = t.get_children()
        if not kids:
            self.lbl_apr.configure(text="Nimic de aprobat. 👍"); self.lbl_note.configure(text="")
            for w in self.galerie.interior.winfo_children(): w.destroy()
        else:
            s = selecteaza if selecteaza in kids else kids[0]
            t.selection_set(s); t.see(s)
        self.actualizeaza_catalog_info()

    def _produs_sel(self):
        s = self.t_apr.selection(); return s[0] if s else None
    def _folder_sel(self):
        sku = self._produs_sel(); rel, _ = self._apr[sku]; return M.dest_verificare(self.iesire, rel, sku)

    def _arata_produs(self):
        sku = self._produs_sel()
        if not sku: return
        rel, info = self._apr[sku]; folder = self._folder_sel()
        self.lbl_apr.configure(text=f"{sku}   {info.get('text') or ''}")
        self.lbl_note.configure(text="\n".join(n if str(n).startswith(M.INFO) else "⚠ " + n for n in info["note"])
                                if info.get("note") else "✓ Fără observații")
        g = self.galerie.interior
        for w in g.winfo_children(): w.destroy()
        self._gal_refs = []
        self._vedere = self.var_vedere.get()
        sub = os.path.join(folder, self._vedere) if self._vedere else folder
        fis = [f for f in (info.get("fisiere") or []) if os.path.exists(os.path.join(sub, f))]
        self.galerie.update_idletasks(); wg = self.galerie.winfo_width()
        lat = max(150, min(330, (wg - 70) // 3)) if wg > 200 else 240
        for i, f in enumerate(fis):
            cale = os.path.join(sub, f)
            try:
                ph = ImageTk.PhotoImage(miniatura(cale, lat))
            except Exception:
                continue
            self._gal_refs.append(ph)
            cel = tk.Frame(g, bg="white"); cel.grid(row=i // 3, column=i % 3, padx=5, pady=5)
            l = tk.Label(cel, image=ph, bg="white", cursor="hand2", highlightbackground=RAND2, highlightthickness=1); l.pack()
            l.bind("<Button-1>", lambda e, c=cale: deschide(c))
            tk.Label(cel, text=f, font=(FONT, 9), fg=GRI, bg="white").pack()
        self.galerie.sus()

    def aproba_unul(self):
        sku = self._produs_sel()
        if not sku: return
        kids = list(self.t_apr.get_children()); urm = kids[kids.index(sku) + 1] if kids.index(sku) + 1 < len(kids) else None
        rel, _ = self._apr[sku]; M.aproba(self.iesire, rel, sku)
        self.stare(f"{sku} aprobat → {M.dest_final(self.iesire, rel, sku)}")
        self._lista_site_mai_tarziu()
        self._umple_apr(urm)

    def _lista_site_mai_tarziu(self):
        """Lista PENTRU_SITE_NOI.xlsx se rescrie o singură dată după o serie de aprobări rapide."""
        if getattr(self, "_job_lista", None): self.root.after_cancel(self._job_lista)
        def scrie():
            self._job_lista = None
            self.actualizeaza_catalog_info()
        self._job_lista = self.root.after(1500, scrie)

    def aproba_toate(self, si_cu_atentionari):
        lst = [(s, r) for s, (r, inf) in self._apr.items() if si_cu_atentionari or not atn(inf.get("note"))]
        if not lst: messagebox.showinfo("SkiFoto", "Nu sunt produse fără observații."); return
        if not messagebox.askyesno("SkiFoto", f"Aprob {len(lst)} produse?"): return
        for s, r in lst: M.aproba(self.iesire, r, s)
        self.stare(f"{len(lst)} produse aprobate."); self._lista_site_mai_tarziu(); self._umple_apr()

    def sterge_unul(self, intreaba=True):
        sku = self._produs_sel()
        if not sku: return
        if intreaba and not messagebox.askyesno("SkiFoto", f"Șterg pozele generate pentru {sku}?\n(Pozele tale originale nu sunt atinse.)"):
            return
        kids = list(self.t_apr.get_children()); urm = kids[kids.index(sku) + 1] if kids.index(sku) + 1 < len(kids) else None
        rel, _ = self._apr[sku]; M.respinge(self.iesire, rel, sku)
        self.stare(f"{sku}: pozele generate au fost șterse (originalele sunt neatinse)."); self._umple_apr(urm)

    def refa(self):
        sku = self._produs_sel()
        if not sku: return
        rel, info = self._apr[sku]
        g, _ = self._scaneaza()
        if not g or sku not in g:
            messagebox.showerror("SkiFoto", f"Nu mai găsesc pozele originale pentru {sku} în folderul cu poze."); return
        DialogRefa(self.root, sku, g[sku], info, lambda opt: self.porneste([(sku, g[sku], opt)], verificare=False, inapoi=sku))

    # ---------------------------------------------------------------- pornire procesare
    def proceseaza_tot(self):
        if not self._setari_ok(): return
        try:
            noi = M.catalog_automat()
            if noi: self._m_catalog_auto(noi)
        except Exception:
            log.error(traceback.format_exc())
        g, gr = self._scaneaza()
        noi = {k: v for k, v in g.items() if M.stare_produs(self.iesire, v["rel"], k, v["poze"]) == "nou"}
        if not noi and not gr:
            messagebox.showinfo("SkiFoto", "Toate produsele din folderul cu poze sunt deja procesate.\n\n"
                                "Produsele noi sau cu poze schimbate se procesează singure. Ca să refaci tot: "
                                "Setări → Setări avansate → Reia tot de la zero."); return
        self.porneste([(s_, noi[s_], None) for s_ in sorted(noi, key=M.cheie_sku)], verificare=True, gresite=gr,
                      sinc=(g, gr, self.cfg["folder_poze"]))

    def reia_erori(self):
        if not self._setari_ok(): return
        g, gr = self._scaneaza()
        er = M.citeste_erori(self.iesire)
        lst = {k: v for k, v in (g or {}).items() if k in er}
        if not lst:
            messagebox.showinfo("SkiFoto", "Nu sunt produse cu erori de reluat. 👍"); return
        self.porneste([(s_, lst[s_], None) for s_ in sorted(lst, key=M.cheie_sku)], verificare=True)

    def verifica_tot(self):
        if not self._setari_ok(): return
        if self.lucru and self.lucru.is_alive():
            messagebox.showinfo("SkiFoto", "Așteaptă să se termine procesarea (verificarea finală rulează oricum la sfârșit)."); return
        dp = DialogProgres(self.root, "Verific toate produsele: folderul cu poze ↔ PROCESAT…")
        def lucru():
            try:
                g, _ = self._scaneaza()
                v = M.verificare_finala(self.iesire, g or {}, M.incarca_catalog(), aplica=True,
                                        progres=lambda i, k, s_: self.q.put(("progres_dialog", dp, i / max(k, 1))))
                v["excel"] = M.scrie_verificare_excel(v, os.path.join(self.iesire, f"VERIFICARE_{datetime.datetime.now():%Y-%m-%d_%H-%M}.xlsx"))
                self.q.put(("verificare_gata", dp, v))
            except Exception as e:
                log.error(traceback.format_exc()); self.q.put(("verificare_gata", dp, {"eroare": str(e)}))
        threading.Thread(target=lucru, daemon=True).start()

    def _m_verificare_gata(self, dp, v):
        try: dp.destroy()
        except Exception: pass
        if v.get("eroare"): self.eroare(f"Verificarea nu a putut fi făcută:\n{v['eroare']}"); return
        r = v["rezumat"]
        txt = (f"🟢 {r['ok']} produse în regulă\n🔴 {r['grav']} cu probleme grave – mutate la „De aprobat”\n"
               f"🟡 {r['marunt']} cu probleme mărunte – se refac singure la următorul „Procesează”\n"
               f"🗂 {r['orfani']} orfani și {r['straine']} fișiere străine – mutate în _DE_STERS\n\nDeschid lista completă (Excel)?")
        if messagebox.askyesno("Verificarea finală", txt): deschide(v["excel"])
        self.arata("aproba" if r["grav"] else "start")

    def _setari_ok(self):
        if not self.cfg.get("folder_poze") or not os.path.isdir(self.cfg["folder_poze"]):
            messagebox.showwarning("SkiFoto", "Alege mai întâi folderul cu poze din Setări."); self.setari(); return False
        return True

    def porneste(self, lucrari, verificare=True, gresite=(), inapoi=None, sinc=None):
        """Cu verificare: intai raportul (ce am gasit in foldere si in catalog), apoi procesarea, dupa „Continuă”."""
        if self.lucru and self.lucru.is_alive():
            messagebox.showinfo("SkiFoto", "O procesare rulează deja."); return
        if not self._setari_ok(): return
        if not verificare:
            self._porneste_efectiv(lucrari, inapoi, sinc); return
        dp = DialogProgres(self.root, "Verific folderele cu poze și catalogul…")
        grupuri = {s_: g for s_, g, _ in lucrari}
        def lucru():
            plan = {}
            try:
                if self.cfg.get("surse_poze"):
                    plan = M.plan_surse(grupuri, M.scaneaza_surse(self.cfg.get("surse_poze")))
            except Exception:
                log.error(traceback.format_exc())
            try:
                rap = M.raport_inainte(grupuri, M.incarca_catalog(), gresite, self.cfg.get("folder_poze"),
                                       progres=lambda i, n, sku: self.q.put(("progres_dialog", dp, i / max(n, 1))), plan=plan,
                                       iesire_raport=self.iesire)
                rap["plan"] = plan
            except Exception:
                log.error(traceback.format_exc()); rap = None
            self.q.put(("raport_gata", dp, rap, lucrari, inapoi, sinc))
        threading.Thread(target=lucru, daemon=True).start()

    def _m_progres_dialog(self, dp, f):
        try: dp.progres(f)
        except Exception: pass

    def _m_raport_gata(self, dp, rap, lucrari, inapoi, sinc):
        try: dp.destroy()
        except Exception: pass
        if rap is None:
            self._porneste_efectiv(lucrari, inapoi, sinc); return
        d = DialogRaport(self.root, rap)
        if d.raspuns != "da": self.stare("Procesarea a fost anulată."); return
        bune = set(rap["de_procesat"])
        plan = rap.get("plan") or {}
        if plan:                     # pozele din celelalte surse se citesc direct de acolo (nimic nu se copiaza)
            lucrari = [(s_, M.grup_din_sursa(g, *plan[s_]) if s_ in plan else g, o) for s_, g, o in lucrari]
        lucrari = [x for x in lucrari if x[0] in bune]
        if not lucrari and not (sinc and rap["rezumat"]["copiate"]):
            messagebox.showinfo("SkiFoto", "Nu a rămas niciun produs care se poate procesa."); return
        self._porneste_efectiv(lucrari, inapoi, sinc)

    def _porneste_efectiv(self, lucrari, inapoi, sinc):
        ok, cine = M.blocheaza(self.iesire)
        if not ok:
            messagebox.showwarning("SkiFoto", f"Calculatorul „{cine.get('host')}” procesează acum aceleași foldere "
                                   f"(de la {cine.get('data', '')}).\n\nAșteaptă să termine, apoi apasă din nou „Procesează”."); return
        catalog = M.incarca_catalog()
        self.inapoi = inapoi
        self.arata("progres", n=len(lucrari))
        self.t_start = time.time(); self.timpi = []
        self.lucru = Procesare(lucrari, catalog, self.iesire, self.q, sinc); self.lucru.start()
        self.stare(f"Procesez {len(lucrari)} produse…")

    def pauza(self):
        if not self.lucru: return
        if self.lucru.pauza.is_set():
            self.lucru.pauza.clear(); self.btn_pauza.configure(text="▶  Continuă"); self.stare("Pauză (termin produsul curent).")
        else:
            self.lucru.pauza.set(); self.btn_pauza.configure(text="⏸  Pauză"); self.stare("Continuă…")

    def stop(self):
        if self.lucru and messagebox.askyesno("SkiFoto", "Opresc după produsul curent?"):
            self.lucru.oprit = True; self.lucru.pauza.set(); self.stare("Se oprește după produsul curent…")

    # ---------------------------------------------------------------- mesaje din fundal
    def _citeste_coada(self):
        try:
            while True:
                m = self.q.get_nowait(); getattr(self, "_m_" + m[0])(*m[1:])
        except queue.Empty:
            pass
        except Exception:
            log.error(traceback.format_exc())
        self.root.after(150, self._citeste_coada)

    def _m_info(self, text):
        if self.pagina == "progres": self.lbl_curent.configure(text=text)
        self.stare(text)

    def _m_fatal(self, text):
        self.arata("start"); self.eroare(text)

    def _m_start(self, sku, i, n):
        if self.pagina != "progres": return
        if i == 1: self._t_start = time.time()
        self.lbl_curent.configure(text=f"[{i}/{n}]  {sku}  —  {M.NUME_CATEGORII.get(M.categorie(sku), '')}")

    def _m_gata(self, rez, thumbs, i, n):
        self.timpi.append(rez["secunde"])
        if self.pagina != "progres": return
        self.pb.configure(value=i)
        ramas = (n - i) * (time.time() - getattr(self, "_t_start", time.time())) / max(i, 1)
        gata_la = datetime.datetime.now() + datetime.timedelta(seconds=ramas)
        med = sum(self.timpi) / max(len(self.timpi), 1)
        self.lbl_timp.configure(text=f"{i} din {n} gata  ·  mai durează cam {M._durata(ramas)} (gata pe la {gata_la:%H:%M}"
                                     f"{'' if gata_la.date() == datetime.date.today() else gata_la.strftime(', %d.%m')})"
                                     f"  ·  {M._durata(med)} pe produs")
        for w in self.cadru_thumbs.winfo_children(): w.destroy()
        self._thumb_refs = [ImageTk.PhotoImage(t) for t in thumbs]
        for ph in self._thumb_refs: tk.Label(self.cadru_thumbs, image=ph, bg="white").pack(side="left", padx=(0, 8))
        tag = "r1" if i % 2 else "r2"
        stare = "OK" if rez["ok"] and not atn(rez["note"]) else ("⚠ verifică" if rez["ok"] else "✗ eroare")
        self.t_log.insert("", 0, values=(rez["sku"], stare, f"{rez['secunde']:.0f} s", "; ".join(rez["note"])),
                          tags=(tag,) + (() if stare == "OK" else ("atentie" if rez["ok"] else "eroare",)))

    def _m_final(self, rezultate, raport, durata, oprit, verif=None):
        self.ultimul_raport = raport
        if raport:
            self.cfg["ultim_raport"] = raport; M.salveaza_setari(self.cfg)
        ok = sum(1 for r in rezultate if r["ok"] and not atn(r["note"])); de_v = sum(1 for r in rezultate if r["ok"] and atn(r["note"]))
        err = sum(1 for r in rezultate if not r["ok"])
        mesaj = f"{len(rezultate)} produse în {M._durata(durata)}: {ok} OK, {de_v} de verificat, {err} cu erori."
        if verif:
            v = verif["rezumat"]
            mesaj += (f"\nVerificarea finală: {v['ok']} în regulă, {v['grav']} grave (mutate la „De aprobat”), "
                      f"{v['marunt']} mărunte (se refac singure data viitoare).")
        self.stare(("Oprit. " if oprit else "Gata! ") + mesaj)
        notifica("SkiFoto: " + ("oprit" if oprit else "gata"), mesaj)
        try:
            self.root.deiconify(); self.root.lift(); self.root.bell()
        except Exception:
            pass
        asteapta = [r for r in rezultate if r["ok"] and not r.get("aprobat")]
        if verif and verif["rezumat"]["grav"] and not asteapta:
            self.arata("aproba"); self.stare(mesaj.replace("\n", "  ·  ")); return
        if asteapta:
            self.arata("aproba", selecteaza=self.inapoi or asteapta[0]["sku"])
            self.stare(mesaj.replace("\n", "  ·  ") + f"  ·  {len(asteapta)} așteaptă aprobarea ta.")
        else:
            self.arata("start")
            if raport and messagebox.askyesno("SkiFoto", mesaj + "\n\nToate au intrat direct în PROCESAT. Deschid raportul?"): deschide(raport)

    def _m_catalog_auto(self, noi):
        self.actualizeaza_catalog_info()
        self.stare("Catalog încărcat automat: " + ", ".join(noi))

    def _m_cifre(self, n):
        if self.pagina != "start": return
        for k, v in n.items():
            if k in self.cutii: self.cutii[k].configure(text=str(v))
            if k == "_erori":
                self.btn_erori.configure(text=f"🔁  Reia doar erorile ({v})" if v else "🔁  Reia doar erorile (0)")
            if k == "_foto":
                self.lbl_foto.configure(text=f"📷  Ce trebuie fotografiat: {v} produse cu stoc fără poze" if v else
                                        "📷  Toate produsele cu stoc au poze 👍")
        self.stare(f"Folder poze: {self.cfg.get('folder_poze') or '(nesetat)'}")

    def _m_alege(self, g):
        if self.pagina != "alege": return
        self._cat_cache = M.incarca_catalog()
        for sku, x in g.items(): x["_stare"] = M.stare_produs(self.iesire, x["rel"], sku, x["poze"])
        self.grupuri_alege = g; self._umple_alege(); self.stare(f"{len(g)} produse găsite.")
        del self._cat_cache

    def _m_verif(self, rez):
        if self.pagina == "verifica": self._umple_ver(rez)

    def _m_catalog(self, ok, rez):
        self.actualizeaza_catalog_info()
        if not ok:
            messagebox.showerror("SkiFoto", f"Catalogul nu a putut fi citit:\n\n{rez}"); self.stare("Catalog necitit."); return
        n, probleme = rez
        self.stare(f"Catalog încărcat: {n} produse.")
        if probleme:
            DialogProblemeCatalog(self.root, n, probleme)
        else:
            messagebox.showinfo("SkiFoto", f"Catalog încărcat: {n} produse.\nNu am găsit date suspecte.")
        if self.pagina == "start": self.arata("start")

    def _m_update(self, versiune, url, note):
        self._update = (versiune, url, note)
        self.btn_update.configure(text=f"⬆  Versiune nouă {versiune} — Actualizează")
        self._deseneaza_antet()
        # actualizare automata la pornire (nu in timpul procesarii); se poate opri din Setari → avansate
        if self.cfg.get("actualizare_automata", True) and not (self.lucru and self.lucru.is_alive()):
            self.actualizeaza(automat=True)

    def _m_descarcare(self, f):
        if hasattr(self, "_dlg_upd"): self._dlg_upd.progres(f)

    def _app_mac(self):
        """Calea SkiFoto.app care ruleaza acum (None daca nu ruleaza din aplicatia instalata)."""
        p = os.path.abspath(sys.executable)
        while p and p != os.path.dirname(p):
            if p.endswith(".app"): return p
            p = os.path.dirname(p)
        return None

    def _instaleaza_mac_automat(self, dmg):
        """Inlocuieste SkiFoto.app cu cea din .dmg dupa ce programul se inchide, apoi il porneste din nou."""
        app = self._app_mac()
        if not app or not os.access(os.path.dirname(app), os.W_OK): return False
        sh = os.path.join(tempfile.gettempdir(), "skifoto_update.sh")
        with open(sh, "w") as f:
            f.write(f"""#!/bin/bash
while kill -0 {os.getpid()} 2>/dev/null; do sleep 1; done
MNT=$(mktemp -d /tmp/skifoto_dmg.XXXX)
hdiutil attach -nobrowse -quiet -mountpoint "$MNT" "{dmg}" || exit 1
SRC=$(ls -d "$MNT"/*.app | head -1)
rm -rf "{app}.nou" && ditto "$SRC" "{app}.nou" && rm -rf "{app}" && mv "{app}.nou" "{app}"
hdiutil detach -quiet "$MNT"
xattr -dr com.apple.quarantine "{app}" 2>/dev/null
open "{app}"
""")
        os.chmod(sh, 0o755)
        subprocess.Popen(["/bin/bash", sh], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True

    def _m_instaleaza(self, cale):
        try:
            if MAC:
                try: self._dlg_upd.destroy()
                except Exception: pass
                if self._instaleaza_mac_automat(cale):
                    log.info("Actualizare automata Mac: %s", cale); self.root.destroy(); return
                subprocess.Popen(["open", cale])
                messagebox.showinfo("SkiFoto", "S-a deschis SkiFoto.dmg.\nTrage SkiFoto în Applications (Înlocuiește), apoi pornește-l din nou.")
            else:
                subprocess.Popen([cale, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], close_fds=True)
        except Exception as e:
            messagebox.showerror("SkiFoto", f"Nu pot porni actualizarea:\n{e}"); return
        if not MAC: self.root.destroy()

    def _m_eroare(self, text):
        if hasattr(self, "_dlg_upd"):
            self._dlg_upd.destroy(); del self._dlg_upd
        messagebox.showerror("SkiFoto", text)

    # ---------------------------------------------------------------- catalog, drag & drop, fisiere
    def incarca_catalog(self, cale=None):
        cale = cale or filedialog.askopenfilename(title="Alege catalogul descărcat din MASTER",
                                                  filetypes=[("Excel sau CSV", "*.xlsx *.xlsm *.csv *.tsv *.txt"), ("Toate", "*.*")])
        if not cale: return
        self.stare("Citesc catalogul…")
        def lucru():
            try: self.q.put(("catalog", True, M.importa_catalog(cale)))
            except Exception as e:
                log.error(traceback.format_exc()); self.q.put(("catalog", False, str(e)))
        threading.Thread(target=lucru, daemon=True).start()

    def la_drop(self, e):
        cai = list(self.root.tk.splitlist(e.data))
        cat = [c for c in cai if os.path.splitext(c)[1].lower() in (".xlsx", ".xlsm", ".csv", ".tsv")]
        if cat: self.incarca_catalog(cat[0]); return
        fis = []
        for c in cai:
            if os.path.isdir(c):
                for d, _, ff in os.walk(c): fis += [os.path.join(d, f) for f in ff]
            else: fis.append(c)
        fp = self.cfg.get("folder_poze") or ""
        g, gr = M.gaseste_poze(fp, self.iesire, fisiere=fis)
        g = {k: v for k, v in g.items() if M.procesabil(k)}
        if not g:
            messagebox.showinfo("SkiFoto", "Nu am găsit produse în ce ai tras în fereastră.\n"
                                "Trage folderele produselor (ex. S99-156) sau poze cu nume de cod (ex. 26CA5.jpg)."); return
        if not messagebox.askyesno("SkiFoto", f"Procesez {len(g)} produse?\n\n" + ", ".join(sorted(g, key=M.cheie_sku)[:30])
                                   + ("…" if len(g) > 30 else "")): return
        self.porneste([(s, g[s], None) for s in sorted(g, key=M.cheie_sku)], verificare=True, gresite=gr)

    def deschide_raport(self):
        r = self.ultimul_raport
        if not r or not os.path.exists(r):
            import glob
            lst = sorted(glob.glob(os.path.join(self.iesire or "", "RAPORT_*.html")))
            r = lst[-1] if lst else None
        if r: deschide(r)
        else: messagebox.showinfo("SkiFoto", "Încă nu există niciun raport.")

    def deschide_rezultate(self):
        if self.iesire:
            d = os.path.join(self.iesire, M.FOLDER_PROCESAT); os.makedirs(d, exist_ok=True); deschide(d)
        else: messagebox.showinfo("SkiFoto", "Alege mai întâi folderul cu poze din Setări.")

    def pentru_site(self):
        if not self.iesire: messagebox.showinfo("SkiFoto", "Alege mai întâi folderul cu poze din Setări."); return
        lst = M.produse_pentru_site(self.iesire)
        cale = M.scrie_lista_site(self.iesire) if lst else None
        txt = (f"{len(lst)} produse au poze noi care nu au fost încă predate pentru site:\n"
               + ", ".join(s for s, _ in lst[:25]) + ("…" if len(lst) > 25 else "")
               + f"\n\nPozele sunt în {os.path.join(self.iesire, M.FOLDER_SITE)}\nLista: {cale or '(închide fișierul din Excel și încearcă din nou)'}"
               "\n\nDupă ce trimiți lista celui care urcă pozele, apasă „Am predat lista”: "
               "lista se păstrează cu data de azi, iar data viitoare apar doar produsele noi.") if lst else \
              "Nu sunt produse noi pentru site. Toate pozele procesate au fost deja predate."
        opt = [("📄  Deschide lista", "lista"), ("📁  Folderul PROCESAT", "folder"), ("✓  Am predat lista", "predat"), ("Închide", None)] if lst \
            else [("📁  Folderul PROCESAT", "folder"), ("Închide", None)]
        d = DialogIntrebare(self.root, "Pentru site", txt, opt)
        if d.raspuns == "lista" and cale: deschide(cale)
        elif d.raspuns == "folder": self.deschide_rezultate()
        elif d.raspuns == "predat":
            c, n = M.marcheaza_predat(self.iesire)
            self.stare(f"{n} produse marcate ca predate. Lista: {c}"); self.actualizeaza_catalog_info()
            if c and messagebox.askyesno("SkiFoto", f"{n} produse marcate ca predate.\nLista a fost salvată:\n{c}\n\nO deschid?"): deschide(c)

    def pagina_fara(self):
        p = self.continut
        titlu(p, "Produse fără poze", "Produsele din catalog (cu stoc, din categoriile procesate) care nu au niciun folder "
              "cu poze. Fă un folder cu codul produsului în folderul cu poze și pune pozele în el.").pack(anchor="w", fill="x")
        bt = tk.Frame(p, bg=FUNDAL); bt.pack(fill="x", pady=10)
        buton(bt, "💾  Salvează lista în Excel", self._salveaza_fara, bg=BLEU).pack(side="left")
        buton(bt, "📁  Folderul cu poze", lambda: deschide(self.cfg.get("folder_poze", "")), bg=GRI).pack(side="left", padx=8)
        self.lbl_fara = tk.Label(bt, text="Caut…", font=(FONT, 11, "bold"), fg=TEXT, bg=FUNDAL); self.lbl_fara.pack(side="left", padx=12)
        fr, self.t_fara = arbore(p, ("Cod", "Marcă", "Model", "Mărime", "Categorie", "Stoc"), (130, 130, 280, 100, 240, 60), 18)
        fr.pack(fill="both", expand=True); self._fara = []
        def lucru():
            try:
                g, _ = self._scaneaza()
                self.q.put(("fara", M.produse_fara_poze(M.incarca_catalog(), g or {})))
            except Exception:
                log.error(traceback.format_exc()); self.q.put(("fara", []))
        threading.Thread(target=lucru, daemon=True).start()

    def _m_fara(self, lst):
        if self.pagina != "fara": return
        self._fara = lst; t = self.t_fara
        for i, (s, r) in enumerate(lst):
            t.insert("", "end", values=(s, r.get("marca", ""), r.get("model", ""), r.get("dimensiune", ""),
                                        r.get("categorie") or M.NUME_CATEGORII.get(M.categorie(s, r), ""), r.get("stoc", "")),
                     tags=("r1" if i % 2 else "r2",))
        self.lbl_fara.configure(text=f"{len(lst)} produse fără poze" if lst else "Toate produsele au poze. 👍")

    def _salveaza_fara(self):
        if not self._fara: messagebox.showinfo("SkiFoto", "Nu sunt produse fără poze."); return
        cale = filedialog.asksaveasfilename(title="Salvează lista", defaultextension=".xlsx", initialfile="PRODUSE_FARA_POZE.xlsx",
                                            initialdir=self.iesire or os.path.expanduser("~"), filetypes=[("Excel", "*.xlsx")])
        if not cale: return
        try:
            M.scrie_fara_poze(self._fara, cale); deschide(cale)
        except Exception as e:
            log.error(traceback.format_exc()); self.eroare(f"Nu am putut salva lista:\n{e}")

    def setari(self, prima_data=False):
        DialogSetari(self.root, self.cfg, prima_data, la_salvare=self._setari_salvate)

    def _setari_salvate(self):
        M.configureaza(self.cfg); M.salveaza_setari(self.cfg)
        self.stare("Setări salvate."); self.arata(self.pagina if self.pagina in ("start", "aproba") else "start")

    # ---------------------------------------------------------------- actualizare automata
    def _verifica_actualizare(self):
        repo = REPO or self.cfg.get("github_repo")
        if not repo: return
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                         headers={"Accept": "application/vnd.github+json", "User-Agent": "SkiFoto"})
            with urllib.request.urlopen(req, timeout=10, context=M.context_ssl()) as r: d = json.loads(r.read().decode())
            v = (d.get("tag_name") or "").lstrip("vV")
            ext = ".dmg" if MAC else ".exe"
            asset = next((a for a in d.get("assets", []) if a["name"].lower().endswith(ext)), None)
            if asset and versiune_tuple(v) > versiune_tuple(VERSIUNE):
                self.q.put(("update", v, asset["browser_download_url"], d.get("body") or ""))
        except Exception as e:
            log.info("Verificare actualizare: %s", e)

    def actualizeaza(self, automat=False):
        if not hasattr(self, "_update"): return
        if self.lucru and self.lucru.is_alive():
            if not automat: messagebox.showinfo("SkiFoto", "Așteaptă să se termine procesarea, apoi actualizează.")
            return
        v, url, note = self._update
        self._upd_automat = automat
        if not automat and not messagebox.askyesno("Actualizare SkiFoto", f"Instalez versiunea {v}?\n\n{note[:800]}\n\n" + ("Se descarcă SkiFoto.dmg; trage SkiFoto în Applications și înlocuiește versiunea veche." if MAC else "Programul se închide și pornește din nou singur.")):
            return
        self._dlg_upd = DialogProgres(self.root, f"Descarc SkiFoto {v}…")
        def lucru():
            try:
                dest = os.path.join(tempfile.gettempdir(), f"SkiFoto_{v}.dmg" if MAC else f"SkiFoto_Setup_{v}.exe")
                req = urllib.request.Request(url, headers={"User-Agent": "SkiFoto"})
                with urllib.request.urlopen(req, timeout=60, context=M.context_ssl()) as r, open(dest, "wb") as f:
                    tot = int(r.headers.get("Content-Length") or 0); c = 0
                    while True:
                        b = r.read(1 << 20)
                        if not b: break
                        f.write(b); c += len(b)
                        if tot: self.q.put(("descarcare", c / tot))
                self.q.put(("instaleaza", dest))
            except Exception as e:
                self.q.put(("eroare", f"Descărcarea a eșuat:\n{e}"))
        threading.Thread(target=lucru, daemon=True).start()

    def inchide(self):
        if self.lucru and self.lucru.is_alive():
            if not messagebox.askyesno("SkiFoto", "Procesarea rulează. Închid oricum?\n(Produsul curent se pierde.)"): return
        self.root.destroy()

# ============================================================ DIALOGURI
class Dialog(tk.Toplevel):
    def __init__(self, parinte, titlu_, lat=560, inalt=None):
        super().__init__(parinte); self.title(titlu_); self.configure(bg="white"); self.transient(parinte)
        self.resizable(True, True)
        if inalt: self.geometry(f"{lat}x{inalt}")
        self.bind("<Escape>", lambda e: self.destroy())
    def modal(self):
        self.update_idletasks()
        p = self.master; x = p.winfo_rootx() + (p.winfo_width() - self.winfo_width()) // 2
        y = p.winfo_rooty() + (p.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}"); self.grab_set(); self.focus_set(); self.wait_window()

class DialogIntrebare(Dialog):
    def __init__(self, parinte, titlu_, text, optiuni):
        super().__init__(parinte, "SkiFoto"); self.raspuns = None
        tk.Label(self, text=titlu_, font=(FONT, 13, "bold"), fg=BLEU_INCHIS, bg="white").pack(anchor="w", padx=20, pady=(18, 6))
        tk.Label(self, text=text, font=(FONT, 10), fg=TEXT, bg="white", justify="left", wraplength=620).pack(anchor="w", padx=20)
        bt = tk.Frame(self, bg="white"); bt.pack(fill="x", padx=20, pady=18)
        for i, (t, v) in enumerate(optiuni):
            buton(bt, t, lambda v=v: self._alege(v), bg=[BLEU, VERDE, GRI][min(i, 2)]).pack(side="left", padx=(0, 8))
        self.modal()
    def _alege(self, v): self.raspuns = v; self.destroy()

class DialogProgres(Dialog):
    def __init__(self, parinte, text):
        super().__init__(parinte, "SkiFoto")
        tk.Label(self, text=text, font=(FONT, 11, "bold"), fg=TEXT, bg="white").pack(padx=24, pady=(20, 8))
        self.pb = ttk.Progressbar(self, length=380, maximum=1.0); self.pb.pack(padx=24, pady=(0, 22))
        self.update_idletasks(); self.grab_set()
    def progres(self, f): self.pb.configure(value=f)

class DialogRaport(Dialog):
    """Raportul de dinainte de procesare: ce am gasit in foldere si in catalog."""
    NIV = {"rosu": ("⛔", "#FFCDD2"), "portocaliu": ("⚠", "#FFE0B2"), "gri": ("ℹ", "#ECEFF1")}
    def __init__(self, parinte, rap):
        super().__init__(parinte, "Înainte de procesare", 980, 620); self.rap = rap; self.raspuns = None
        r = rap["rezumat"]
        tk.Label(self, text=f"{r['foldere']} produse găsite  ·  {r['de_procesat']} se procesează"
                 + (f" ({r['cu_observatii']} cu observații)" if r["cu_observatii"] else "")
                 + (f"  ·  {r['nu_se_pot']} nu se pot procesa" if r["nu_se_pot"] else "")
                 + (f"  ·  {r['copiate']} se copiază neschimbate" if r["copiate"] else "")
                 + (f"  ·  {r['nume_gresite']} poze cu nume greșit" if r["nume_gresite"] else ""),
                 font=(FONT, 12, "bold"), fg=BLEU_INCHIS, bg="white", wraplength=930, justify="left").pack(anchor="w", padx=20, pady=(16, 4))
        tk.Label(self, text="⛔ nu se poate procesa (rămâne în folderul de lucru)    ⚠ se procesează, dar verifică    ℹ informativ",
                 font=(FONT, 9), fg=GRI, bg="white").pack(anchor="w", padx=20, pady=(0, 8))
        fr, t = arbore(self, ("", "Tip", "Cod", "Ce am găsit"), (36, 130, 110, 640), 16)
        fr.pack(fill="both", expand=True, padx=20)
        for niv, (sim, cul) in self.NIV.items(): t.tag_configure(niv, background=cul)
        for niv, tip, cod, msg in rap["randuri"]:
            t.insert("", "end", values=(self.NIV[niv][0], tip, cod, msg), tags=(niv,))
        if not rap["randuri"]:
            t.insert("", "end", values=("✔", "Totul e în regulă", "", "Nu am găsit nimic de corectat."))
        bt = tk.Frame(self, bg="white"); bt.pack(fill="x", padx=20, pady=14)
        buton(bt, f"▶  Continuă procesarea ({r['de_procesat']})", lambda: self._gata("da"), bg=VERDE).pack(side="right")
        buton(bt, "Anulează", lambda: self._gata(None), bg=GRI).pack(side="right", padx=8)
        buton(bt, "💾  Salvează în Excel…", self._excel, bg=BLEU).pack(side="left")
        self.modal()

    def _gata(self, v): self.raspuns = v; self.destroy()

    def _excel(self):
        c = filedialog.asksaveasfilename(parent=self, defaultextension=".xlsx",
                                         initialfile=f"VERIFICARE_{datetime.datetime.now():%d.%m.%Y}.xlsx", filetypes=[("Excel", "*.xlsx")])
        if not c: return
        try:
            M.scrie_raport_inainte(self.rap, c); deschide(c)
        except PermissionError:
            messagebox.showerror("SkiFoto", "Fișierul e deschis în Excel. Închide-l și încearcă din nou.", parent=self)

class DialogSetari(Dialog):
    def __init__(self, parinte, cfg, prima_data, la_salvare):
        super().__init__(parinte, "Setări SkiFoto"); self.cfg = cfg; self.la_salvare = la_salvare
        if prima_data:
            tk.Label(self, text="Bun venit în SkiFoto! Alege mai întâi unde sunt pozele.", font=(FONT, 12, "bold"),
                     fg=BLEU_INCHIS, bg="white").pack(anchor="w", padx=20, pady=(16, 0))
        f = tk.Frame(self, bg="white"); f.pack(fill="both", expand=True, padx=20, pady=14)
        self.v = {}
        def rand(r, et, w, ajutor=None):
            tk.Label(f, text=et, font=(FONT, 10, "bold"), fg=TEXT, bg="white").grid(row=r, column=0, sticky="w", pady=6, padx=(0, 12))
            w.grid(row=r, column=1, sticky="we", pady=6)
            if ajutor: tk.Label(f, text=ajutor, font=(FONT, 9), fg=GRI, bg="white").grid(row=r, column=2, sticky="w", padx=8)
        f.columnconfigure(1, weight=1)
        for r, (k, et, aj) in enumerate([("folder_poze", "Folder poze", "folderul cu câte un folder pe produs"),
                                         ("folder_rezultate", "Rezultate (opțional)", "gol = lângă folderul cu poze;\nfolderul în care se face PROCESAT\n(nu chiar PROCESAT)")]):
            fr = tk.Frame(f, bg="white"); self.v[k] = tk.StringVar(value=cfg.get(k, ""))
            ttk.Entry(fr, textvariable=self.v[k], width=58).pack(side="left", fill="x", expand=True)
            buton(fr, "Răsfoiește…", lambda k=k: self._alege(k), bg=GRI).pack(side="left", padx=(6, 0))
            rand(r, et, fr, aj)
        self.CLAR = [("Normală", "normala"), ("Puternică", "puternica")]
        self.APR = [("Doar produsele cu ⚠ așteaptă aprobarea", "avertizari"), ("Toate așteaptă aprobarea", "toate"),
                    ("Fără aprobare (totul direct în PROCESAT)", "niciuna")]
        self.cb_clar = ttk.Combobox(f, state="readonly", width=14, values=[a for a, _ in self.CLAR])
        self.cb_clar.current(next((i for i, (_, v) in enumerate(self.CLAR) if v == cfg.get("claritate")), 0))
        rand(2, "Claritate", self.cb_clar, "Puternică = mai clar, mărește cu AI și pozele medii (mai lent)")
        self.cb_apr = ttk.Combobox(f, state="readonly", width=40, values=[a for a, _ in self.APR])
        self.cb_apr.current(next((i for i, (_, v) in enumerate(self.APR) if v == cfg.get("aprobare")), 0))
        rand(3, "Aprobare", self.cb_apr)
        self.cb_stil = ttk.Combobox(f, state="readonly", width=28, values=[a for a, _ in M.NUME_STILURI])
        self.cb_stil.current(next((i for i, (_, v) in enumerate(M.NUME_STILURI) if v == cfg.get("stil_culori")), 0))
        rand(4, "Culori", self.cb_stil, "cum arată culorile produselor în poze")
        inf = M.info_catalog()
        fc = tk.Frame(f, bg="white")
        self.lbl_cat = tk.Label(fc, text=(f"{inf['produse']} produse, încărcat {inf['importat']}" if inf else "neîncărcat"),
                                font=(FONT, 10), fg=TEXT, bg="white")
        self.lbl_cat.pack(side="left")
        buton(fc, "📥  Încarcă catalog…", self._catalog, bg=GRI).pack(side="left", padx=(10, 0))
        rand(6, "Catalog produse", fc, "exportul din MASTER (.xlsx / .csv)")
        fs = tk.Frame(f, bg="white")
        self.lb_surse = tk.Listbox(fs, height=3, width=58, font=(FONT, 9), activestyle="none")
        for x in cfg.get("surse_poze") or []: self.lb_surse.insert("end", x)
        self.lb_surse.pack(side="left", fill="x", expand=True)
        bs = tk.Frame(fs, bg="white"); bs.pack(side="left", padx=(6, 0))
        buton(bs, "Adaugă folder…", self._adauga_sursa, bg=GRI).pack(fill="x")
        buton(bs, "Șterge", self._sterge_sursa, bg=GRI).pack(fill="x", pady=(4, 0))
        tk.Frame(bs, bg="white").pack()
        fa = tk.Frame(f, bg="white"); self.v["folder_catalog"] = tk.StringVar(value=cfg.get("folder_catalog", ""))
        ttk.Entry(fa, textvariable=self.v["folder_catalog"], width=58).pack(side="left", fill="x", expand=True)
        buton(fa, "Răsfoiește…", lambda: self._alege("folder_catalog"), bg=GRI).pack(side="left", padx=(6, 0))
        rand(7, "Catalog automat (opțional)", fa, "folderul unde pui exporturile din MASTER\n(ex. EXPORTURI_2026 din Google Drive):\nexportul nou se încarcă singur")
        rand(8, "Alte surse de poze", fs, "unde caută când un produs are sub 3 poze\n(în ordinea din listă; ex. Google Drive)")
        # Aspect: culorile burtierei, ale ramelor lupelor si ale textului
        fa2 = tk.Frame(f, bg="white")
        self.MODURI = [("Automat (după fiecare produs)", "automat"), ("Personalizat", "personalizat")]
        self.cb_mod = ttk.Combobox(fa2, state="readonly", width=28, values=[a for a, _ in self.MODURI])
        self.cb_mod.current(1 if cfg.get("culori_mod") == "personalizat" else 0); self.cb_mod.pack(side="left")
        self.cul = {k: cfg.get(k) or "" for k in ("culoare_banda", "culoare_rame", "culoare_text")}
        self.btn_cul = {}
        for k, t in (("culoare_banda", "Burtieră"), ("culoare_rame", "Lupe și linii"), ("culoare_text", "Text")):
            b_ = tk.Label(fa2, text=t, font=(FONT, 9, "bold"), padx=8, pady=4, cursor="hand2", relief="solid", bd=1)
            b_.pack(side="left", padx=(6, 0)); b_.bind("<Button-1>", lambda e, k=k: self._alege_culoare(k)); self.btn_cul[k] = b_
        self.btn_prev = buton(fa2, "👁  Previzualizare", self._previzualizare, bg=BLEU); self.btn_prev.pack(side="left", padx=(10, 0))
        self.cb_mod.bind("<<ComboboxSelected>>", lambda e: self._arata_culori())
        self._arata_culori()
        rand(5, "Aspect (culori)", fa2, "automat = culoarea fiecărui produs;\npersonalizat = alegi tu culorile")
        # setari avansate: ascunse pana se apasa
        self.av = tk.Frame(f, bg="white"); self.av_vizibil = False
        self.btn_av = tk.Label(f, text="▸ Setări avansate", font=(FONT, 10, "underline"), fg=BLEU, bg="white", cursor="hand2")
        self.btn_av.grid(row=9, column=0, columnspan=3, sticky="w", pady=(10, 2)); self.btn_av.bind("<Button-1>", lambda e: self._comuta_av())
        a = self.av; a.columnconfigure(1, weight=1)
        def rand_av(r, et, w, aj=None):
            tk.Label(a, text=et, font=(FONT, 10, "bold"), fg=TEXT, bg="white").grid(row=r, column=0, sticky="w", pady=5, padx=(0, 12))
            w.grid(row=r, column=1, sticky="w", pady=5)
            if aj: tk.Label(a, text=aj, font=(FONT, 9), fg=GRI, bg="white").grid(row=r, column=2, sticky="w", padx=8)
        self.v["dimensiune"] = tk.StringVar(value=str(cfg.get("dimensiune", 1600)))
        rand_av(0, "Mărime poze site (px)", ttk.Combobox(a, textvariable=self.v["dimensiune"], width=10,
                values=["1200", "1500", "1600", "2000"]), "pătrat; 1600 e bun pentru site, eBay și Campsider")
        self.v["tinta_kb"] = tk.StringVar(value=str(cfg.get("tinta_kb", 300)))
        rand_av(1, "Mărime fișier (KB)", ttk.Combobox(a, textvariable=self.v["tinta_kb"], width=10, values=["200", "300", "500", "800"]),
                "cât de mult se comprimă o poză")
        self.v["lungime_schi_implicita_cm"] = tk.StringVar(value=str(cfg.get("lungime_schi_implicita_cm", 160)))
        rand_av(2, "Lungime schi implicită (cm)", ttk.Spinbox(a, from_=70, to=210, textvariable=self.v["lungime_schi_implicita_cm"], width=8),
                "doar dacă lipsește din catalog")
        PAR = [("Automat", 0), ("1 (calculator slab)", 1), ("2", 2), ("3", 3), ("4", 4)]
        self.PAR = PAR
        self.cb_par = ttk.Combobox(a, state="readonly", width=18, values=[x for x, _ in PAR])
        self.cb_par.current(next((i for i, (_, v) in enumerate(PAR) if v == int(cfg.get("procesari_paralele") or 0)), 0))
        rand_av(3, "Produse procesate deodată", self.cb_par, "mai multe = mai repede, dacă procesorul e bun")
        self.b = {}
        for r, (k, t) in enumerate([("set_fara_banda", "Fă și pozele fără burtieră (FARA_TEXT – eBay, Google Shopping, Campsider)"),
                                    ("set_webp", "Fă și pozele pentru site în format WebP (WEBP – mai mici, site mai rapid)"),
                                    ("verificare_vizuala", "Verificarea finală compară și culorile pozelor procesate cu originalele"),
                                    ("actualizare_automata", "Actualizare automată la pornire (versiunea nouă se instalează singură)"),
                                    ("sterge_sfoara", "Șterge sfoara turcoaz de la clăpari și boots")], start=4):
            self.b[k] = tk.BooleanVar(value=bool(cfg.get(k, True)))
            ttk.Checkbutton(a, text=t, variable=self.b[k]).grid(row=r, column=0, columnspan=3, sticky="w", pady=2)
        z = tk.Frame(a, bg="white"); z.grid(row=20, column=0, columnspan=3, sticky="w", pady=(12, 2))
        buton(z, "↺  Reia tot de la zero…", self._reset, bg=ROSU).pack(side="left")
        tk.Label(z, text="toate produsele se refac la următorul „Procesează”; pozele din PROCESAT rămân până sunt înlocuite",
                 font=(FONT, 9), fg=GRI, bg="white").pack(side="left", padx=8)
        bt = tk.Frame(self, bg="white"); bt.pack(fill="x", padx=20, pady=(0, 18))
        buton(bt, "Salvează", self._salveaza, bg=VERDE).pack(side="right")
        buton(bt, "Anulează", self.destroy, bg=GRI).pack(side="right", padx=8)
        tk.Label(bt, text=f"Setările se păstrează în {M.folder_date()}", font=(FONT, 8), fg=GRI, bg="white").pack(side="left")
        self.modal()

    def _arata_culori(self):
        pers = self.MODURI[self.cb_mod.current()][1] == "personalizat"
        for k, b_ in self.btn_cul.items():
            c = self.cul.get(k) or ""
            if pers:
                b_.pack(side="left", padx=(6, 0), before=self.btn_prev)
                rgb = M._hex(c) or (90, 90, 90)
                lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
                b_.configure(bg=("#" + c.lstrip("#")) if M._hex(c) else "#ECEFF1", fg="white" if lum < 150 and M._hex(c) else TEXT,
                             text=b_.cget("text").split(" ·")[0] + ("" if M._hex(c) else " · alege"))
            else:
                b_.pack_forget()

    def _alege_culoare(self, k):
        c = colorchooser.askcolor(color=("#" + self.cul[k].lstrip("#")) if M._hex(self.cul.get(k)) else None, parent=self,
                                  title="Alege culoarea")
        if c and c[1]: self.cul[k] = c[1]; self._arata_culori()

    def _previzualizare(self):
        """Cum arata burtiera si lupele cu culorile alese, pe o poza deja procesata (sau un exemplu)."""
        vechi = {k: M.CFG.get(k) for k in ("culori_mod", "culoare_banda", "culoare_rame", "culoare_text")}
        try:
            M.CFG.update(culori_mod=self.MODURI[self.cb_mod.current()][1], **self.cul)
            baza = None; ies = M.folder_rezultate(dict(self.cfg, folder_poze=self.v["folder_poze"].get().strip(),
                                                       folder_rezultate=self.v["folder_rezultate"].get().strip()))
            ft = os.path.join(ies, M.FOLDER_SITE_FT) if ies else ""
            for d, _, fis in os.walk(ft) if ft and os.path.isdir(ft) else []:
                jp = sorted(x for x in fis if x.lower().endswith(".jpg"))
                if jp: baza = os.path.join(d, jp[0]); break
            if baza:
                im = Image.open(baza).convert("RGB").resize((M.S, M.S), Image.LANCZOS); sku = os.path.basename(os.path.dirname(baza))
            else:
                from PIL import ImageDraw
                im = Image.new("RGB", (M.S, M.S), "white"); sku = "25C52-27"
                ImageDraw.Draw(im).rounded_rectangle((M.S * .3, M.S * .12, M.S * .62, M.S * .8), radius=60, fill=(30, 80, 190))
            a = np.asarray(im); mk = ((a.min(2) < 235)).astype(np.uint8) * 255
            o = im.convert("RGBA"); o.putalpha(Image.fromarray(mk)); col = M.culoare_dominanta(o)
            c = im.copy(); w_, h_ = int(M.S * .26), int(M.S * .2)
            M._lupa(c, im.crop((int(M.S * .35), int(M.S * .35), int(M.S * .65), int(M.S * .58))).resize((w_, h_)),
                    M.S - M.M - w_, M.M, w_, h_, M.culoare_rame(col))
            M._linie(c, (int(M.S * .5), int(M.S * .46)), (M.S - M.M - w_, M.M + h_ // 2), M.culoare_rame(col))
            M.deseneaza_banda(c, "Exemplu · Marcă Model · 27 Mondo", M.cod_scurt(sku), col)
            d = tk.Toplevel(self); d.title("Previzualizare"); d.configure(bg="white"); d.transient(self)
            ph = ImageTk.PhotoImage(c.resize((620, 620), Image.LANCZOS)); d._ph = ph
            tk.Label(d, image=ph, bg="white").pack(padx=14, pady=(14, 6))
            tk.Label(d, text=("Exemplu pe " + os.path.basename(baza)) if baza else "Exemplu (încă nu ai poze procesate)",
                     font=(FONT, 9), fg=GRI, bg="white").pack(pady=(0, 12))
        except Exception as e:
            log.error(traceback.format_exc()); messagebox.showerror("SkiFoto", f"Previzualizarea nu a mers:\n{e}", parent=self)
        finally:
            M.CFG.update(vechi)

    def _comuta_av(self):
        self.av_vizibil = not self.av_vizibil
        if self.av_vizibil: self.av.grid(row=10, column=0, columnspan=3, sticky="we"); self.btn_av.configure(text="▾ Setări avansate")
        else: self.av.grid_remove(); self.btn_av.configure(text="▸ Setări avansate")

    def _adauga_sursa(self):
        d = filedialog.askdirectory(parent=self, title="Alege un folder cu poze (ex. din Google Drive)")
        if not d: return
        d = os.path.normpath(d)
        if os.path.normpath(self.v["folder_poze"].get().strip() or "-") == d:
            messagebox.showinfo("SkiFoto", "Acesta e chiar folderul de lucru.", parent=self); return
        if d not in self.lb_surse.get(0, "end"): self.lb_surse.insert("end", d)

    def _sterge_sursa(self):
        for i in reversed(self.lb_surse.curselection()): self.lb_surse.delete(i)

    def _catalog(self):
        c = filedialog.askopenfilename(parent=self, filetypes=[("Catalog", "*.xlsx *.xls *.csv"), ("Toate", "*.*")])
        if not c: return
        try:
            n, _ = M.importa_catalog(c)
            inf = M.info_catalog()
            self.lbl_cat.configure(text=f"{inf['produse']} produse, încărcat {inf['importat']}" if inf else f"{n} produse")
            messagebox.showinfo("SkiFoto", f"Catalog încărcat: {n} produse.", parent=self)
        except Exception as e:
            log.error(traceback.format_exc()); messagebox.showerror("SkiFoto", f"Nu am putut citi catalogul:\n{e}", parent=self)

    def _reset(self):
        if not messagebox.askyesno("SkiFoto", "Reiau totul de la zero?\n\n• lista „De aprobat” se golește (pozele generate și neaprobate se șterg)\n"
                                   "• toate produsele se refac la următorul „Procesează”\n\nPozele din PROCESAT rămân până sunt înlocuite. Pozele tale originale nu sunt atinse.", parent=self):
            return
        try:
            M.reia_de_la_zero(M.folder_rezultate(self.cfg))
            messagebox.showinfo("SkiFoto", "Gata. Programul pornește de la zero.", parent=self)
        except Exception as e:
            log.error(traceback.format_exc()); messagebox.showerror("SkiFoto", f"Nu am putut: {e}", parent=self)

    def _alege(self, k):
        d = filedialog.askdirectory(parent=self, initialdir=self.v[k].get() or os.path.expanduser("~"))
        if d: self.v[k].set(os.path.normpath(d))

    def _salveaza(self):
        fp = self.v["folder_poze"].get().strip()
        if not fp or not os.path.isdir(fp):
            messagebox.showerror("SkiFoto", "Folderul cu poze nu există.", parent=self); return
        try:
            dim = int(self.v["dimensiune"].get()); kb = int(self.v["tinta_kb"].get())
            lng = int(float(self.v["lungime_schi_implicita_cm"].get()))
            assert 300 <= dim <= 4000 and 50 <= kb <= 5000 and 60 <= lng <= 220
        except Exception:
            messagebox.showerror("SkiFoto", "Verifică valorile: mărime 300–4000 px, fișier 50–5000 KB, lungime 60–220.", parent=self); return
        self.cfg.update(folder_poze=os.path.normpath(fp), folder_rezultate=os.path.normpath(self.v["folder_rezultate"].get().strip()) if self.v["folder_rezultate"].get().strip() else "",
                        dimensiune=dim, tinta_kb=kb, lungime_schi_implicita_cm=lng,
                        claritate=self.CLAR[self.cb_clar.current()][1], aprobare=self.APR[self.cb_apr.current()][1],
                        verificare_inainte=self.APR[self.cb_apr.current()][1] != "niciuna",
                        stil_culori=M.NUME_STILURI[self.cb_stil.current()][1],
                        culori_mod=self.MODURI[self.cb_mod.current()][1], **self.cul,
                        procesari_paralele=self.PAR[self.cb_par.current()][1],
                        surse_poze=list(self.lb_surse.get(0, "end")),
                        folder_catalog=os.path.normpath(self.v["folder_catalog"].get().strip()) if self.v["folder_catalog"].get().strip() else "",
                        **{k: v.get() for k, v in self.b.items()})
        self.destroy(); self.la_salvare()

class DialogDate(Dialog):
    """Completare / corectare marcă, model, dimensiune, flex direct în program."""
    def __init__(self, parinte, skus, probleme, la_salvare=None):
        super().__init__(parinte, "Completează datele produselor", 1120, 600); self.la_salvare = la_salvare
        tk.Label(self, text="Datele de aici se folosesc doar în SkiFoto. Corectează-le și în MASTER, ca să fie la fel peste tot.",
                 font=(FONT, 10), fg=PORTOCALIU, bg="white").pack(anchor="w", padx=16, pady=(12, 6))
        d = Derulant(self, bg="white"); d.pack(fill="both", expand=True, padx=16)
        g = d.interior; cat = M.incarca_catalog(); self.campuri = {}
        for c, t in enumerate(["SKU", "Problemă", "Marcă", "Model", "Dimensiune (ex. 170 cm / 26.5 Mondo)", "Flex"]):
            tk.Label(g, text=t, font=(FONT, 9, "bold"), fg="white", bg=BLEU, padx=6, pady=4, anchor="w").grid(row=0, column=c, sticky="we")
            g.columnconfigure(c, weight=1 if c in (1, 3) else 0)
        for i, sku in enumerate(skus, 1):
            r = cat.get(sku, {}); bg = RAND1 if i % 2 else RAND2
            tk.Label(g, text=sku, font=(FONT, 10, "bold"), fg=TEXT, bg=bg, padx=6).grid(row=i, column=0, sticky="nswe")
            tk.Label(g, text="; ".join(probleme.get(sku, [])), font=(FONT, 9), fg=PORTOCALIU, bg=bg, wraplength=240,
                     justify="left", anchor="w", padx=6).grid(row=i, column=1, sticky="nswe")
            vs = {}
            for c, (k, w) in enumerate([("marca", 13), ("model", 22), ("dimensiune", 14), ("flex", 6)], start=2):
                vs[k] = tk.StringVar(value=r.get(k, "")); ttk.Entry(g, textvariable=vs[k], width=w).grid(row=i, column=c, sticky="we", padx=2, pady=2)
            self.campuri[sku] = (vs, {k: r.get(k, "") for k in vs})
        bt = tk.Frame(self, bg="white"); bt.pack(fill="x", padx=16, pady=12)
        buton(bt, "Salvează", self._salveaza, bg=VERDE).pack(side="right")
        buton(bt, "Anulează", self.destroy, bg=GRI).pack(side="right", padx=8)
        self.modal()

    def _salveaza(self):
        n = 0
        for sku, (vs, vechi) in self.campuri.items():
            nou = {k: v.get().strip() for k, v in vs.items()}
            if nou != vechi and any(nou.values()):
                M.salveaza_corectura(sku, nou); n += 1
        self.destroy()
        messagebox.showinfo("SkiFoto", f"Am salvat {n} corecturi.")
        if self.la_salvare: self.la_salvare()

class DialogProblemeCatalog(Dialog):
    def __init__(self, parinte, n, probleme):
        super().__init__(parinte, "Catalog încărcat", 760, 460)
        tk.Label(self, text=f"Catalog încărcat: {n} produse", font=(FONT, 13, "bold"), fg=VERDE, bg="white").pack(anchor="w", padx=16, pady=(14, 2))
        tk.Label(self, text=f"Am găsit {len(probleme)} date suspecte. Corectează-le în MASTER (și reîncarcă) sau direct aici.",
                 font=(FONT, 10), fg=TEXT, bg="white").pack(anchor="w", padx=16, pady=(0, 8))
        fr, t = arbore(self, ("SKU", "Problemă"), (110, 600), 10); fr.pack(fill="both", expand=True, padx=16)
        for i, (s, p) in enumerate(probleme): t.insert("", "end", values=(s, p), tags=("r1" if i % 2 else "r2",))
        bt = tk.Frame(self, bg="white"); bt.pack(fill="x", padx=16, pady=12)
        pr = {}
        for s, p in probleme: pr.setdefault(s, []).append(p)
        buton(bt, "✎  Corectează aici", lambda: (self.destroy(), DialogDate(parinte, list(pr), pr)), bg=PORTOCALIU).pack(side="left")
        buton(bt, "Închide", self.destroy, bg=GRI).pack(side="right")
        self.modal()

class DialogRefa(Dialog):
    def __init__(self, parinte, sku, grup, info, porneste):
        super().__init__(parinte, f"Refă {sku}"); self.porneste = porneste; self.sku = sku
        cat_ = M.categorie(sku); opt = info.get("optiuni") or {}; self.cat = cat_
        tk.Label(self, text=f"Refă {sku} — {M.NUME_CATEGORII.get(cat_, '')}", font=(FONT, 13, "bold"), fg=BLEU_INCHIS,
                 bg="white").pack(anchor="w", padx=20, pady=(16, 4))
        tk.Label(self, text="Schimbă ce nu a ieșit bine; restul rămâne la fel.", font=(FONT, 10), fg=GRI, bg="white").pack(anchor="w", padx=20)
        f = tk.Frame(self, bg="white"); f.pack(fill="both", padx=20, pady=12)
        self.text = tk.StringVar(value=info.get("text") or "")
        tk.Label(f, text="Text bandă", font=(FONT, 10, "bold"), fg=TEXT, bg="white").grid(row=0, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.text, width=58).grid(row=0, column=1, sticky="we", pady=4)
        r = 1
        if cat_ == "schiuri":
            cat = M.incarca_catalog().get(sku, {}); v, _ = M.parse_dimensiune(cat.get("dimensiune"))
            self.lungime = tk.StringVar(value=str(opt.get("lungime") or (f"{v:g}" if v else "")))
            tk.Label(f, text="Lungime schiuri (cm)", font=(FONT, 10, "bold"), fg=TEXT, bg="white").grid(row=r, column=0, sticky="w")
            ttk.Entry(f, textvariable=self.lungime, width=10).grid(row=r, column=1, sticky="w", pady=4); r += 1
            tk.Label(f, text="Lungimea decide unde se taie vârful, legăturile și coada.", font=(FONT, 9), fg=GRI,
                     bg="white").grid(row=r, column=1, sticky="w"); r += 1
        if cat_ in ("clapari", "boots"):
            self.dreapta = tk.BooleanVar(value=bool(opt.get("varf_dreapta")))
            self.invers = tk.BooleanVar(value=bool(opt.get("inverseaza_fata_spate")))
            ttk.Checkbutton(f, text="Poza laterală are vârful spre dreapta (mută lupele pe partea corectă)",
                            variable=self.dreapta).grid(row=r, column=0, columnspan=2, sticky="w", pady=3); r += 1
            ttk.Checkbutton(f, text="Am inversat poza din față cu cea din spate",
                            variable=self.invers).grid(row=r, column=0, columnspan=2, sticky="w", pady=3); r += 1
        if cat_ == "placi":
            disp = sorted(grup["poze"]); nume = lambda i: os.path.basename(grup["poze"][i])
            rl = dict(M.PLACI_ROLURI)
            if grup.get("auto") or M.stil_crm(sku):          # ce a ales programul singur
                pz, rr, _ = M.poze_pentru_procesare(sku, "placi", grup); inv = {v: k for k, v in grup["poze"].items()}
                rl = {rol: inv.get(pz.get(i), -1) for rol, i in rr.items()}
            rl.update(opt.get("roluri") or {}); self.roluri = {}
            for rol, et in [("intreaga", "Placa întreagă"), ("nose", "Nose + legătura din față"), ("legaturi", "Legăturile"), ("talpa", "Talpa")]:
                tk.Label(f, text=et, font=(FONT, 10, "bold"), fg=TEXT, bg="white").grid(row=r, column=0, sticky="w")
                cb = ttk.Combobox(f, state="readonly", width=16, values=[nume(i) for i in disp])
                if rl[rol] in disp: cb.current(disp.index(rl[rol]))
                cb.grid(row=r, column=1, sticky="w", pady=3); self.roluri[rol] = (cb, disp); r += 1
        self.salv = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Păstrează textul / lungimea și pentru data viitoare (corectură în catalogul SkiFoto)",
                        variable=self.salv).grid(row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))
        bt = tk.Frame(self, bg="white"); bt.pack(fill="x", padx=20, pady=(4, 18))
        buton(bt, "↻  Refă acum", self._ok, bg=PORTOCALIU).pack(side="right")
        buton(bt, "Anulează", self.destroy, bg=GRI).pack(side="right", padx=8)
        self.info_text = info.get("text") or ""
        self.modal()

    def _ok(self):
        o = {}
        if self.text.get().strip() and self.text.get().strip() != self.info_text: o["text"] = self.text.get().strip()
        if self.cat == "schiuri" and self.lungime.get().strip():
            try:
                L = float(self.lungime.get().replace(",", ".")); assert 60 <= L <= 220; o["lungime"] = L
            except Exception:
                messagebox.showerror("SkiFoto", "Lungimea trebuie să fie între 60 și 220 cm.", parent=self); return
        if self.cat in ("clapari", "boots"):
            if self.dreapta.get(): o["varf_dreapta"] = True
            if self.invers.get(): o["inverseaza_fata_spate"] = True
        if self.cat == "placi":
            rl = {rol: disp[cb.current()] for rol, (cb, disp) in self.roluri.items() if cb.current() >= 0}
            if len(set(rl.values())) < len(rl):
                messagebox.showerror("SkiFoto", "Fiecare rol trebuie să aibă altă poză.", parent=self); return
            o["roluri"] = rl
        if self.salv.get():
            cor = {}
            if self.cat == "schiuri" and "lungime" in o: cor["dimensiune"] = f"{o['lungime']:g} cm"
            if cor: M.salveaza_corectura(self.sku, cor)
        self.destroy(); self.porneste(o)

# ============================================================ NOTIFICARE WINDOWS
def notifica(titlu_, text):
    if MAC:
        try:
            esc = lambda t: t.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(["osascript", "-e", f'display notification "{esc(text)}" with title "{esc(titlu_)}"'])
        except Exception as e:
            log.info("Notificare: %s", e)
        return
    if os.name != "nt": return
    try:
        from winotify import Notification
        ico = os.path.join(M.folder_program(), "skifoto.ico")
        Notification(app_id="SkiFoto", title=titlu_, msg=text, icon=ico if os.path.exists(ico) else "").show()
    except Exception as e:
        log.info("Notificare: %s", e)

# ============================================================ PORNIRE
def autotest(cale_rezultat):
    """SkiFoto.exe --autotest <fisier>: verifica fara fereastra ca modelul AI si bibliotecile merg."""
    linii = []
    try:
        import numpy as np, openpyxl, cv2
        linii.append(f"versiune {VERSIUNE}, model {M.cale_model()}")
        im = Image.new("RGB", (800, 600), "white"); d = __import__("PIL.ImageDraw", fromlist=["x"]).Draw(im)
        d.rectangle((250, 150, 550, 450), fill=(200, 30, 30))
        m = M.masca_ai(im)
        linii.append(f"masca: {int((m > 0).sum())} px produs")
        assert (m > 0).sum() > 10000, "modelul nu a gasit obiectul de test"
        linii.append(f"HEIC: {M.HEIC}, marire AI: {M.cale_model_marire()}")
        assert M.HEIC, "lipseste suportul pentru poze .heic"
        assert M.cale_model_marire(), "lipseste modelul de marire AI"
        mic = M.mareste_ai(Image.new("RGB", (60, 40), (200, 30, 30)))
        assert mic.size == (120, 80), "marirea AI nu merge"
        linii.append("banda: " + M.text_banda("clapari", {"marca": "Nordica", "model": "NXT N2", "dimensiune": "28 Mondo", "flex": "100"}, "26CA5")[0])
        linii += M.test_complet()            # 4 produse de test, de la poze pana la verificarea finala
        linii.append("OK"); cod = 0
    except Exception:
        linii.append(traceback.format_exc()); cod = 1
    with open(cale_rezultat, "w", encoding="utf-8") as f: f.write("\n".join(linii))
    return cod

def main():
    if "--autotest" in sys.argv:
        i = sys.argv.index("--autotest")
        sys.exit(autotest(sys.argv[i + 1] if len(sys.argv) > i + 1 else os.path.join(M.folder_date(), "autotest.txt")))
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SkiDiscounts.SkiFoto")
        except Exception:
            pass
    root = TkinterDnD.Tk() if DND else tk.Tk()
    App(root)
    root.mainloop()

if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.error(traceback.format_exc()); raise
