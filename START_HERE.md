# EVision — how to run and test it on your laptop

> **Public edition:** first follow [Data setup](docs/DATA_SETUP.md). Campus source data and measured research outputs are excluded. Use Mall, Bus Station, Government Agency or External Research. The KU monthly workspace is unavailable in this distribution. Historical counts below describe the full submission, not a new public-edition validation.

EVision has two parts:

* **The server**. It runs on your laptop and holds the data. You start it from Terminal.
* **The iPad app**. You build and run it with Xcode, either on the iPad simulator on your Mac or on a real iPad.

Expect about **30–45 minutes** the first time, most of it downloading Xcode. Every later start takes about a minute.

---

## 1. What you need

| Need | Why | Where to get it |
|---|---|---|
| **A Mac** (macOS 14 Sonoma or newer) | The iPad app can only be built with Xcode, and Xcode runs only on macOS. **A Windows laptop cannot run the iPad app.** | — |
| **Xcode 15 or newer** (about 10 GB) | Builds and runs the iPad app | Mac App Store → search "Xcode". Open it once and accept the licence. |
| **Postgres.app** (the database) | Stores EVision's data | <https://postgresapp.com> → download, drag to Applications, open it, click **Initialize** (or **Start**). Leave it running. |
| **Python 3.12** | Runs the server | <https://www.python.org/downloads/macos/> → "macOS 64-bit universal2 installer" for 3.12 |
| **Terminal** | Starts and stops the server | Already on every Mac (Applications → Utilities → Terminal) |
| Internet for the first start | The server downloads its Python packages once | — |
| *Optional:* a real iPad (iPadOS 17+) and its cable | To test on a real device instead of the simulator | — |

You **don't** need VS Code, Homebrew or any database tool besides Postgres.app. You won't need to edit any code.

---

## 2. Start the server (first time)

1. Unzip the folder into **Documents**, so you have `Documents/EVision`.
2. Make sure **Postgres.app** is open and shows a running server (a green tick or "Running").
3. Open **Terminal** and type these three lines, pressing Enter after each:

   ```bash
   cd ~/Documents/EVision
   chmod +x EVision.command
   ./EVision.command start
   ```

4. The first start takes **3–5 minutes**. It installs the Python packages, creates the databases and imports the datasets.
   * If it asks *"Create the missing EMPTY database(s) now? [Y/n]"*, just press **Enter**.
   * If macOS asks *"Do you want the application Python to accept incoming network connections?"*, click **Allow**. The iPad needs this.
5. It's working when you see these lines:

   ```
   ✓ Backend health: OK (this folder, release 21.5)
   ✓ Sign-in check: Khalifa University OK · External Research OK · Mall OK · Bus Station OK · Government Agency OK
   ```

   Xcode then opens the iPad project by itself.
6. At the end the server prints two addresses. Keep them; the iPad needs one of them:

   ```
   Simulator URL:      http://127.0.0.1:8000
   Physical iPad URL:  http://192.168.x.x:8000
   ```

7. To see the passwords for the five sign-ins, run:

   ```bash
   ./EVision.command credentials
   ```

   They were created just now, only for your laptop, and saved in a hidden `.env` file in the folder. Don't share that file.

---

## 3. Run the iPad app

### Option A — iPad simulator on the Mac (easiest)

1. In Xcode, pick an iPad simulator from the device menu at the top, for example **iPad Pro 13-inch**.
2. Press **▶ Run** (or ⌘R). The first build takes a few minutes.
3. The app connects to `http://127.0.0.1:8000` automatically. You don't need to type anything.

### Option B — a real iPad

**How the iPad finds the server:** it doesn't find it on its own. You type your laptop's address into the app once, and the app remembers it.

1. Put the **iPad and the Mac on the same Wi-Fi**.
   * University and eduroam Wi-Fi often block devices from talking to each other. If the app can't reach the server, turn on your phone's **hotspot** and connect both the Mac and the iPad to it.
2. In Xcode, go to **Xcode → Settings → Accounts** and add your Apple ID. A free account is enough.
3. Click the blue **EVIntelligence** project at the top left, then **Signing & Capabilities**, and set **Team** to your name (Personal Team).
   * If Xcode shows a bundle identifier error, change **Bundle Identifier** to something unique, for example `com.yourname.evision`.
4. Connect the iPad with its cable, unlock it and tap **Trust This Computer**.
5. On the iPad, turn on **Settings → Privacy & Security → Developer Mode**. The iPad restarts.
6. In Xcode, choose your iPad in the device menu and press **▶ Run**.
7. The first time, the iPad may say "Untrusted Developer". To fix it, go to **Settings → General → VPN & Device Management**, tap your Apple ID, then **Trust**. Open the app again.
8. In the app's sign-in screen, tap **Server connection** and type the **Physical iPad URL** from step 2.6, for example `http://192.168.1.23:8000`.
   * It must start with `http://` (not https) and end with `:8000`.
   * When the iPad asks to find devices on your **local network**, tap **Allow**. It should then say **Server reachable**.
9. If you change Wi-Fi later, the laptop's address changes. Run `./EVision.command status` to see the new one.

---

## 4. Sign in and test

1. Choose a workspace card (**Khalifa University · External Research · Mall · Bus Station · Government Agency**). Then enter that workspace's email and password from `./EVision.command credentials`.
2. Suggested checks (about 10 minutes):
   * **Home**: the summary, numbers and Decision Center load. Values change every few seconds, because the virtual chargers run on their own.
   * **Activity**: tap a charger to open its detail view. Scroll down to the session timeline.
   * **Tariffs**: prices are already filled in.
     * Mall, Bus Station and Government Agency show seven time periods in ¥.
     * Khalifa University shows *FREE OF CHARGE — د.إ0/kWh*; External Research shows *$0/kWh*.
     * Change one rate. The comparison shows the difference. Then tap **Save and activate**.
   * **Finance**: the ¥ / د.إ / $ amounts, the customer price schedule and the electricity-cost schedule.
   * **Insights, Forecasting, Infrastructure, Sustainability**: charts load. If a recommendation card appears, tap **Full analysis in Decisions**, then **Back to …**.
   * **Decisions**: prioritised actions, charger table, pricing trade-off, investment decision.
   * **Alerts** and **Security Center**: they open, and each alert has an Explanation.
   * Sign out, then sign in to another workspace. None of the previous workspace's data should appear.
   * Try both landscape and portrait, and light and dark mode.
3. **To report a problem**, send:
   * a screenshot, and which workspace and screen you were on;
   * the output of `./EVision.command status`;
   * the last lines of the server log: `tail -50 logs/backend.log`.

---

## 5. Stop and start again later

* **Stop:** `./EVision.command stop`. You can also quit Postgres.app afterwards.
* **Next time:** open Postgres.app, then in Terminal:

  ```bash
  cd ~/Documents/EVision
  ./EVision.command start
  ```

  Then press ▶ in Xcode. This takes about a minute; nothing is re-installed.

---

## 6. If something goes wrong

| Message or symptom | What to do |
|---|---|
| `PostgreSQL is not running` | Open Postgres.app and click **Start** (or **Initialize** the first time), then run `./EVision.command start` again. |
| `Python 3.11+ is required` | Install Python 3.12 from python.org, close Terminal, open it again, then run the start command again. |
| `zsh: permission denied: ./EVision.command` | Run `chmod +x EVision.command` once. |
| Port 8000 is already used | Another program is using it. Restart the Mac, or add `EVISION_BACKEND_PORT=8001` as a new line in the `.env` file and use `:8001` in the app. |
| iPad: *Server unreachable* | Check: same Wi-Fi (or the hotspot), the address starts with `http://` and ends with `:8000`, you clicked **Allow** for Python on the Mac (System Settings → Network → Firewall → allow Python), and you allowed Local Network on the iPad (iPad Settings → EVision → Local Network). |
| Xcode: *Signing for "EVIntelligence" requires a development team* | Do steps 3.B.2–3.B.3. |
| Xcode build error | Product → **Clean Build Folder**, then ▶ again. If it still fails, send a screenshot of the first red error. |
| The app shows old numbers | Pull down to refresh, or check that the Terminal server is still running (`./EVision.command status`). |

---

## What's in this folder

| Item | What it is |
|---|---|
| `EVision.command` | The launcher: `start`, `stop`, `status`, `credentials` |
| `app/` | The server code |
| `ios/` | The iPad app (Xcode project: `ios/EVIntelligence/EVIntelligence.xcodeproj`) |
| `data/`, `research/`, `integrations/`, `contrib/` | The datasets and research inputs the server reads. Leave them where they are. |
| `scripts/`, `simulator/`, `contracts/` | Helpers the launcher uses |
| `docs/` | Optional reading: what is new and how features work |

All data shown is from historical datasets or virtual operations based on them. Nothing is live telemetry from real chargers.
