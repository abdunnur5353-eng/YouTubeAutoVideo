# YouTube Auto Video: bitta dastur, kompyuter uchun ilova

Mavzu yozasiz, dastur ssenariy yozadi, ovozlashtiradi, rasmlarni yaratadi, montaj qiladi va tayyor `.mp4` beradi. Ikki yo'nalish bor:

**1.4.0 yangilanishi:** Detective Quiz Studio endi Detective Quiz, Funny Quiz va Story/Stickman/Horror uchun 5 bosqichli generatsiya, davom ettiriladigan bloklar, media boshqaruvi va montaj/eksport manifestlarini qo'llab-quvvatlaydi.

**1.4.1 tuzatishi:** Gemini/API kalitini tekshirishda 500 xatoga olib kelgan manager imzosi mos kelmasligi tuzatildi.

**1.4.2 yangilanishi:** Gemini 3.8 Flash standart model bo'ldi; 1.4.1 va undan oldingi standart 2.5 Flash sozlamalari yangilanishda avtomatik ko'chiriladi.

**1.4.3 tuzatishi:** Ilova ichidagi yangilanish yuklanishida foiz ko'rsatiladi; uzoq vaqt javob kelmasa xato chiqaradi va qisman yuklangan faylni tozalaydi.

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
Yuklash vaqtida foiz/MB ko'rsatiladi; server 45 soniya javob bermasa yoki yuklash 20 daqiqadan oshsa, aniq xato chiqadi va qisman fayl tozalanadi.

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

### DETECTIVE QUIZ STUDIO
Yon menyudagi **Quiz Studio** yangi 5 bosqichli ishlab chiqarish oqimini ochadi:

1. **Sozlamalar** — mavzu, Detective/Funny/Story yo'nalishi, savollar yoki davomiylik, qiyinlik, til, vizual uslub va aspect ratio.
2. **Promptlar** — bloklab generatsiya, ovoz matni, sahna rasm promptlari va tahrirlash. Detective/Funny savollari to'rtta variant bilan yaratiladi va mustaqil mantiq/fakt tekshiruvdan o'tadi.
3. **Media** — mavjud image API zanjiri bilan sahna fonlarini yaratish yoki PNG/JPG/WebP/MP4/WebM/MOV fayllarini yuklash. Har bir asset `pending/generated/uploaded/failed` holatida saqlanadi.
4. **Montaj** — sahna vaqt jadvali, kamera harakati, o'tishlar, TTS yo'riqnomalari va vaqt/ovoz balandligi ko'rsatilgan sound effect'lar.
5. **Eksport** — to'liq JSON/TXT paket, narration, image prompts, voiceover/TTS matni va FFmpeg/render worker uchun timeline manifest.

Gemini kalitini **Sozlamalar → API kalitlar** orqali qo'shing va **Tekshirish** tugmasini bosing. Kalit backend sozlamalarida saqlanadi; frontend faqat mavjudligi va maskalangan qiymatni ko'radi. API kalit bo'lmasa, generatsiya boshlanmaydi. Kalitlar bir nechta bo'lsa, mavjud KeyManager limit/vaqtinchalik xatolarda model va provayderlarni navbatma-navbat sinaydi. Studio Gemini so'rovlarini kichik bloklarga ajratadi, har blokdan keyin loyiha holatini lokal saqlaydi va yarim qolgan generatsiyani **Davom ettirish** bilan tiklaydi.

Google Gemini bepul tarif limitlari model va akkauntga qarab farq qiladi. Studio lokal, per-key himoya sifatida standart `5 RPM / 20,000 taxminiy TPM / 20 RPD` hisoblagichini `%LOCALAPPDATA%\YouTubeAutoVideo\data\studio_rate_limits.json` da saqlaydi. Zarur bo'lsa server ishga tushishidan oldin `YAV_GEMINI_RPM`, `YAV_GEMINI_TPM`, `YAV_GEMINI_RPD` environment variable'larini o'rnating. Bu mahalliy himoya Google'ning haqiqiy quota'sini kafolatlamaydi; provider qaytargan `429/503` va `Retry-After` javobi ustun. 120 kadrgacha bo'lgan hikoya API'ga 10 kadrli bloklarda yuboriladi; rasm promptlari esa eksportda `001–040`, `041–080`, `081–120` bloklariga guruhlanadi. Loyiha va tayyor bloklar `%LOCALAPPDATA%\YouTubeAutoVideo\projects\_studio\` da qoladi.

AI rasm yaratish tugmasi bosilganda scene promptlari mavjud rasm xizmatlariga yuboriladi; Internet va provayder mavjudligiga bog'liq. Barcha rasm generatsiyasi tugagach, media holati va xatolar sahna bo'yicha ko'rinadi. Eksport timeline/manifest va TTS ko'rsatmalarini beradi, ammo alohida Quiz Studio oqimi o'zi yakuniy MP4 render qilmaydi.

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
  studio.py           uch yo'nalishli quiz/story generatsiyasi, quota guard, media va eksport
  noir.py             detektiv kartalar (Pillow)
  tts.py              Edge-TTS, Gemini ovozi, taymer tovushlari
  video.py            montaj: o'tishlar, subtitr, musiqa, ovoz me'yori
  flow_automation.py  Google Flow (Playwright)
  images.py, stickman.py, keys.py, settings.py
build_exe.bat, YouTubeAutoVideo.spec, installer.iss, make_icon.py   .exe va o'rnatuvchi yig'ish
run_desktop.bat, run.bat                                            yig'masdan ishga tushirish
tests/test_studio.py                                                 studio oqimi va resume sinovlari
```

## Muammolar
- **Oyna ochilmadi, brauzerda ochildi**: WebView2 yo'q. [Microsoft WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) ni o'rnating.
- **Xato bo'lsa**: `%LOCALAPPDATA%\YouTubeAutoVideo\data\app.log` (ilova), yoki dasturdagi log paneli.
- **Subtitr chiqmayapti**: log'da "subtitles filtri yo'q" ogohlantirishi bo'lsa, `winget install Gyan.FFmpeg` bilan to'liq FFmpeg o'rnating.
- **API kalitlar** `data/settings.json` da oddiy matn ko'rinishida saqlanadi (faqat sizning kompyuteringizda).
