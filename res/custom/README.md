# Custom QuickSupport client (Windows)

The workflow `.github/workflows/custom-windows.yml` builds a single portable exe
per customer:

- no installation (`disable-installation`), the customer starts it when needed
- incoming connections only (`conn-type: incoming`)
- own name, company, icon and ID/relay server
- no update check against RustDesk

The same workflow builds three more variants, each from its own config:
a technician client, a host for managed machines and a full client (see the
sections at the end). One run can build all four: it compiles the client once
and then packs each variant with its own config and name.

The source in this repo stays unchanged. Everything is patched in at build time
(`patch.py`), so merging upstream stays easy. If a patch no longer matches after
an upstream update, the build stops with a clear message.

## One-time setup

### 1. Signing key for the customer config

RustDesk reads settings such as "incoming only" from a `custom.txt` next to the
exe. It has to be signed. The build swaps RustDesk's verification key for your
own. The private key stays on your machine and never goes to GitHub.

```bash
pip install cryptography
python3 res/custom/client_config.py keygen ~/lopaurdesk-config.key
```

The output is the public key. Keep the private key (`~/lopaurdesk-config.key`)
in your password manager. If it is lost, you have to create a new one and
rebuild all clients.

### 2. Repository variables

GitHub → Settings → Secrets and variables → Actions → **Variables**:

| Variable | Example | Purpose |
|---|---|---|
| `CUSTOM_APP_NAME` | `LopaurDesk` | app and exe name unless the config sets `app-name`: letters, digits, `-`, `_`, not `RustDesk` |
| `CUSTOM_COMPANY` | `Lopaur Solutions` | company in the file properties |
| `CUSTOM_CONFIG_PUBLIC_KEY` | output of `keygen` | verification key for `custom.txt` |
| `CUSTOM_WEBSITE_URL` | `https://lopaur.com` | "Website" link in the About tab |
| `CUSTOM_PRIVACY_URL` | `https://lopaur.com/datenschutz/` | privacy link in the main window, the About tab and the install dialog |

The About tab also names your company for the modifications, below RustDesk's
copyright, which the AGPL requires to keep. It also gets "Based on RustDesk
(AGPL-3.0)" in place of RustDesk's slogan, and a "Source code" link to this
repository, which the workflow fills in by itself.

### 3. Archive password

The workflow uploads the exe only as an encrypted `.7z`, because anyone can
download the artifacts of a public repo. Without the password the build stops
at the start. Create one from at least 20 letters and digits, keep it in your
password manager and set it as the repository secret `CUSTOM_ARTIFACT_PASSWORD`:

```bash
openssl rand -hex 24
gh secret set CUSTOM_ARTIFACT_PASSWORD -R plopaur/LopaurDesk
```

Set it only there, not in an environment: all jobs of a run need the same
password.

### 4. Icon and logo (optional)

Put files in `res/custom/branding/`, all of them optional:

- `icon.ico`: program, tray and window icon (several sizes up to 256×256)
- `icon.png`: icon in the UI
- `logo.png`, `logo_light.png`, `logo_dark.png`: logo at the top of the main window, shown at up to 300×60; a 2× image (e.g. 600×83) stays sharp on high-DPI screens

## Per customer

### 1. Sign the config

```bash
mkdir -p res/custom/customers
cp res/custom/quicksupport.example.json res/custom/customers/customer-a.json
# adjust if needed, then:
python3 res/custom/client_config.py sign ~/lopaurdesk-config.key res/custom/customers/customer-a.json
```

`sign` refuses keys the client does not know, so a typo cannot leave a lock
open. Without the `hbb_common` submodule it only warns about the keys defined
there; the build checks them all.

`res/custom/customers/` and `*.key` are excluded by `.gitignore`. The output of
`sign` is the content of `custom.txt`.

To check it:

```bash
python3 res/custom/client_config.py verify --quicksupport <public-key> < custom.txt
```

The values in `quicksupport.example.json` mean:

- `conn-type: incoming`: incoming connections only
- `app-name: LopaurSupport`: name of the exe and of the running app, in place
  of `CUSTOM_APP_NAME`: window title, `%APPDATA%\LopaurSupport` for settings,
  the folder the exe unpacks into, logs and the check for a running instance.
  So clients with different names on one PC share nothing. The exe's file
  properties keep `CUSTOM_APP_NAME`
- `disable-installation`, `disable-settings`, `disable-ab`, `disable-account`: installation, settings, address book and login are hidden
- `verification-method: use-temporary-password`: only the one-time password shown on screen is accepted
- `allow-auto-disconnect: Y`, `auto-disconnect-timeout: 15`: a session ends after
  15 minutes without mouse or keyboard input from the technician, so a
  forgotten session does not stay open. A session spent only watching ends too
- `enable-block-input`, `enable-camera`, `enable-privacy-mode`,
  `enable-terminal`, `enable-tunnel`: `N`. The technician cannot lock the
  customer's mouse and keyboard, view the webcam, black out the customer's
  screen, open a shell the customer does not see, or tunnel TCP into the
  customer's network. Keyboard and mouse, clipboard, file transfer, audio,
  recording and restart stay allowed. The customer can still grant blocking
  input and privacy mode for the current session in the connection window;
  webcam, shell and tunnel stay off. The check step refuses a QuickSupport
  config without these five locks
- `direct-server: N`: direct IP access stays off, so the client never listens on
  TCP port 21118, where anyone in the local network could find it and try
  passwords without your server. Direct connections in the same network that
  your server arranges still work
- `enable-webrtc: N`: no WebRTC connections, so no requests to the public STUN servers (Cloudflare, Google and others) either
- `hide-powered-by-me: Y`: hides the "Powered by RustDesk" link
- `hide-stop-service: Y`: hides the "Service" stop button in the settings; a
  stop would be saved and keep the client unreachable on later starts too
- `quit-button-text: End remote support`: label of the quit button, so the customer
  sees that it ends the remote support session. It is translated like the default
  "Quit" (German "Fernwartung beenden"); a text not in `TRANSLATIONS` in
  `patch.py` shows as written

Add your server to `override-settings` as well, in every variant:

```json
"custom-rendezvous-server": "rd.example.com",
"key": "<content of id_ed25519.pub>"
```

The build also compiles in the server from the secrets below, but only as a
fallback for a client that cannot read its config. Without these two keys the
client takes the compiled-in server for RustDesk's public one: it limits custom
image quality and frame rate on relayed connections, refreshes the online state
less often and advises to set up an own server. `sign` refuses one key without
the other or in a wrong format, but it cannot tell whether they are the right
ones: test a client before you hand it out, a wrong value makes it unreachable.

If you run an API server, add `"api-server": "https://rd.example.com"` too. The
client does not guess one from the ID server.

Optionally add the phone number the customer should call. It is shown in bold
under the ID/password tip, below a label in the client's language ("Please
call:", German "Bitte anrufen:"); without it the window is unchanged:

```json
"support-phone": "+43 1 234 5678"
```

Labels for more languages go into `TRANSLATIONS` in `patch.py`; other
languages show the English label.

For any other text, add a support hint. It is shown in bold as written, in
every language, above the phone number:

```json
"support-hint": "Please call us: +43 1 234 5678"
```

More keys: https://rustdesk.com/docs/en/self-host/client-configuration/advanced-settings/

### 2. Create an environment

GitHub → Settings → **Environments** → New environment. Without a name given at
the start, the workflow uses `support` for QuickSupport and `technician`, `host`
and `desk` for the other variants. For a customer with an own QuickSupport
config, add one more, e.g. `customer-a`. Add these **environment secrets** there:

| Secret | Required | Content |
|---|---|---|
| `RENDEZVOUS_SERVER` | yes | fallback ID server, e.g. `rd.example.com` or `rd.example.com:21116` |
| `RS_PUB_KEY` | yes | the server's public key (`id_ed25519.pub` of hbbs) |
| `API_SERVER` | no | e.g. `https://rd.example.com`; leave empty if you run no API server. Not used by a config that names its own server |
| `CUSTOM_CLIENT_CONFIG` | yes | output of `client_config.py sign` |

If server and key are the same for all customers, you can also set them once as
repository secrets. Environment secrets override them. The variants of one run
share the compiled client, so `all` needs the same server, key and `CUSTOM_*`
variables for all of them. If they differ, packing stops with an error; build
that variant alone.

### 3. Build

Actions → "Custom client (Windows)" → Run workflow → pick the variant, or `all`
for all four. For a customer's own environment pick `quicksupport` and enter its
name, e.g. `customer-a`. All configs are checked first; one wrong config stops
the run before the long build. After that each variant is packed on its own, so
"Re-run failed jobs" repeats only the ones that failed, within a day.

The first run takes long (vcpkg builds ffmpeg and others), later runs use the
cache. Result: one artifact per variant,
`<Name>-<environment>-<version>-unsigned` containing `<Name>.7z`, which holds
`<Name>.exe`. Open it with the archive password in 7-Zip or Keka. `<Name>` is
the config's `app-name`, e.g. `LopaurSupport`; without one it is
`<App>-QuickSupport`.

## Behavior on the customer's machine

- `<Name>.exe` starts without admin rights. The exe unpacks itself into its
  own folder, `%LOCALAPPDATA%\<name>`; nothing is installed.
- If the file name ends in **`-qs.exe`** (e.g. `LopaurSupport-qs.exe`), the client
  starts in quick support mode. It asks for admin rights via UAC at startup,
  after which you can also operate UAC dialogs and elevated windows. Only the
  file name switches this; no rebuild is needed.

## Technician client

`technician.example.json` is a config for your own client, the one you connect
from:

- `conn-type: outgoing`: outgoing connections only, the client has no ID of its
  own to reach it
- `app-name: LopaurConnect`: as in the QuickSupport config, so the client
  runs beside a QuickSupport client on the same PC without sharing anything
- `display-name: Lopaur Solutions`: the name the customer sees in the
  connection window, in place of your login name. Use one config per technician
  for personal names. The customer's client shows whatever name the connecting
  client sends, so it is a hint for the customer, not a proof of who connects.
- `disable-account: Y`: hides the "Account" tab and "Ask for note at end of
  connection"; both need an API server to log in to
- `disable-installation: Y`: hides "Install". Installing would only add a
  program folder and shortcuts: an outgoing-only client gets no service and
  no tray autostart
- `enable-lan-discovery: N`, `enable-webrtc: N`, `hide-powered-by-me: Y`: as in
  the QuickSupport config. `patch.py` also hides the WebRTC switch in the
  settings whenever the config locks it
- `hide-remote-printer-settings: Y`: hides the "Printer" tab. Remote printing
  needs the printer driver of an installed client on the customer's machine,
  which QuickSupport never has
- `hide-server-settings: Y`: hides the ID/relay server setting, so the built-in
  server cannot be changed by mistake; the proxy setting stays
- `hide-websocket-settings: Y`: hides "Use WebSocket", which the open source
  server does not support

The keys under `default-settings` are only initial values; each can still be
changed in the settings or in a session:

- `allow-monitor-switch-main-toolbar`, `show-monitors-toolbar`: monitor
  buttons in the session toolbar
- `view-style: adaptive`: the remote screen is scaled to the window
- `disable-audio: Y`: no sound from the customer's machine
- `show-quality-monitor: Y`: speed, frame rate, delay, bitrate, codec and
  chroma are shown, plus a "Connection" row that `patch.py` adds: whether the
  session is direct or relayed, and over which transport, e.g. "Direct (UDP)"
  or "Relay (TCP)"
- `follow-remote-cursor: Y`, `show-remote-cursor: Y`: the view follows the
  customer's mouse to other monitors and shows it while the customer moves it

To build it, sign the config like a customer's, put it into the environment
`technician` with the same secrets as above, and run the workflow with the
variant `technician` or `all`. The check step
stops the build if the variant and the config do not match. Result: the
artifact `LopaurConnect-<environment>-<version>-unsigned` with
`LopaurConnect.exe` in the encrypted archive, named after `app-name` as for
QuickSupport.

## Host client

`host.example.json` is a config for machines you manage: installed once, then
reachable at any time without anyone at the machine. Build it with the variant
`host`; the check step requires `conn-type: incoming` and refuses a config with
`disable-installation: Y`. Result: `LopaurHost.exe`.

- `conn-type: incoming`, `app-name: LopaurHost`: incoming connections only;
  installed as `C:\Program Files\LopaurHost` with a service of that name
- `disable-settings`, `disable-ab`, `disable-account`: the user at the machine
  cannot change settings, so neither the password nor the server
- `allow-command-line-settings-when-settings-disabled: Y`: an administrator can
  still set the password from the command line, see below
- `verification-method: use-permanent-password`, `approve-mode: password`:
  only the permanent password is accepted and nobody has to accept the
  connection. No one-time password is shown at the machine
- `allow-auto-disconnect: Y`, `auto-disconnect-timeout: 30`: a session ends
  after 30 minutes without input from the technician
- `enable-block-input`, `enable-camera`, `enable-privacy-mode`,
  `enable-terminal`, `enable-tunnel`: `N`, as in the QuickSupport config. The
  permanent password alone opens this client, so it allows no more than needed;
  remove a line if you need that function on your managed machines
- `direct-server: N`, `enable-lan-discovery: N`, `enable-webrtc: N`,
  `hide-powered-by-me: Y`: as in the QuickSupport config. An installed client
  still opens UDP port 21119 for LAN discovery but does not answer; the Windows
  firewall can block it
- `hide-stop-service: Y`: the user cannot stop the service from the tray or the
  window. The tray icon and the window shown during a session stay, so the
  user sees when someone is connected

Setup on a machine:

1. Start `LopaurHost.exe` and click "Install", or run
   `LopaurHost.exe --silent-install` as administrator.
2. Set the permanent password as administrator, in the install folder:
   `"C:\Program Files\LopaurHost\LopaurHost.exe" --password <password>`.
   Until then nobody can connect. Use a different password on every machine.
3. Read the ID from the main window or with `LopaurHost.exe --get-id | more`.
   The exe is a window program, so its command line output only shows when
   piped like this; the same goes for the "Done!" of step 2.

If you always connect from fixed IP addresses, add them to `override-settings`;
connections from any other address are then refused:

```json
"whitelist": "203.0.113.10,198.51.100.0/24"
```

### Updating hosts

Updates are off in this build, so roll out new builds yourself, for example
with your RMM. `update-host.ps1` installs a new `LopaurHost.exe` over the old
one and checks the result. Let the RMM copy both files to the machine and run,
as SYSTEM and in 64-bit PowerShell:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File update-host.ps1 -Installer LopaurHost.exe -Sha256 <hash>
```

Get the hash from the exe you unpacked and tested, on a Mac with
`shasum -a 256 LopaurHost.exe`. The script

- starts nothing if the hash does not match
- does nothing if this build is already installed, so it can run on a schedule
- does not interrupt a session; it cannot see one while nobody is signed in to
  Windows
- checks afterwards that the new files are in place, the service runs, the ID
  is the same and a permanent password is still set

| Exit code | Meaning |
|---|---|
| 0 | updated, or already up to date |
| 1 | failed, the last line of the output says why |
| 2 | a session is active, try again later |

`-Force` skips the checks for a session and for the same build, `-Name` sets
another `app-name`. The installer removes the old client before it copies the
new one. If that fails twice, the machine has no working host until you install
it again, so keep a second way in, such as the RMM itself. Try every build on
one machine first.

## Full client

`desk.example.json` is a config for your own machines that both connect and
are reachable, e.g. a technician's PC you also want to reach. Build it with
the variant `desk`; the check step refuses a config with `conn-type`. Result:
`LopaurDesk.exe`, which can be installed.

- `app-name: LopaurDesk`: settings in `%APPDATA%\LopaurDesk`, where the
  technician client kept its settings before it got its own name
- `direct-server: N`: as in the QuickSupport config
- the remaining keys as in the technician config. Settings stay open, so the
  password and the security options are set in the client. The printer tab
  stays, as remote printing works between installed clients

## Checks

The workflow `.github/workflows/custom-check.yml` runs the tests in
`res/custom/test_client_config.py` and applies `patch.py prebuild` on every push
to `plopaur`. Once a week it also applies it to RustDesk's current `master`, so
you learn of a patch that no longer matches before you merge. To run the tests
locally (needs `cryptography`):

```bash
python3 -m unittest discover -s res/custom
```

## Limits

- **Unsigned:** SmartScreen and antivirus software will warn until a code
  signing step is added.
- **Public repo:** any signed-in GitHub user can download workflow artifacts.
  They are therefore encrypted and deleted after 7 days. Whoever gets the exe
  itself can still read the server and config inside it.
- **AGPL-3.0:** whoever passes the exe on has to offer the source code, e.g. as
  a link to this repo.
