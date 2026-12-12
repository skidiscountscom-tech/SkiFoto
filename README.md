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

## Noutăți în 2.2.6

**Siguranță și ordine**
- **Verificarea finală**, automată după fiecare procesare și oricând din butonul **🔍 Verifică tot**. Compară folderul cu poze cu PROCESAT, produs cu produs: poze lipsă, numărul și ordinea pozelor, fișiere stricate, mărimea de pe burtieră față de cod, aceleași poze la produse diferite și pozele procesate față de originale (după culori).
  - **probleme grave** → produsul iese din PROCESAT și așteaptă la „De aprobat”;
  - **probleme mărunte** → rămâne în PROCESAT și se reface singur la următorul „Procesează”;
  - **orfanii** (produse care nu mai există în folderul cu poze) și fișierele străine → `_DE_STERS` (nu se șterge nimic).
  - Rezultatul e în raportul HTML și în `VERIFICARE_<data>.xlsx`.
- **Evidența procesărilor**: programul ține minte din ce poze originale a făcut fiecare produs. Știe exact ce e de procesat; raportul de dinainte arată **de ce** se procesează fiecare produs.
- **🔁 Reia doar erorile**: procesează doar produsele care au căzut data trecută.
- **Protecție la „Rezultate”**: dacă alegi chiar folderul PROCESAT, programul folosește folderul de deasupra și te anunță.
- **Blocare**: Mac-ul și PC-ul nu pot procesa deodată aceleași foldere.
- Reparată eroarea „No such file … .tmp” la procesarea în paralel cu aprobare automată.

**Poze**
- **Boots cu colaj V1**, ca la clăpari: partea de sus cu rotița BOA, panoul lateral, vârful, călcâiul.
- **Lupă pe mărime** la clăpari și boots, unde o găsește (la boots: mărimea tipărită pe botoș, din poza din spate).
- **Ordinea nouă** la clăpari și boots: laterală, colaj, față, spate. Clăparii și boots-urile procesate înainte se refac automat o dată.
- **Doar 3 seturi**: SITE, FARA_TEXT (eBay, Google Shopping, Campsider), WEBP. Folderele vechi GOOGLE, INSTAGRAM, TIKTOK se mută în `_DE_STERS`.
- **Setări → Aspect (culori)**: automat după produs (implicit) sau personalizat (burtieră, lupe și linii, text), cu **Previzualizare**.
- Mai puține alarme false: codurile de bare ale producătorului sunt ignorate; „pare de la alt produs”, pozele duble (a doua se sare) și lipsa pozei cu legăturile sunt doar note în raport.

**Viteză și comoditate**
- Nucleele procesorului sunt împărțite corect între produsele procesate deodată.
- Pe Mac: calculatorul nu adoarme și programul nu e frânat cât timp procesează (chiar cu ecranul stins).
- Timp rămas și ora estimată de terminare pe ecranul de progres; timpul pe produs în raport.
- **Actualizare automată la pornire** (se poate opri din Setări → avansate).
- Test complet pe GitHub înainte de fiecare versiune: dacă 4 produse de test nu ies corect, versiunea nu se publică.

## Noutăți în 2.2.5

- **Poze identice la mai multe mărimi** (ex. 25B1-24 … 25B1-30, cu aceleași poze): decupajul cu AI se face o singură dată și se refolosește; fiecare mărime primește totuși pozele ei în PROCESAT, cu mărimea ei pe burtieră. Produsele următoare se fac de aproape 2 ori mai repede.
- **Mărimea din cod**: când produsul nu e în catalog sau nu are mărimea completată, burtiera ia mărimea din cod (25B1-265 → 26,5; 25C52-245 → 24,5 Mondo; S99-156 → 156 cm).
- **Catalog automat** (Setări → „Catalog automat”): alegi folderul unde pui exporturile din MASTER (ex. EXPORTURI_2026 din Google Drive pentru desktop). Exportul nou (.xlsx / .csv) se încarcă singur la pornire și înainte de fiecare „Procesează”.

## Noutăți în 2.2.4

- **Folderul cu poze e doar citit.** Programul nu mai mută, nu mai copiază și nu mai șterge nimic în folderul cu pozele originale (ex. pozele CRM). Folderul `_GATA` din 2.2.2–2.2.3 nu mai există: la prima pornire, tot ce fusese mutat acolo se pune înapoi la locul lui, iar pozele înlocuite cu cele dintr-o sursă (`_GATA/_INLOCUITE`) revin în folderul produsului.
- **Ce e gata se vede în `PROCESAT/SITE`**: un produs cu poze acolo nu se mai reface, decât dacă pozele originale s-au schimbat între timp. „Reia tot de la zero” face ca toate să se refacă.
- **Alte surse de poze – regula nouă**: pozele din folderul principal au prioritate când sunt cel puțin 3. Altfel se folosește prima sursă cu cel puțin 3 poze (sau, dacă nicio sursă nu are 3, setul cel mai mare, fără amestec). Pozele din surse se citesc direct de acolo. Codul vechi fără mărime (`25B5`) se potrivește cu toate mărimile noi (`25B5-27`, `25B5-28`), iar folderele goale de produs sunt recunoscute. Produsele făcute din surse trec prin „De aprobat”.
- **Ce trebuie fotografiat** arată doar produsele care nu au poze nicăieri (nici în folderul principal, nici în surse).
- **Reparații**: produse căzute cu „No such file … .tmp” când reveneai la prima pagină în timpul procesării; eroare rară a AI-ului de decupare pe Mac; verificarea de versiune nouă pe Mac (certificate SSL); mesaj clar când catalogul nu e un .xlsx adevărat.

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
