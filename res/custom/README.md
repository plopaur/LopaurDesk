# Eigener QuickSupport-Client (Windows)

Der Workflow `.github/workflows/custom-windows.yml` baut pro Kunde eine einzelne,
portable exe:

- kein Installieren (`disable-installation`), der Kunde startet sie bei Bedarf
- nur eingehende Verbindungen (`conn-type: incoming`)
- eigener Name, eigene Firma, eigenes Icon, eigener ID-/Relay-Server
- kein Update-Check gegen RustDesk

Der Quellcode im Repo bleibt unverändert. Alles wird beim Build gepatcht
(`patch.py`), damit Upstream-Merges einfach bleiben. Passt ein Patch nach einem
Upstream-Update nicht mehr, bricht der Build mit einer klaren Meldung ab.

## Einmalig einrichten

### 1. Signierschlüssel für die Kunden-Konfiguration

RustDesk liest Einstellungen wie „nur eingehend“ aus einer `custom.txt` neben der
exe. Sie muss signiert sein. Der Build tauscht den Prüfschlüssel von RustDesk gegen
deinen eigenen aus. Der private Schlüssel bleibt lokal, er kommt nie nach GitHub.

```bash
pip install cryptography
python3 res/custom/client_config.py keygen ~/lopaurdesk-config.key
```

Die Ausgabe ist der öffentliche Schlüssel. Den privaten Schlüssel
(`~/lopaurdesk-config.key`) im Passwortmanager sichern. Geht er verloren, musst du
einen neuen erzeugen und alle Clients neu bauen.

### 2. Repository-Variablen

GitHub → Settings → Secrets and variables → Actions → **Variables**:

| Variable | Beispiel | Zweck |
|---|---|---|
| `CUSTOM_APP_NAME` | `LopaurDesk` | App- und exe-Name: Buchstaben, Ziffern, `-`, `_`, nicht `RustDesk` |
| `CUSTOM_COMPANY` | `Lopaur IT` | Firma in den Dateieigenschaften |
| `CUSTOM_CONFIG_PUBLIC_KEY` | Ausgabe von `keygen` | Prüfschlüssel für `custom.txt` |

### 3. Icon und Logo (optional)

Dateien unter `res/custom/branding/` ablegen, alle sind optional:

- `icon.ico`: Programm-, Tray- und Fenstersymbol (mehrere Größen bis 256×256)
- `icon.png`: Symbol in der Oberfläche
- `logo.png`, `logo_light.png`, `logo_dark.png`: Logo oben im Hauptfenster, höchstens 300×60

## Pro Kunde

### 1. Konfiguration signieren

```bash
mkdir -p res/custom/customers
cp res/custom/quicksupport.example.json res/custom/customers/kunde-a.json
# bei Bedarf anpassen, dann:
python3 res/custom/client_config.py sign ~/lopaurdesk-config.key res/custom/customers/kunde-a.json
```

`res/custom/customers/` und `*.key` sind per `.gitignore` ausgeschlossen. Die
Ausgabe von `sign` ist der Inhalt der `custom.txt`.

Zum Prüfen:

```bash
python3 res/custom/client_config.py verify --quicksupport <public-key> < custom.txt
```

Die Werte in `quicksupport.example.json` bedeuten:

- `conn-type: incoming`: nur eingehende Verbindungen
- `disable-installation`, `disable-settings`, `disable-ab`, `disable-account`: Installieren, Einstellungen, Adressbuch und Login sind ausgeblendet
- `verification-method: use-temporary-password`: nur das angezeigte Einmal-Passwort gilt
- `enable-webrtc: N`: keine WebRTC-Verbindungen, also auch keine Anfragen an die öffentlichen STUN-Server (Cloudflare, Google u. a.)
- `hide-powered-by-me: Y`: blendet den „Powered by RustDesk“-Link aus

Weitere Schlüssel: https://rustdesk.com/docs/en/self-host/client-configuration/advanced-settings/

### 2. Environment anlegen

GitHub → Settings → **Environments** → New environment, z. B. `kunde-a`. Dort als
**Environment secrets**:

| Secret | Pflicht | Inhalt |
|---|---|---|
| `RENDEZVOUS_SERVER` | ja | ID-Server, z. B. `rd.example.com` oder `rd.example.com:21116` |
| `RS_PUB_KEY` | ja | Public Key des Servers (`id_ed25519.pub` von hbbs) |
| `API_SERVER` | nein | z. B. `https://rd.example.com`; leer, wenn du keinen API-Server betreibst |
| `CUSTOM_CLIENT_CONFIG` | ja | Ausgabe von `client_config.py sign` |

Gelten Server und Key für alle Kunden, kannst du sie auch einmal als
Repository-Secrets anlegen. Environment-Secrets überschreiben sie.

### 3. Bauen

Actions → „Custom QuickSupport client (Windows)“ → Run workflow → Environment
wählen. Der erste Lauf dauert lange (vcpkg baut ffmpeg u. a.), danach greift der
Cache. Ergebnis: das Artefakt `<App>-QuickSupport-<kunde>-<version>-unsigned` mit
`<App>-QuickSupport.exe`.

## Verhalten beim Kunden

- `<App>-QuickSupport.exe` startet ohne Adminrechte. Die exe entpackt sich in einen
  eigenen Ordner, eine Installation findet nicht statt.
- Endet der Dateiname auf **`-qs.exe`** (z. B. `LopaurDesk-qs.exe`), startet der
  Client im Quick-Support-Modus. Er fragt beim Start per UAC nach Adminrechten,
  danach kannst du auch UAC-Dialoge und Admin-Fenster bedienen. Das schaltet nur
  der Dateiname um, ein neuer Build ist nicht nötig.

## Grenzen

- **Unsigniert:** SmartScreen und Virenscanner werden warnen, bis ein
  Code-Signing-Schritt eingebaut ist.
- **Öffentliches Repo:** Workflow-Artefakte kann jeder angemeldete GitHub-Nutzer
  herunterladen. Sie werden deshalb nach 7 Tagen gelöscht. Server und
  Konfiguration stecken ohnehin in der exe.
- **AGPL-3.0:** Wer die exe weitergibt, muss den Quellcode anbieten, z. B. als Link
  auf dieses Repo.
