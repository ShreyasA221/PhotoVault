"""Draw the placeholder app icon: photolib/ui/assets/app.png (window) and app.ico (the exe).

Run once: .venv\\Scripts\\python packaging\\make_icon.py. To use your own icon, replace those
two files (a 512x512 PNG, and an .ico holding 16-256 px sizes) instead.
"""

from pathlib import Path

from PIL import Image, ImageDraw

ACCENT = (96, 205, 255)
BG = (32, 32, 32)
OUT = Path(__file__).resolve().parents[1] / "photolib" / "ui" / "assets"


def draw(size: int = 1024) -> Image.Image:
    s = size / 24  # drawn on the 24-unit grid of the app's icon glyphs
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=5 * s, fill=BG)
    w = round(1.6 * s)
    # photo frame
    d.rounded_rectangle([4 * s, 6 * s, 20 * s, 18 * s], radius=2.2 * s, outline=ACCENT, width=w)
    # sun
    d.ellipse([7.4 * s, 8.4 * s, 10.6 * s, 11.6 * s], fill=ACCENT)
    # hills
    d.line([(5 * s, 17 * s), (10.5 * s, 12 * s), (13.5 * s, 14.6 * s), (15.5 * s, 12.6 * s), (19 * s, 16.2 * s)],
           fill=ACCENT, width=w, joint="curve")
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    big = draw()
    big.resize((512, 512), Image.LANCZOS).save(OUT / "app.png")
    big.save(OUT / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT / "app.png", "and", OUT / "app.ico")


if __name__ == "__main__":
    main()
