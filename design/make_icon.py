"""GN Monitor 아이콘 생성: 겹쳐진 모니터와 태블릿 + 넘어가는 커서."""
import os

from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 1024
TOP, BOTTOM = (99, 102, 241), (14, 165, 233)   # 인디고 -> 하늘색


def gradient(size, a, b):
    g = Image.new("RGBA", (64, 64))
    px = g.load()
    for y in range(64):
        for x in range(64):
            t = (x + y) / 126
            px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3)) + (255,)
    return g.resize((size, size), Image.BICUBIC)


def art():
    """투명 배경 위의 그림 (1024 좌표, 가운데 약 70% 사용)."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    def shadow(box, radius):
        layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(layer).rounded_rectangle([box[0], box[1] + 18, box[2], box[3] + 18], radius, fill=(15, 23, 65, 110))
        img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(20)))

    d = ImageDraw.Draw(img)
    # 모니터
    shadow((150, 215, 760, 625), 52)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([150, 215, 760, 625], 52, fill=(255, 255, 255, 255))
    d.rounded_rectangle([188, 253, 722, 587], 26, fill=(30, 41, 89, 255))
    d.rounded_rectangle([420, 620, 490, 720], 14, fill=(255, 255, 255, 255))
    d.rounded_rectangle([320, 700, 590, 748], 24, fill=(255, 255, 255, 255))
    # 태블릿
    shadow((545, 430, 885, 815), 48)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([545, 430, 885, 815], 48, fill=(255, 255, 255, 255))
    screen = gradient(S, (45, 212, 191), (14, 165, 233))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([575, 465, 855, 780], 24, fill=255)
    img.paste(screen, (0, 0), mask)
    d = ImageDraw.Draw(img)
    # 커서
    ox, oy, k = 612, 520, 9.6
    pts = [(0, 0), (0, 19), (4.6, 15), (7.6, 21.6), (11.4, 19.9), (8.4, 13.4), (14.4, 13.4)]
    poly = [(ox + x * k, oy + y * k) for x, y in pts]
    d.line(poly + [poly[0], poly[1]], fill=(30, 41, 89, 255), width=30, joint="curve")
    d.polygon(poly, fill=(255, 255, 255, 255))
    return img


def main():
    fg = art()
    # Windows: 둥근 사각 배경 위에 그림을 조금 키워서
    tile = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([24, 24, S - 24, S - 24], 224, fill=255)
    tile.paste(gradient(S, TOP, BOTTOM), (0, 0), mask)
    big = fg.resize((int(S * 1.14),) * 2, Image.LANCZOS)
    off = (S - big.width) // 2
    tile.alpha_composite(big.crop((-off, -off, -off + S, -off + S)))
    tile.save(os.path.join(ROOT, "design", "icon.png"))
    tile.save(os.path.join(ROOT, "app", "icon.ico"), sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    tile.resize((64, 64), Image.LANCZOS).save(os.path.join(ROOT, "app", "icon64.png"))

    # Android 적응형 아이콘: 108dp(432px) 중 가운데 72dp 만 확실히 보인다
    res = os.path.join(ROOT, "android", "res")
    for folder in ("drawable-xxxhdpi", "mipmap-anydpi-v26", "drawable"):
        os.makedirs(os.path.join(res, folder), exist_ok=True)
    inner = fg.resize((360, 360), Image.LANCZOS)
    canvas = Image.new("RGBA", (432, 432), (0, 0, 0, 0))
    canvas.alpha_composite(inner, (36, 36))
    canvas.save(os.path.join(res, "drawable-xxxhdpi", "ic_foreground.png"))
    with open(os.path.join(res, "drawable", "ic_background.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n'
                '<shape xmlns:android="http://schemas.android.com/apk/res/android">\n'
                '    <gradient android:angle="315" android:startColor="#6366F1" android:endColor="#0EA5E9" />\n'
                '</shape>\n')
    with open(os.path.join(res, "mipmap-anydpi-v26", "ic_launcher.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n'
                '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
                '    <background android:drawable="@drawable/ic_background" />\n'
                '    <foreground android:drawable="@drawable/ic_foreground" />\n'
                '</adaptive-icon>\n')
    print("ok")


if __name__ == "__main__":
    main()
