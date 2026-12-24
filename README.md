# Krishna

Krishna is a private AI voice assistant that runs on your Windows laptop. Call it by name and give a command. It opens apps and websites, sends WhatsApp messages to your saved contacts, searches the web, works with files and code, sets reminders, and more. You can also chat with it in the browser.

## What Krishna can do

- Voice wake word: say **"Krishna"** and then your command. No window needs to be open **after the one-time setup**, because Krishna can start by itself at login. There are two ways to use voice:
  - **Windows voice (`voice.py`)**: starts with `start-krishna.bat` and listens in the background.
  - **Browser hands-free**: open the chat page in Microsoft Edge or Google Chrome, tick **Hands-free (say "Krishna")**, and allow the microphone. This also works when Windows Speech is not installed.
- Laptop control: open apps (WhatsApp, Instagram, Chrome, Notepad, Calculator, Spotify and more), open websites, and send WhatsApp messages to saved contacts.
- Look things up: search the web and read pages.
- Chat: answer questions and explain things.
- Laptop access: Krishna can use any folder on any drive and run PowerShell commands. If it has no tool for something (volume, brightness, screenshot, install an app, lock the screen), it uses PowerShell.
- Files: list, read, write, find and search files anywhere on the laptop.
- Code: write and fix code, and run commands.
- Daily tasks: save notes and set reminders. Reminders pop up and are spoken aloud.
- Spacebasic: book your lunch in the browser on your laptop, and check if the saved login still works.
- WhatsApp and Instagram auto-reply bot: turn it on or off, change the fixed reply text, and read recent activity.
- Web page: the same chat page at http://127.0.0.1:8765 with microphone and spoken answers.

## Example voice commands

- "Krishna, open WhatsApp."
- "Krishna, open Instagram."
- "Krishna, open youtube dot com." (opens a website)
- "Krishna, open Notepad."
- "Krishna, send a WhatsApp message to Ravi saying I will come at six."
- "Krishna, search who won the cricket match yesterday."
- "Krishna, what is the time?"
- "Krishna, book my Spacebasic lunch."
- "Krishna, add a reminder at six to call mom."

## Where should Krishna run?

- **On your laptop (best for control):** Krishna can open apps, open websites, send WhatsApp messages, use your files and hear your voice. Use this copy for daily use.
- **On Render (cloud):** only the chat page works. It cannot reach your laptop, so it cannot open apps or send WhatsApp messages. Use it only to chat from your phone or another device.
- **The AI model does not run on your laptop.** Krishna sends your message to Google's Gemini service on the internet. Your laptop runs only a small Python program (no install needed) and needs an internet connection.

## What you need

- Windows laptop (ARM or Intel). Python 3.10 or newer, from https://www.python.org/downloads/windows/
  - In the Python installer, tick **"Add python.exe to PATH"**.
- A free Google Gemini API key from https://aistudio.google.com/apikey
- An internet connection. Voice uses Windows speech recognition and Windows text-to-speech, so no extra install is needed.
- No `pip install` is needed for Krishna. The agent uses only the Python standard library.
- Optional but useful: WhatsApp Desktop for Windows. Without it, WhatsApp messages open in WhatsApp Web in the browser and you press Enter to send.

## Setup (one time)

1. Put this folder on your laptop, for example `C:\Users\YourName\krishna`.
2. Copy `.env.example` to `.env`.
3. Open `.env` in Notepad and paste your key after `GEMINI_API_KEY=`. Save the file.
4. `AGENT_WORKDIR` is only the starting folder (`C:\Users\YourName` by default). On the laptop Krishna can read and change files in any folder on any drive.
5. Double-click `start-krishna.bat` to start. A visible window shows the log, and the chat page opens by itself in your browser. Say **"Krishna, open WhatsApp"** and watch the log. Close the window to stop.
6. Double-click `install-autostart.bat` once. Krishna now opens its window and the chat page by itself when you log in to Windows.
   - After this, just say **"Krishna, open Instagram"**.
   - To stop it starting at login, run `remove-autostart.bat`.
   - `start-krishna.vbs` also opens Krishna in a visible window with the chat page.
7. The chat page is http://127.0.0.1:8765. On the laptop this page does not ask for a password. `AGENT_PASSWORD` protects the Render page only.

If you double-click `start-krishna.bat` and there is no `.env`, it creates one and opens Notepad for you.

## Sending WhatsApp messages

Krishna needs the phone number for each contact. Save contacts by voice or by typing:

- Say: "Krishna, save Ravi 919876543210 as a contact."
- Or type: "Add contact Ravi, phone 919876543210."
- Then say: "Krishna, send a WhatsApp message to Ravi saying I will come at six."

Contacts are stored in `data/contacts.json`. Copy `data/contacts.example.json` to tell you the format. Use the country code in the number, with no plus sign (for example `91` for India).

When you ask to send a message, Krishna opens the WhatsApp Desktop chat with that person, types the message, and presses Enter after a short wait. Check WhatsApp to confirm it went out. If WhatsApp Desktop is not installed, Krishna opens WhatsApp Web in the browser and you press Enter to send.

The agent can also open any app by its Start Menu name. To add your own app shortcuts, create `data/apps.json` like `{"my app": "https://example.com"}` or `{"my app": "C:\\path\\to\\app.exe"}`.

## How to use the web page

- Type in the box and press **Enter**. Use **Shift+Enter** for a new line.
- Tap the **microphone** and speak. With "Send after voice" on, your words are sent when you stop speaking.
- Turn on **Speak answers** to hear replies. Turn it off for silent use.
- Turn on **Hands-free (say "Krishna")** to talk without clicking. Say "Krishna" and then your command. Say only "Krishna" and Krishna answers "Yes?" and waits for your command. Keep the tab open in Edge or Chrome.
- The pill in the top bar shows the mode. "Full laptop access" means Krishna runs on your laptop. "Cloud copy · no laptop control" means you opened the Render page, which cannot use your laptop.
- **Allow commands** lets Krishna run PowerShell commands on the laptop. It is on by default in the chat page, and on by default for voice.
- Each tool call shows as a small box above the answer. Click it to see the arguments and the result.
- **New chat** clears the conversation. Krishna keeps your notes and reminders.

## Files

- `agent.py` - the local web server, the Gemini chat loop and the tools bridge.
- `tools.py` - the tools Krishna can use (files, commands, web, laptop control, WhatsApp, contacts, Spacebasic, auto-reply).
- `voice.py` - the hands-free wake word loop ("Krishna ..."). It starts the server too and writes `data/voice_log.txt`.
- `voice_listen.ps1` - Windows speech recognition helper for the wake word. It picks your Windows language and prints clear errors.
- `static/index.html` - the chat page (voice input and speech output are here).
- `autoreply.py`, `static/autoreply.html` - the WhatsApp and Instagram auto-reply bot.
- `spacebasic.py` - the Spacebasic lunch booking bot.
- `.env` - your settings and API key. Do not share this file.
- `data/agent_data.json` - your saved notes and reminders.
- `data/contacts.json` - your saved WhatsApp contacts.
- `start-krishna.bat` - starts Krishna voice with a visible log window.
- `start-krishna.vbs` - starts Krishna in a visible window with the chat page. Login autostart uses this.
- `install-autostart.bat` / `remove-autostart.bat` - turn start-at-login on or off.
- `start-krishna-autoreply.bat`, `start-spacebasic.bat`, `start-spacebasic-login.bat` - the other tools.
- `render.yaml` - one-click deploy settings for Render (cloud copy).

## Safety notes

- On the laptop, the server listens only on `127.0.0.1`. Other devices cannot reach it.
- Anyone in the room who says "Krishna" can give a command. Set `KRISHNA_VOICE_ALLOW_COMMANDS=0` in `.env` to stop voice from running PowerShell commands. Opening apps, websites and sending WhatsApp messages still work.
- On the laptop Krishna has full access: any file, any folder, any drive, and PowerShell commands with your Windows user rights. It can open, change and delete things. Keep "Allow commands" off in the chat page when you do not need it.
- In the cloud copy (Render) file tools stay inside `AGENT_WORKDIR` and commands are off.
- Krishna sends your messages and tool results to Google's Gemini API to get answers. Do not send secrets you do not want to leave your laptop.

## Put the code on GitHub and deploy to Render

The cloud copy on Render gives you the chat page from anywhere. Laptop control (open apps, WhatsApp sending, voice) runs on the laptop only, because Render's server cannot reach your laptop. `render.yaml` sets `KRISHNA_CLOUD=1`, which turns those laptop tools off in the cloud copy.

### GitHub (new folder/repository)

1. Make a new empty repository on GitHub, for example `krishna`. Do not add a README.
2. In this folder on the laptop, run:

   ```
   git init
   git add .
   git commit -m "Krishna voice assistant"
   git branch -M main
   git remote add origin https://github.com/<your-name>/krishna.git
   git push -u origin main
   ```

   `.env` and your personal data files are in `.gitignore`, so they are not pushed.

### Render

1. On https://dashboard.render.com, click **New** -> **Blueprint**.
2. Connect your GitHub account and pick the `krishna` repository. Render reads `render.yaml`.
3. When Render asks, enter `GEMINI_API_KEY` (your key) and `AGENT_PASSWORD` (a long word you make up).
4. Click **Apply**. Wait for the deploy to finish. Open the `https://krishna-....onrender.com` address.
5. The page asks for the password the first time you send a message. Type the `AGENT_PASSWORD` you set.

See the exact deploy steps in the render.yaml file comments if Render asks for a different build command.

## Problems

- **"Missing GEMINI_API_KEY in .env"**: open `.env`, paste the key, save, then close and start `start-krishna.bat` again.
- **Gemini API error 429**: you hit the free-tier limit. Krishna now tries the other Flash models first, because each model has its own free daily limit. If every model is out of quota, wait for the reset (the error shows the time) or use a new API key. If you want a fixed model, set `GEMINI_MODEL` in `.env` or in Render.
- **Answers are slow**: the voice window prints one line per answer, for example `[chat] 6.2s, model=..., gemini_calls=2, tools=1`. A large number of seconds with `gemini_calls` of 2 or more is normal, because Krishna must call the tool first. If every answer is slow, the free Gemini limit is probably used up: Krishna then tries each model in turn. Wait for the limit to reset or use a new key. Krishna turns off the model's long thinking step to answer faster.
- **Krishna says it cannot use the laptop**: open http://localhost:8765 on the laptop itself (not the Render address, not the preview link). The pill in the top bar must say **Full laptop access**. Also keep **Allow commands (PowerShell)** ticked.
- **Voice does not hear "Krishna"**: speak clearly, then pause. Check that a microphone is connected. Allow desktop apps to use the microphone: Settings > Privacy & security > Microphone > Let desktop apps access your microphone. Check that Windows Speech is installed: Settings > Time and language > Speech. Look at `data/voice_log.txt` for the reason; it shows the recognizer name and any microphone error. If Windows voice still fails, use the hands-free mode in the chat page with Edge or Chrome.
- **Windows voice window says "Speech recognition did not start"**: install the Speech language in Settings > Time and language > Speech and allow microphone access for desktop apps, or use the hands-free mode in the chat page.
- **No sound when Krishna answers**: check the Windows volume and the default speakers.
- **Microphone button does not work on the web page**: allow microphone access for the page in the browser, and use Edge or Chrome.
- **Reminders do not pop up**: the web page must stay open in the browser. Allow notifications when the browser asks.
- **Port already in use**: set `AGENT_PORT=8766` in `.env` and start again. Then open http://127.0.0.1:8766.

---

# Auto-reply bot for WhatsApp and Instagram (official APIs)

`autoreply.py` sends a fixed reply when you are away. It uses Meta's official APIs, so your accounts stay safe. It answers WhatsApp and Instagram messages, only when Away mode is on (always, or on a schedule), and at most once per person every few hours.

## What you need first

- **WhatsApp:** a business phone number for the API. A number that is already on the normal WhatsApp app cannot be used until you delete that WhatsApp account. The free test number that Meta gives you works for testing. You also need a Meta Business portfolio (free).
- **Instagram:** switch your account to a **professional account** (Business or Creator) in the Instagram app: Settings -> Account type and tools -> Switch to professional account.
- A Meta developer app (free) at https://developers.facebook.com/apps -> **Create app** -> type **Business**.
- A public HTTPS address that reaches your laptop, for example a free Cloudflare Tunnel (https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/get-started/). Meta must be able to reach `https://<your-address>/webhook`.
- No `pip install` is needed.

## Setup

1. **Fill `.env`** (copy from `.env.example`):
   - `META_VERIFY_TOKEN`: any word you make up, for example `my-verify-word-7391`.
   - `META_APP_SECRET`: from Meta App Dashboard -> App settings -> Basic -> App secret.
   - `ADMIN_TOKEN`: a long random word. It protects the control page through the tunnel.

2. **WhatsApp Cloud API:**
   - In your Meta app, add the **WhatsApp** product.
   - Copy the **Phone number ID** into `WHATSAPP_PHONE_NUMBER_ID`.
   - Make a permanent token: Meta Business Settings -> Users -> System users -> add a system user (Admin) -> Generate token -> choose your app and the `whatsapp_business_messaging` permission. Copy it into `WHATSAPP_TOKEN`.

3. **Instagram Messaging API (Instagram Login):**
   - In your Meta app, add the **Instagram** product and choose **API setup with Instagram Login**. Connect your professional account.
   - Generate an Instagram user access token with `instagram_business_basic` and `instagram_business_manage_messages`. Copy it into `IG_ACCESS_TOKEN`.
   - Copy your Instagram professional account ID into `IG_USER_ID`.
   - Instagram tokens expire after about 60 days. Make a new token and put it in `.env` when replies stop, and check the activity list on the control page for the error.

4. **Start the bot** with `start-krishna-autoreply.bat`. It listens on port 8787.

5. **Open the tunnel** to your laptop, for example:
   `cloudflared tunnel --url http://localhost:8787`
   Copy the `https://...` address it prints. Keep the tunnel window open while the bot runs.

6. **Set the webhook in Meta** (App Dashboard -> your product -> Configuration -> Webhook):
   - Callback URL: `https://<your-tunnel-address>/webhook`
   - Verify token: the same value as `META_VERIFY_TOKEN`.
   - Click **Verify and save**, then subscribe to the **messages** field (WhatsApp: `messages`; Instagram: `messages`).
   - For Instagram, the app must be **Live** (not Development) to get messages from people who are not testers on the app.

7. **Set your away mode and messages** on the control page:
   `http://127.0.0.1:8787/admin?token=<your ADMIN_TOKEN>`
   Choose **Off**, **Away now**, or **Schedule** (days + start and end time), edit the two fixed texts, and click **Save settings**.

8. **Test it:** turn on **Away now**, send a message from another phone or account to your WhatsApp business number or Instagram, and watch the **Recent activity** list. A row with `replied` means the bot sent your fixed text. Errors show the reason from Meta.

## Good to know

- Replies go out only after the person writes first, inside the 24-hour window Meta allows for free-form text. The bot answers at once, so this is always true.
- A 1:1 chat on official APIs cannot start with a message from you. The person must write first.
- The bot ignores reaction events, read receipts, echoes of its own messages, duplicate deliveries, and messages older than 10 minutes.
- The control page is protected by `ADMIN_TOKEN` when you set it. Without a token it opens only from the laptop itself.
- Files: `autoreply.py`, `static/autoreply.html`, `start-krishna-autoreply.bat`, and `data/autoreply.json` (your settings).

---

# Spacebasic lunch booking (browser automation)

`spacebasic.py` opens your Spacebasic website in Microsoft Edge on your laptop and books your **lunch** automatically at a set time, Monday to Saturday. It uses a saved browser login, so you log in with OTP only once. The phone app cannot be automated, only the website.

## One-time setup on your laptop

1. Install Playwright (one time): open a terminal in this folder and run `pip install playwright`. No browser download is needed: the script uses your installed Microsoft Edge.
2. Edit `.env` and set the time (24-hour clock), for example `BOOK_TIME=08:00`. Days default to Monday to Saturday (`BOOK_DAYS=mon,tue,wed,thu,fri,sat`).
3. Log in once: double-click `start-spacebasic-login.bat` (or run `python spacebasic.py --login`). Edge opens the Spacebasic login page. Log in with your email and the OTP. When the page opens your Spacebasic home, the window closes by itself and prints **Login OK**. The login is saved in `data/spacebasic_profile`.
4. The booking steps are in `data/spacebasic_steps.json` (already added). They do this: wait for the **Mess** menu item and click it, wait for the **Lunch** section, click the **Book** button inside the Lunch section, check that **Booked** appears, then save a picture to `data/spacebasic_last.png`. The file is:

   ```json
   {"steps": [
     {"action": "wait_for", "target": {"text": "Mess"}, "timeout": 30},
     {"action": "click", "target": {"text": "Mess"}},
     {"action": "wait_for", "target": {"text": "Lunch"}, "timeout": 20},
     {"action": "click", "target": {"within": {"text": "Lunch"}, "role": "button", "name": "Book"}, "timeout": 15},
     {"action": "assert_text", "value": "Booked", "timeout": 20},
     {"action": "screenshot", "path": "data/spacebasic_last.png"}
   ]}
   ```

   Steps can use: `wait`, `goto`, `wait_for`, `click`, `fill`, `select`, `press`, `assert_text`, `screenshot`. A target can be `{"text": "..."}`, `{"role": "button", "name": "..."}`, `{"placeholder": "..."}`, `{"label": "..."}` or `{"selector": "#id"}`. Add `"within": {"text": "Lunch"}` to click inside one section only. `{BOOK_MEAL}` becomes the value of `BOOK_MEAL` in `.env` (default `Lunch`). If the page layout differs, send the error picture and I will fix the steps.
5. Test it now: run `python spacebasic.py --book`. Check the result in the terminal and in `data/spacebasic_last.png`.
6. Start the scheduler: double-click `start-spacebasic.bat`. Leave the black window open, and keep the laptop on and awake at the booking time.

## Good to know

- If the login has expired, the bot stops and logs **LOGIN NEEDED**. Run `start-spacebasic-login.bat` again, log in with the OTP, then start `start-spacebasic.bat` again.
- When a booking step fails, the bot saves a picture of the page in `data/spacebasic_error.png` and writes the reason in `data/spacebasic_log.txt`. Send me that picture and I will fix the steps.
- Set `HEADLESS=0` in `.env` to watch the booking in a visible Edge window while you test.
- The bot books one time each day it runs. It does not check if lunch was already booked. If you want that check, add an `assert_text` step that confirms the booked state.
- Files: `spacebasic.py`, `start-spacebasic.bat`, `start-spacebasic-login.bat`, `data/spacebasic_steps.json`, `data/spacebasic_log.txt`.
