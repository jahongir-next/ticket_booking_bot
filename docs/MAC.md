# Mac'da ishlatish

Bu qo'llanma botni uydagi Mac'da (Apple Silicon yoki Intel) o'rnatish va ishlatish uchun.
Bot ishlashi uchun Mac yoqiq va uyg'oq turishi kerak, chunki u sizning Chrome'ingizda ishlaydi.

## 1. Kerakli dasturlar (bir marta)

**Terminal**ni oching (Spotlight: `⌘ + Space` → "Terminal").

1. **Homebrew** (o'rnatilmagan bo'lsa):
   ```bash
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```
   O'rnatish oxirida Homebrew ko'rsatgan `eval "$(/opt/homebrew/bin/brew shellenv)"` qatorlarini bajaring.

2. **Python 3.12 va Git**. macOS bilan kelgan `python3` eski, Homebrew'dagisini ishlating:
   ```bash
   brew install python@3.12 git
   ```

3. **Google Chrome**: https://www.google.com/chrome/ dan o'rnating (yoki `brew install --cask google-chrome`).

## 2. Loyihani yuklab olish

```bash
mkdir -p ~/Projects && cd ~/Projects
git clone git@github.com:jahongir-next/ticket_booking_bot.git
cd ticket_booking_bot
```

SSH kalit sozlanmagan bo'lsa HTTPS orqali yuklang:
`git clone https://github.com/jahongir-next/ticket_booking_bot.git`.

## 3. O'rnatish

```bash
cd ~/Projects/ticket_booking_bot
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Chrome o'rnatilgan bo'lsa `playwright install` shart emas: bot sizning Chrome'ingizdan foydalanadi.

Sozlama fayllari (GitHub'da yo'q, har kompyuterda alohida):

```bash
cp config.example.yaml config.yaml   # sana, vaqtlar, yo'lovchi nomi
cp .env.example .env                 # TELEGRAM_BOT_TOKEN va TELEGRAM_CHAT_ID
open -e .env                         # TextEdit'da ochib, qiymatlarni yozing
```

Telegram tokenini qanday olish asosiy [README](../README.md#2-telegram-bot-va-chat_id) da yozilgan.
Ubuntu'dagi `.env` faylini Mac'ga nusxalasangiz ham bo'ladi.

## 4. Chrome kengaytmasi (bot asosiy Chrome'da ishlashi uchun)

1. Chrome'da `chrome://extensions` ni oching va o'ng yuqorida **Developer mode** ni yoqing.
2. **Load unpacked** tugmasini bosing va `~/Projects/ticket_booking_bot/chrome-extension` papkasini tanlang.
   Finder oynasida yashirin papkaga o'tish uchun `⌘ + Shift + G` bosib yo'lni yozing.
3. "Bilet bot ulagichi" paydo bo'ladi. Bot ishlayotganda Chrome tepada *"started debugging this browser"*
   degan sariq qatorni ko'rsatadi. Bu normal, **Cancel** bosmang.

Chrome'da **eticket.uzrailpass.uz** saytiga bir marta o'zingiz kiring (OneID orqali).

## 5. Ishga tushirish

### Veb-panel (tavsiya)

```bash
cd ~/Projects/ticket_booking_bot
source .venv/bin/activate
python web.py
```

Brauzerda http://127.0.0.1:8765 ni oching. Yo'nalish, sana va yo'lovchini kiritib **Boshlash** ni bosing.
Terminal oynasini yopmang: yopsangiz panel va bot to'xtaydi. To'xtatish uchun terminalda `Ctrl + C`.

### Terminaldan

```bash
python main.py --dry-run --date 2026-12-30 --times 21:45   # sinov: band qilish bosilmaydi
python main.py                                            # haqiqiy kuzatuv (config.yaml bo'yicha)
```

## 6. Mac uxlab qolmasligi uchun (muhim!)

Mac uxlab qolsa (qopqoq yopilsa yoki ekran o'chsa), bot to'xtab qoladi va joyni o'tkazib yuboradi.

- Bot ishlayotganda uni `caffeinate` bilan ishga tushiring:
  ```bash
  caffeinate -dims python web.py
  ```
  Shu buyruq ishlab turgan vaqtda Mac uxlamaydi.
- MacBook'ning qopqog'ini yopmang. Yopish kerak bo'lsa, quvvatga ulang va tashqi monitor ulang.
- Yoki: **System Settings → Battery (Energy) → Options** → *"Prevent automatic sleeping when the display is off"*
  ni yoqing (quvvatga ulanganda).

## 7. Panelni avtomatik ishga tushirish (ixtiyoriy)

Mac'ga kirganingizda panel o'zi ishga tushishi uchun launchd servisini yarating. Bu Ubuntu'dagi
systemd servisining Mac'dagi o'rnini bosadi.

```bash
cd ~/Projects/ticket_booking_bot
mkdir -p logs ~/Library/LaunchAgents
cat > ~/Library/LaunchAgents/uz.ticketbot.panel.plist <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>uz.ticketbot.panel</string>
  <key>WorkingDirectory</key><string>$PWD</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string><string>-ims</string>
    <string>$PWD/.venv/bin/python</string><string>web.py</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PORT</key><string>8765</string>
    <key>PYTHONUNBUFFERED</key><string>1</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>StandardOutPath</key><string>$PWD/logs/panel.log</string>
  <key>StandardErrorPath</key><string>$PWD/logs/panel.log</string>
</dict>
</plist>
EOF
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/uz.ticketbot.panel.plist
```

Boshqarish:

```bash
launchctl kickstart -k gui/$(id -u)/uz.ticketbot.panel   # qayta ishga tushirish (kod yangilangandan keyin)
launchctl bootout gui/$(id -u)/uz.ticketbot.panel        # to'xtatish va o'chirish
tail -f logs/panel.log                                    # panel logi
tail -f logs/bot.log                                      # bot logi
```

Servis ishlab turgan vaqtda `caffeinate` tufayli Mac uxlamaydi.

## 8. Yangilash

Ubuntu'da kod o'zgarib GitHub'ga push qilingan bo'lsa:

```bash
cd ~/Projects/ticket_booking_bot
git pull
source .venv/bin/activate && pip install -r requirements.txt
launchctl kickstart -k gui/$(id -u)/uz.ticketbot.panel   # servis ishlatayotgan bo'lsangiz
```

`chrome://extensions` da kengaytmaning ↻ (reload) tugmasini ham bosing, agar `chrome-extension/` o'zgargan bo'lsa.

## 9. Muammolar

| Belgi | Yechim |
|---|---|
| `command not found: python3.12` | `brew install python@3.12`, keyin Terminalni qayta oching |
| `Address already in use` (8765) | Panel allaqachon ishlayapti (servis yoki boshqa terminal). `lsof -i :8765` bilan tekshiring |
| Bot alohida Chrome oynasi ochyapti | Kengaytma yuklanmagan yoki o'chirilgan: 4-bo'limni qayta bajaring |
| Telegramga xabar kelmayapti | `.env` faylini tekshiring, README'dagi test buyrug'ini bajaring |
| HTTP 429 | Sayt limiti. Bot o'zi kutib davom etadi. `config.yaml` da `poll_interval` ni 5 dan kichik qilmang |

Bir vaqtda faqat **bitta** kompyuterda (Ubuntu yoki Mac) ishlating. Ikkalasi bir hisobdan so'rov yuborsa,
sayt limiti tezroq tushadi.
