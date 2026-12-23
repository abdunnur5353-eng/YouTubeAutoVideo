"""Ilova ikonkasini (assets/icon.ico, icon.png) yaratadi. build_exe.bat avtomatik chaqiradi."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "assets"
OUT.mkdir(exist_ok=True)
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([20, 20, S - 20, S - 20], radius=210, fill=(15, 21, 36, 255))
d.rounded_rectangle([20, 20, S - 20, S - 20], radius=210, outline=(224, 178, 82, 255), width=18)
# noir yo'llar
for x in range(-S, S * 2, 150):
    d.polygon([(x, 0), (x + 56, 0), (x + 56 - S // 2, S), (x - S // 2, S)], fill=(255, 255, 255, 10))
# lupa
cx, cy, r = 430, 430, 230
d.line([(cx + r * 0.72, cy + r * 0.72), (cx + r * 1.55, cy + r * 1.55)], fill=(224, 178, 82, 255), width=96)
d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(40, 90, 130, 255), outline=(224, 178, 82, 255), width=60)
d.arc([cx - r * 0.7, cy - r * 0.7, cx + r * 0.7, cy + r * 0.7], 200, 262, fill=(255, 255, 255, 190), width=26)
# kichik "play" uchburchagi lupa ichida
d.polygon([(cx - 55, cy - 80), (cx - 55, cy + 80), (cx + 85, cy)], fill=(240, 238, 232, 255))
img.resize((512, 512), Image.LANCZOS).save(OUT / "icon.png")
img.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("ikonka tayyor:", OUT / "icon.ico")
