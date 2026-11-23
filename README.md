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
