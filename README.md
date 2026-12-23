# YouTube Auto Video: bitta dastur, kompyuter uchun ilova

Mavzu yozasiz, dastur ssenariy yozadi, ovozlashtiradi, rasmlarni yaratadi, montaj qiladi va tayyor `.mp4` beradi. Ikki yo'nalish bor:

- **📖 Hikoya / tushuntirish**: oddiy uzun videolar.
- **🕵️ Detektiv viktorina**: keys, 4 gumondor, 3 dalil, taymer, aybdor va isbot.

Tillar: O'zbekcha, English, Español. Ovoz: Edge-TTS yoki Gemini (Gemini API kalit bilan).

## Ishga tushirish (3 yo'l)

| Yo'l | Qanday |
|---|---|
| **Tayyor ilova** | `build_exe.bat` ni bir marta ishga tushiring → `dist\YouTubeAutoVideo\YouTubeAutoVideo.exe` |
| **O'rnatuvchi** | Inno Setup 6 o'rnatilgan bo'lsa, `build_exe.bat` o'zi `Output\YouTubeAutoVideo-Setup.exe` ham yig'adi |
| **Yig'masdan** | `run_desktop.bat` (o'z oynasida ochiladi) yoki `run.bat` (brauzerda) |

Python 3.10–3.13 kerak (faqat yig'ish va yig'masdan ishga tushirish uchun; tayyor `.exe` uchun Python shart emas).

### .exe yig'ish
1. python.org dan Python o'rnating ("Add Python to PATH" belgisi bilan).
2. Papkada `build_exe.bat` ni ikki marta bosing. Virtual muhit yaratadi, kutubxonalarni o'rnatadi, ikonka yasaydi va PyInstaller bilan `.exe` yig'adi (5–10 daqiqa).
3. Tayyor papka: `dist\YouTubeAutoVideo\`. Uni butunlay istalgan kompyuterga ko'chirish mumkin (ichidagi `YouTubeAutoVideo.exe` ni oching).
4. Oddiy `Setup.exe` kerak bo'lsa, [Inno Setup 6](https://jrsoftware.org/isinfo.php) ni o'rnatib, `build_exe.bat` ni qayta ishga tushiring.

Ilova ma'lumotlari (sozlamalar, loyihalar, log) `%LOCALAPPDATA%\YouTubeAutoVideo\` ichida saqlanadi. Yangi versiya o'rnatilsa ham, kalitlar va videolar yo'qolmaydi.

Eslatmalar:
- Oyna Microsoft Edge WebView2 dan foydalanadi (Windows 10/11 da odatda bor). Bo'lmasa, ilova o'zi brauzerda ochiladi.
- Imzolanmagan `.exe` ni Windows SmartScreen yoki antivirus birinchi marta ogohlantirishi mumkin ("Qo'shimcha ma'lumot → Baribir ishga tushirish").
- Dastur bir vaqtda bitta nusxada ishlaydi.

## Foydalanish

### Video yaratishning ikki oddiy usuli
1. **AI prompt + o'zim montaj qilaman**: mavzuni kiriting, dastur 20 ta ovoz matni va inglizcha rasm promptini beradi. `video-prompts-20.txt` ni yuklab oling, rasmlarni `001`–`020` tartibida bitta papkaga joylang, ovoz faylini tanlang va montajni boshlang. Gemini/Edge ovozini ham tanlash mumkin.
2. **To'liq AI video**: mavzu, til, ovozni tanlang. Dastur AI ssenariy, ovoz, rasm generatsiyasi va montajni bajaradi. Tasvir xizmati va API kalitlari Sozlamalarda sozlanadi.

AI ssenariy/prompt yaratish yoki to'liq AI rejimi uchun avval **Sozlamalar** dan Gemini, Groq yoki OpenRouter API kalitini qo'shing. Tayyor video oynada ko'rinadi; uni yuklab olishingiz yoki papkada ko'rsatishingiz mumkin.

### Rasm rejimlari
- **Rejim 1**: lokal (stickman yoki noir kartalar), internet kerak emas.
- **Rejim 2**: bepul AI API zanjiri (Cloudflare → Pollinations → AI Horde).
- **Rejim 3**: Google Flow. Gmail va parolni asosiy oynada kiriting, dastur o'zi kiradi (har bir Gmail uchun alohida Chrome profili). Promptlar 20 tadan bitta xabarda beriladi, rasmlar `0001, 0002, ...` tartibida saqlanadi. Google tasdiqlash so'rasa, ochilgan Chrome oynasida o'zingiz tasdiqlang. Flow uchun Google Chrome o'rnatilgan bo'lishi kerak.

### Montaj
- **O'tishlar**: aralash (slide, fade, doira, oq chaqnash...), yumshoq, dinamik yoki kesish.
- **Fon musiqasi**: avto (ambient, mualliflik huquqi muammosiz) yoki o'z faylingiz. Musiqa ovoz paytida o'zi pasayadi.
- **Ovoz**: YouTube me'yoriga (-16 LUFS) keltiriladi, boshida va oxirida yumshoq so'nadi.
- **Subtitr**: so'zma-so'z "pop" yoki aytilayotgan so'z oltin rangda ajralib turadigan iboralar.

### Ilova ichida yangilanish
Dastur ochilganda, sozlangan manifest manzilidan yangi versiyani tekshiradi. Yangilanish topilsa, tepada bildirishnoma paydo bo'ladi va **Yuklab o'rnatish** tugmasi o'rnatish faylini yuklab, tekshirgach yangilashni boshlaydi.

Manifest uchun HTTPS JSON fayl:

```json
{
  "version": "1.2.0",
  "url": "https://example.com/YouTubeAutoVideo-Setup.exe",
  "sha256": "64-belgili SHA-256",
  "notes": "Yangilanish haqida qisqa ma'lumot"
}
```

Manzilni ilovaning o'ng panelidagi **Ilova yangilanishi** bo'limiga kiriting. Xavfsizlik uchun faqat HTTPS va 500 MB gacha bo'lgan `.exe` yuklanadi; `sha256` berilsa, fayl ruxsatdan oldin tekshiriladi.

### Detektiv viktorina
Sozlamalar: keyslar soni (1–8), o'ylash vaqti (3–30 s), qiyinlik. Har bir keys yozilgach, alohida so'rov uni javobsiz yechib ko'radi; boshqa aybdor chiqsa, keys qayta yoziladi. Taymer tik-tak tovushi bilan hisoblaydi.

### Gemini ovozi
Ovozlar ro'yxatida "Gemini ..." ni tanlang. Bepul tarifda kunlik so'rovlar kam, shuning uchun gaplar 10 tadan guruhlab yuboriladi. Limit tugasa, tayyor qismlar saqlanadi va ertasi kuni "Davom ettirish" davom ettiradi.

## Fayllar

```
desktop.py            ilovaning kirish nuqtasi (ichki server + o'z oynasi)
app.py                FastAPI server (API)
config.py             sozlamalar va yo'llar (ilova/.exe rejimini biladi)
static/index.html     interfeys
core/
  pipeline.py         butun jarayon: ssenariy → ovoz → rasm → montaj
  script.py           hikoya ssenariysi (LLM)
  detective.py        detektiv keyslar, tekshiruv, segmentlar
  noir.py             detektiv kartalar (Pillow)
  tts.py              Edge-TTS, Gemini ovozi, taymer tovushlari
  video.py            montaj: o'tishlar, subtitr, musiqa, ovoz me'yori
  flow_automation.py  Google Flow (Playwright)
  images.py, stickman.py, keys.py, settings.py
build_exe.bat, YouTubeAutoVideo.spec, installer.iss, make_icon.py   .exe va o'rnatuvchi yig'ish
run_desktop.bat, run.bat                                            yig'masdan ishga tushirish
```

## Muammolar
- **Oyna ochilmadi, brauzerda ochildi**: WebView2 yo'q. [Microsoft WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) ni o'rnating.
- **Xato bo'lsa**: `%LOCALAPPDATA%\YouTubeAutoVideo\data\app.log` (ilova), yoki dasturdagi log paneli.
- **Subtitr chiqmayapti**: log'da "subtitles filtri yo'q" ogohlantirishi bo'lsa, `winget install Gyan.FFmpeg` bilan to'liq FFmpeg o'rnating.
- **API kalitlar** `data/settings.json` da oddiy matn ko'rinishida saqlanadi (faqat sizning kompyuteringizda).
