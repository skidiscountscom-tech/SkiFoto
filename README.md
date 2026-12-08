# SkiFoto

Program Windows care face automat pozele de produs pentru SkiDiscounts (schiuri, clăpari, plăci snowboard, boots).

**Descărcare:** tab-ul **Releases** (dreapta) → ultima versiune → `SkiFoto_Setup.exe`.

## Versiune nouă
1. Modifici fișierele (sau le încarci pe cele noi primite).
2. **Releases → Draft a new release** → la *tag* scrii versiunea nouă, ex. `v2.0.1` → **Publish release**.
3. În ~10 minute, GitHub construiește singur `SkiFoto_Setup.exe` și îl atașează la release.
4. Programele instalate văd versiunea nouă la pornire și se actualizează cu un click.

## Fișiere
| Fișier | Ce este |
|---|---|
| `skifoto_app.py` | fereastra programului |
| `skifoto_motor.py` | procesarea pozelor (decupare, colaje, lupe, bandă) |
| `SkiFoto.spec` | rețeta pentru `SkiFoto.exe` (PyInstaller) |
| `installer.iss` | rețeta pentru `SkiFoto_Setup.exe` (Inno Setup) |
| `.github/workflows/construieste.yml` | construirea automată pe GitHub |
| `CONSTRUIESTE_LOCAL.bat` | construire pe PC-ul propriu (alternativă) |

Modelul AI de decupare (`isnet-general-use`, 180 MB) se descarcă automat la construire și rulează local, fără internet.

## Noutăți în 2.1

- **SkiFoto pentru Mac** (Intel, macOS Monterey 12 sau mai nou): la fiecare Release se construiește și `SkiFoto.dmg`.
  Instalare: deschide `SkiFoto.dmg`, trage **SkiFoto** în **Applications**. Prima pornire: click-dreapta pe SkiFoto → **Deschide** → **Deschide**.
  Setările stau în `~/Library/Application Support/SkiFoto` (acolo e și `skifoto.log`).
- **Produse vechi (CRM)**: încarcă `Produse CRM - poze.xlsx` din „Încarcă catalog”. Se adaugă pe lângă MASTER, nu îl înlocuiește.
  - Pozele: câte un folder pe produs, ex. `S99-156/S99-156-1.jpg`, `-2`, `-3`.
  - Pe bandă apare codul produsului (`S99`), fișierele rezultate păstrează codul complet (`S99-156.jpg`, `S99-156.1.jpg`…).
  - Categoria se ia din coloana „Categorie”. Se sar automat: stoc 0, bețe, căști, mănuși, ciorapi, rachete.
  - Schiuri: programul alege singur poza cu perechea întreagă. Clăpari/boots: -1 lateral, -2 față, -3 spate. Snowboard: -3 placa întreagă, -1 nose, -2 legături.

## Noutăți în 2.2.3

- **Alte surse de poze** (Setări): unul sau mai multe foldere (ex. Google Drive pentru desktop, sezoane vechi). Dacă un produs are sub 3 poze în folderul de lucru, programul caută codul în surse, în ordine. Prima sursă care are cel puțin 3 poze dă tot setul (aceeași mărime și rezoluție); pozele vechi ale produsului se mută în `_GATA/_INLOCUITE/<cod>`. Dacă nicio sursă nu are 3 poze, produsul se procesează cu ce are. Sursele sunt doar citite, nu se modifică nimic în ele. Totul apare în raportul de dinainte de procesare.

## Noutăți în 2.2.2

- **Mai simplu**: meniul are 4 butoane – Procesează, De aprobat, Rezultate, Setări.
- **Fără istoric**: programul procesează tot ce găsește în folderul de lucru. După aprobare, folderul cu pozele originale se mută singur în `<folder poze>/_GATA`. În folderul de lucru rămân doar produsele neterminate. Ca să refaci un produs, îl muți înapoi din `_GATA`.
- **Raport înainte de procesare**: la „Procesează” programul verifică folderele și catalogul (coduri lipsă din catalog, date lipsă, categorie diferită de cod, coduri dublate, poze lipsă / neclare / duplicate, nume greșite, produse deja procesate, catalog vechi) și pornește doar după „Continuă”. Raportul se poate salva în Excel.
- **Stoc 0**: și produsele cu stoc 0 se procesează.
- **Ce trebuie fotografiat**: pe prima pagină, lista produselor cu stoc care nu au poze (caută și în `_GATA`), cu salvare în Excel.
- **Lista pentru site** se face automat: `PROCESAT/PENTRU_SITE_<data>.xlsx` cu produsele aprobate în ziua respectivă.
- **Catalogul** se încarcă din Setări sau trăgând fișierul în fereastră. **„Reia tot de la zero”** e în Setări → avansate.

## Noutăți în 2.2.1

- **Un singur folder `PROCESAT`**, cu subfoldere (rezultatele din 2.2.0 se mută singure la prima pornire):
  - `PROCESAT/SITE/` — pozele cu burtieră, pentru site și Google Drive;
  - `PROCESAT/FARA_TEXT/` — aceleași, fără burtieră (eBay, Campsider);
  - `PROCESAT/GOOGLE/` — prima poză, curată (Google Shopping);
  - `PROCESAT/WEBP/` — pozele pentru site în format WebP;
  - `PROCESAT/INSTAGRAM/`, `PROCESAT/TIKTOK/` — cu textul din Setări (implicit `SCHIURIDEVANZARE.RO`).
- **Clăpari**: colaj nou (claparul mare în stânga, 5 lupe în dreapta, fără texte): manșetă, catarame, vârf și călcâi talpă, eticheta cu mărimea (245 / 288 mm) luată din poza din spate. Burtieră și pe față și spate, clăparii la aceeași mărime. Vârful în dreapta e recunoscut singur; clăparii înclinați se îndreaptă.
- **Schiuri / plăci**: vârfurile nu se mai suprapun, poza cu talpa în colaj, fața și talpa la aceeași mărime, plăcile colorate nu mai sunt tăiate.
- **Culori**: stilul „Luminos + viu” (se poate schimba din Setări), albul corectat după fundal, aceeași lumină pe toate pozele unui clapar.
- **Decupare mai curată**: obiectele străine mici dispar, golurile mici se umplu, marginea albă din jurul produsului se curăță. Produsul tăiat de marginea pozei se lipește de margine (doar notă în raport).
- **Verificări**: codul de bare de pe eticheta din DEPOZIT trebuie să fie al folderului; o poză care nu seamănă cu celelalte (clăpari, boots) e semnalată.
- **Mai repede**: mai multe produse deodată (Setări → avansate); dacă programul se oprește la mijloc, reia de unde a rămas.

## Noutăți în 2.2

- **Rezultatele stau lângă folderul cu poze**, cu numele ca în Drive (`S99-156-1.jpg`, `-2`, `-3`…):
  - `PROCESAT/` — pozele pentru site (1600 px, ~300 KB, cu claritate și culori corectate). Conține și produsele sărite (stoc 0, bețe, căști…) cu pozele originale, ca să poată înlocui oricând folderul din Drive.
  - `PROCESAT_FARA_TEXT/` — aceleași, fără bandă (eBay, Campsider).
  - `SOCIAL/INSTAGRAM/` (1080×1350) și `SOCIAL/TIKTOK/` (1080×1920).
  - `PENTRU_SITE_NOI.xlsx` — produsele cu poze noi de urcat pe site; butonul „Pentru site” → „Am predat lista” le arhivează cu data zilei.
- **Numele pozelor nu mai contează**: folderul produsului are codul (ex. `S99-156`, `26SA194`), pozele pot avea orice nume. Programul alege singur perechea întreagă (schiuri), poza laterală cu eticheta (clăpari / boots) și placa întreagă (snowboard).
- **Poze .heic** de pe iPhone.
- **Avertizări** pentru poze neclare, prea întunecate sau duplicate: produsul așteaptă aprobarea ta.
- **Aprobare din tastatură**: Enter = aprobă, Delete = șterge, R = refă, ↑ ↓ = alt produs. Produsele fără ⚠ intră direct în PROCESAT (se poate schimba din Setări).
- **Produse fără poze**: lista vine direct din catalog, se poate salva în Excel.
- **Raportează o problemă**: copiază detaliile (versiune, setări, jurnal) ca să le lipești pe WhatsApp.
- Pozele mici (sub 1000 px) se măresc cu AI (Real-ESRGAN, `ai/realesr-general-x4v3.onnx`).
