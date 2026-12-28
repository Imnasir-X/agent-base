# Running agent-base on Windows

These steps are for Windows 10 or 11 with 8 GB of RAM and no GPU. Each command goes in **PowerShell**, opened in the
`agent-base` folder. One-time setup takes about 15 minutes, mostly downloads.

## 1. Install once

1. Install **Python 3.13** from python.org. On the first installer screen, tick **"Add python.exe to PATH"**.
2. Install **Git** from git-scm.com, or download this repository as a ZIP and unpack it.
3. Get the code and open its folder:

```powershell
git clone https://github.com/imnasir-x/agent-base.git
```

```powershell
cd agent-base
```

4. Make a private Python environment for it, so it does not touch other projects:

```powershell
py -3.13 -m venv .venv
```

```powershell
.\.venv\Scripts\Activate.ps1
```

If PowerShell says running scripts is disabled, allow your own scripts once, then activate again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

5. Install agent-base and its browser:

```powershell
pip install -e ".[server,office]"
```

```powershell
python -m playwright install chromium
```

## 2. The model (the brain)

On 8 GB of RAM with no GPU, start with **Gemini**: a local vision model would take tens of seconds per step on this
machine. Get a key at aistudio.google.com, then save it for your Windows user (it stays on this computer):

```powershell
[Environment]::SetEnvironmentVariable("GEMINI_API_KEY", "paste-your-key-here", "User")
```

```powershell
[Environment]::SetEnvironmentVariable("HARNESS_MODEL", "gemini", "User")
```

Or use **DeepSeek** (paid; key from platform.deepseek.com, after adding a small balance):

```powershell
[Environment]::SetEnvironmentVariable("DEEPSEEK_API_KEY", "paste-your-key-here", "User")
```

```powershell
[Environment]::SetEnvironmentVariable("HARNESS_MODEL", "deepseek", "User")
```

For the free ones use `AMD_API_KEY` with `amd`, or `ZAI_API_KEY` with `zai`: good for the practice apps, not for your real
accounts, because the screenshots go to their servers.

Close PowerShell and open it again so the new settings are read. Never paste the key into a chat or a file in this
folder.

## 3. Passwords (only if a task needs a login)

The easy way: do nothing now. When a task reaches a login page for a site with no saved login, the chat shows a
**login card**; fill it once and the login goes into **Windows Credential Manager**, tied to that site. Later tasks
on that site sign in by themselves. (From the phone, the card saves only with `--phone` below.)

Or add one ahead of time. Passwords go into Credential Manager, never into a file, each tied to the sites it may be
typed on:

```powershell
python -m vault_store add SHOP_PASSWORD --hosts shop.example.com
```

It asks for the value without showing it. Or open the app on the laptop (`http://127.0.0.1:8765/app`), Settings →
Accounts and vault, and add it there; from your phone that form works only when the server runs with `--phone`.
`python -m vault_store list` and the app show names and sites, never values. If you
have an old `secrets.json`, move it in (the file is deleted once every value reads back):

```powershell
python -m vault_store import
```

One-time codes (OTP) are never stored: the agent always asks you for them.

## 4. Check, then start

```powershell
python -m doctor
```

Every line should be `OK` or `INFO` (the office tools are optional). `python -m doctor --ping` also asks the model
one tiny question, to prove the key works. Then start in **practice mode** first:

```powershell
.\start.ps1 --apps
```

Open the printed **Dev console** link in your browser and try a preset task. Nothing real is touched: the Shop and
Webmail are local practice apps.

## 5. Real sites

List the sites the agent may open (anything else is refused), then start with the browser window visible:

```powershell
$env:HARNESS_ALLOW_DOMAINS = "bdjobs.com,www.bdjobs.com"
```

```powershell
.\start.ps1 --headed
```

Every send, post, payment or delete waits for your Approve.

## 6. From your phone

By default only this laptop can reach the server. To use the app from your phone on the same Wi-Fi, encrypted:

```powershell
.\start.ps1 --phone
```

1. When Windows Firewall asks, allow **Private networks** only, never Public.
2. The server prints a **QR code** (also saved as `runs\server\tls\pair.png`). Scan it with the phone's camera.
3. The phone's browser warns once that it does not know the certificate: it is the laptop's own, made on the first
   `--phone` run. Check that the SHA-256 fingerprint it shows matches the one the server printed, then choose
   **Advanced**, then **Proceed**.
4. The app opens, already signed in. Add it to the home screen from the browser menu.

The certificate, its key and the token are kept in `runs\server\tls\`, so this happens once: later starts reuse
them. Keep that folder private, like a password; delete it to start over (phones then pair again). On another Wi-Fi
the server renews the certificate by itself and the browser warns once more.

`--lan` alone still works, but then the token crosses the Wi-Fi in plain text, and the server says so.

## Settings worth knowing

| Setting | Default | What it does |
|---|---|---|
| `HARNESS_KEEP_DAYS` | 14 | Days to keep run history and screenshots; `0` keeps everything |
| `HARNESS_MODEL_WAIT` | 180 | Seconds to wait out a busy model API before stopping the task |
| `HARNESS_SERVER_TOKEN` | new each start | Keep one token between restarts; 32+ characters for `--lan` |
| `HARNESS_ALLOW_DOMAINS` | none | Sites the agent may open in real mode |

## If something goes wrong

- **"The model's API is busy or its limit is reached"**: the free Gemini quota is used up for today. Nothing was
  done. Try again later, or use a paid key.
- **"The account has no balance left"** (DeepSeek): add credit at platform.deepseek.com.
- **Bangla text looks broken in the console**: start with `.\start.ps1`, which sets UTF-8, instead of
  `python -m server`.
- **Office previews missing**: install LibreOffice from libreoffice.org. agent-base finds it in `Program Files` on
  its own.
- **Browser does not start**: run `python -m playwright install chromium` again.
