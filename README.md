# eticket.uzrailpass.uz — bilet kuzatuvchi va avtomatik bron

Skript qidiruv sahifasini kuzatadi. Kerakli poyezdda (`target_times`) joy chiqsa, Plaskartda pastki
o'rinni (bo'lmasa istalgan bo'sh o'rinni) tanlaydi va saqlangan yo'lovchini belgilaydi. Keyin
**"Joylarni band qilish"** tugmasini bosib, tasdiqlash sahifasida **to'xtaydi** va Telegramga xabar yuboradi.

> ⚠️ Skript **to'lov qilmaydi**: "Tasdiqlash" tugmasini bosmaydi, karta ma'lumotlarini kiritmaydi va
> parolingizni yozmaydi. Bron bo'lgach brauzer ochiq qoladi. To'lovni taymer tugashidan oldin o'zingiz qilasiz.

## 1. O'rnatish (Ubuntu)

> Mac'da ishlatish uchun: [docs/MAC.md](docs/MAC.md)

```bash
cd ~/Projects/Python/ticket_order
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chrome     # Google Chrome allaqachon o'rnatilgan bo'lsa shart emas; sudo so'rashi mumkin
```

Sozlamalar:

```bash
cp config.example.yaml config.yaml   # sana, vaqtlar, yo'lovchi nomi va h.k.
cp .env.example .env                 # TELEGRAM_BOT_TOKEN va TELEGRAM_CHAT_ID
```

`config.yaml`, `.env`, `chrome-profile/` (sessiya cookie'lari), `logs/` va `screenshots/` `.gitignore` faylida bor.

| Kalit | Ma'nosi |
|---|---|
| `from` / `to` | `"Toshkent"` / `"Urganch"` (aniq moslik, "Toshkent Shimoliy" tanlanmaydi) |
| `date` | `YYYY-MM-DD` |
| `target_times` | `["21:45", "00:20"]`, birinchisi ustuvor |
| `car_types` | `["PLASKARTLI"]`, `["KUPE"]` yoki ikkalasi. Tartib doim Plaskart → Kupe: Plaskartda mos o'rin bo'lsa Kupe ko'rilmaydi |
| `berths` | afzal o'rin: `["pastki"]` (toq raqamlar), `["tepa"]` (juft) yoki ikkalasi. Afzal o'rin topilmasa, boshqasi ham olinadi |
| `passenger_name` | saqlangan yo'lovchilar ro'yxatidagi nom |
| `poll_interval` | standart 5 s, **minimal 3 s** (kichigini skript qabul qilmaydi) |
| `poll_jitter` | har tekshiruvga 0..N s tasodifiy qo'shimcha, standart 2 |
| `max_per_minute` / `max_per_5min` | qidiruv so'rovlari limiti, standart 10 / 45. Sayt ~20 so'rov/min (4–5 daqiqada 70–85 ta) da HTTP 429 qaytaradi. 429 dan keyin bot 30 daqiqa ikki baravar sekin ishlaydi |
| `confirm_timeout` | tasdiqlash sahifasini kutish (s), standart 90 |
| `telegram_bot_token`, `telegram_chat_id` | bo'sh qolsa `.env` faylidan olinadi |

## 2. Telegram bot va chat_id

1. Telegramda **@BotFather** ga yozing, `/newbot` buyrug'ini bering, nom va username tanlang. U bergan
   tokenni (`123456:ABC...`) `.env` faylidagi `TELEGRAM_BOT_TOKEN=` ga yozing.
2. Yangi botingizni oching va unga istalgan xabar yuboring (masalan `/start`).
3. Brauzerda `https://api.telegram.org/bot<TOKEN>/getUpdates` manzilini oching. Javobdagi
   `"chat":{"id":123456789,...}` qiymatini `.env` faylidagi `TELEGRAM_CHAT_ID=` ga yozing.
4. Tekshirish:
   ```bash
   source .venv/bin/activate
   python -c "from ticket_bot.config import load_config; from ticket_bot.notifier import Notifier; c=load_config('config.yaml'); Notifier(c.telegram_bot_token,c.telegram_chat_id).send('test')"
   ```

## 3. Birinchi ishga tushirish (tizimga kirish)

```bash
python main.py --dry-run --date 2026-12-14 --times 21:45
```

### Botni asosiy Chrome'da yangi tabda ishlatish (tavsiya)

1. Chrome'da `chrome://extensions` ni oching, o'ng yuqorida **Developer mode** ni yoqing.
2. **Load unpacked** → loyihadagi `chrome-extension/` papkasini tanlang ("Bilet bot ulagichi" paydo bo'ladi).
3. Endi bot ishga tushganda asosiy Chrome'ingizda yangi tab ochadi va o'sha tabda ishlaydi.
   Bot ishlayotganda Chrome tepada *"Bilet bot ulagichi started debugging this browser"* degan sariq
   qatorni ko'rsatadi: bu normal. **Cancel** bossangiz bot o'sha tabni boshqara olmay qoladi.

Kengaytma faqat 127.0.0.1:9333 dagi bot bilan gaplashadi va faqat o'zi ochgan tabni boshqaradi.
Kengaytma o'rnatilmagan bo'lsa (yoki `TICKET_BOT_EXTENSION=off`), bot avvalgidek alohida oyna ochadi:

Chrome alohida profil (`./chrome-profile`) bilan ochiladi. Tizimga kirilmagan bo'lsa, skript login
sahifasini ochadi, Telegramga ogohlantirish yuboradi va **siz qo'lda kirguningizcha kutadi**. Keyingi
ishga tushirishlarda sessiya saqlanib qoladi.

### Yo'lovchi saqlangan yo'lovchilarda bo'lmasa

Panelda **"Yo'lovchi ma'lumotlari"** bo'limini oching: Familiya, Ism, Sharif (ixtiyoriy), tug'ilgan sana,
jins va pasport seriya-raqami (AA1234567). Bot avval saytdagi "saqlangan yo'lovchilar" ro'yxatidan qidiradi
(~8 s), topilmasa formani shu ma'lumotlar bilan o'zi to'ldiradi va sayt formani qabul qilganini tekshiradi.
Faqat "O'zbekiston passporti" / "O'zbekiston" qo'llab-quvvatlanadi. Ma'lumot `passenger.json` faylida
(faqat egasi o'qiy oladi, chmod 600) saqlanadi; maydonlarni bo'shatib boshlasangiz fayl o'chiriladi.

## 4. Ishlatish

```bash
# Sinov: hamma bosqich o'tadi, lekin "Joylarni band qilish" BOSILMAYDI
python main.py --dry-run --date 2026-12-14 --times 21:45

# Muammo bo'lsa: bosqichlarda Playwright Inspector ochiladi (page.pause) + batafsil log
python main.py --dry-run --date 2026-12-14 --times 21:45 --debug

# Haqiqiy kuzatuv (config.yaml: 30.12.2026, 21:45 / 00:20)
python main.py
```

Ctrl+C bilan to'xtatiladi.

## 4a. Veb-panel (brauzer orqali boshqarish)

```bash
source .venv/bin/activate
python web.py            # -> http://127.0.0.1:8765  (boshqa port: PORT=9000 python web.py)
```

Panelda yo'nalish, jo'nash sanasi va ism-familiyani kiritib **Boshlash** tugmasini bosasiz.
Vagon turi (Plaskartli / Kupe) va o'rin (Pastki / Tepa) checkbox'lar bilan tanlanadi.
"Qo'shimcha sozlamalar" ichida jo'nash vaqtlari, pastda esa sinov rejimi bor.
**Reys** bo'limida **Reyslarni yuklash** tugmasi tanlangan yo'nalish/sana bo'yicha barcha poyezdlarni ko'rsatadi
(Chrome qisqa vaqtga ochiladi). Kerakli reyslarni belgilang: belgilash tartibi = ustuvorlik. Plaskart/Kupe'si yo'q
poyezdlar (masalan faqat Biznes/Ekonom) tanlab bo'lmaydi. **Istalgan reys** belgilansa, bot barcha reyslarni,
keyin qo'shilganlarini ham kuzatadi. Terminaldan: `python main.py --list-trains --date 2026-12-30`.
Jonli log, tekshiruvlar soni va **To'xtatish** tugmasi ham panelda. Kiritilmagan maydonlar uchun `config.yaml` qiymatlari olinadi.
Panel faqat shu kompyuterda ochiladi (127.0.0.1): bot sizning Chrome va login sessiyangiz bilan ishlaydi.
Bir vaqtda faqat bitta bot ishlay oladi (terminal yoki panel).

## 4b. Doimiy ishga tushirish (systemd + nginx)

Panel systemd **user** servisi sifatida ishlaydi (Chrome ekranda ochilishi uchun sizning desktop sessiyangizda).
Kompyuterga kirganingizda avtomatik ishga tushadi. Fayllar `deploy/` papkasida.

```bash
# Servis (bir marta)
cp deploy/ticket-panel.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now ticket-panel

# nginx (bir marta) -> http://ticket.lo (faqat shu kompyuterdan)
sudo cp deploy/ticket_order.nginx.conf /etc/nginx/sites-available/ticket_order.conf
sudo ln -sf /etc/nginx/sites-available/ticket_order.conf /etc/nginx/sites-enabled/ticket_order.conf
echo "127.0.0.1 ticket.lo" | sudo tee -a /etc/hosts
sudo nginx -t && sudo systemctl reload nginx

# Boshqarish
systemctl --user status ticket-panel
systemctl --user restart ticket-panel      # kod o'zgargandan keyin
journalctl --user -u ticket-panel -f       # log (bot logi: logs/bot.log)
```

Servis to'xtatilsa, ishlayotgan bot va Chrome ham yopiladi.

## 5. Ish tartibi

1. **Kirish tekshiruvi**: o'ng yuqorida "KIRISH" ko'rinsa, siz kirguningizcha kutadi.
2. **Qidiruv**: "Qayerdan", "Qayerga" va sana to'ldiriladi, keyin "Izlash" bosiladi (sahifa to'liq qayta yuklanadi).
3. **Kuzatuv**: har `poll_interval`+tasodifiy soniyada kun tabi (masalan "Chor 30 dek") bosiladi. Bu
   `POST /api/v3/handbook/trains/list` so'rovini yuboradi va ro'yxat sahifa qayta yuklanmasdan yangilanadi.
   Keyin "Ketish HH:MM" kartochkasida "Poyezdni tanlash" bor-yo'qligi tekshiriladi.
4. **Vagon/o'rin**: belgilangan vagon turlari tartib bilan (Plaskart → Kupe). Har bir turda avval afzal
   o'rin ("Faqat pastki" yoki "Faqat tepasi" filtri bilan) barcha vagonlarda qidiriladi, keyin ikkinchi o'rin turi.
   Toq raqam = pastki, juft = tepa. O'rin tanlangach "Davom etish" bosiladi.
5. **Yo'lovchi**: "saqlangan yo'lovchilar" ro'yxatidan ism tanlanadi. Sug'urta va "Yashil chipta" belgisi olib tashlanadi.
6. **Band qilish** (`--dry-run`da yo'q): "Joylarni band qilish" bosiladi va tasdiqlash sahifasi
   ("Tasdiqlash" tugmasi bilan) ochilishi kutiladi.
7. **Xabar**: Telegramga poyezd, vaqt, vagon, o'rin, narx, taymer va "to'lovni tez qiling" yuboriladi.

Joy boshqa odamga ketib qolsa yoki biror bosqichda xato chiqsa, skript qidiruvga qaytib kuzatuvni davom ettiradi.
CAPTCHA, HTTP 403/429 yoki noodatiy sahifa chiqsa, Telegramga xabar yuboradi va siz muammoni
brauzerda hal qilguningizcha kutadi. CAPTCHA'ni o'zi yechishga urinmaydi.

## 6. Log va tuzatish

- `logs/bot.log`: vaqt, tekshiruv raqami, har poyezd holati (BOR/yoq), xatolar.
- `screenshots/`: xato bo'lganda skrinshot (`.png`) va sahifa HTML'i (`.html`).
- `--debug`: qidiruv natijalari, vagon sahifasi va yo'lovchi formasida `page.pause()` chaqiriladi.
  Ochilgan Playwright Inspector'da **Pick locator** orqali elementni tanlab, to'g'ri selektorni ko'rish mumkin.
  Davom ettirish uchun **Resume** tugmasini bosing.

Saytning HTML tuzilmasi oldindan to'liq ma'lum emas edi. Shuning uchun elementlar matn va rol bo'yicha
qidiriladi (`get_by_role`, `get_by_text`, "Ketish HH:MM" bo'yicha kartochka). Bo'sh va band o'rinlar
CSS class, `disabled` atributi yoki rang (ko'k yoki kulrang) bo'yicha ajratiladi. Biror element topilmasa,
`screenshots/` dagi oxirgi `.png` + `.html` fayllarini va `logs/bot.log` oxirini yuboring, selektorni tuzatib beraman.
