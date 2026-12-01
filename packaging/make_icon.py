# -*- coding: utf-8 -*-
"""生成 packaging/icon.ico（绿色圆角方块 + 白字「墨」）。

需要 Pillow：``pip install pillow``，然后：

    python packaging/make_icon.py

只有在想换图标时才需要跑一次；仓库里已经带着生成好的 icon.ico / icon.png。
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
SIZE = 512
#: Windows 自带的中文字体；换机器时若没有，可改成任意支持中文的 ttf/ttc
FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)


def load_font(size: int):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise SystemExit("找不到可用的中文字体，请在 FONT_CANDIDATES 里补一个路径。")


def main() -> None:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([16, 16, SIZE - 16, SIZE - 16], radius=112, fill=(62, 142, 99, 255))

    font = load_font(300)
    text = "墨"
    bbox = draw.textbbox((0, 0), text, font=font)
    width, height = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(
        ((SIZE - width) / 2 - bbox[0], (SIZE - height) / 2 - bbox[1] - 12),
        text,
        font=font,
        fill=(255, 255, 255, 255),
    )

    ico_path = OUT / "icon.ico"
    img.save(
        ico_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    img.resize((256, 256)).save(OUT / "icon.png")
    print("saved:", ico_path)


if __name__ == "__main__":
    main()
