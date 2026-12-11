#!/usr/bin/env python3
"""Render a transparent Chinese caption PNG.

macOS 使用 CoreText / CoreGraphics 原生渲染（保持原有行为与像素结果）；
其他平台（Windows / Linux）使用 Pillow 渲染，复用同一套尺寸、字号、行宽与配色，
使同一份剪辑计划可以跨平台出片。
"""

import sys
from pathlib import Path

STYLES = {
    "caption": {
        "width": 640,
        "font_size": 42,
        "line_width": 15,
        "line_height": 55,
        "foreground": (1.0, 1.0, 1.0, 1.0),
        "background": (0.03, 0.03, 0.03, 0.68),
        "minimum_height": 110,
    },
    "price": {
        "width": 640,
        "font_size": 40,
        "line_width": 20,
        "line_height": 52,
        "foreground": (1.0, 0.86, 0.24, 1.0),
        "background": (0.06, 0.04, 0.02, 0.88),
        "minimum_height": 170,
    },
    "cta": {
        "width": 640,
        "font_size": 36,
        "line_width": 22,
        "line_height": 48,
        "foreground": (0.87, 0.96, 0.42, 1.0),
        "background": (0.03, 0.03, 0.03, 0.90),
        "minimum_height": 110,
    },
}


def wrap_text(text, width=15):
    punctuation = "，。！？；：、,.!?;:"
    chunks = []
    paragraphs = str(text or "").strip().splitlines() or [""]
    for paragraph in paragraphs:
        remaining = paragraph.strip()
        if not remaining:
            chunks.append("")
            continue
        while remaining:
            if len(remaining) <= width:
                chunks.append(remaining)
                break
            cut = width
            for index in range(width, max(6, width - 5), -1):
                if remaining[index - 1] in punctuation:
                    cut = index
                    break
            chunks.append(remaining[:cut])
            remaining = remaining[cut:]
    return chunks


# ---------------------------------------------------------------- macOS 原生
if sys.platform == "darwin":
    import ctypes

    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    ct = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreText.framework/CoreText")
    imageio = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ImageIO.framework/ImageIO")

    c_void = ctypes.c_void_p
    c_float = ctypes.c_double

    cf.CFStringCreateWithCString.restype = c_void
    cf.CFStringCreateWithCString.argtypes = [c_void, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFDictionaryCreate.restype = c_void
    cf.CFDictionaryCreate.argtypes = [c_void, ctypes.POINTER(c_void), ctypes.POINTER(c_void), ctypes.c_long, c_void, c_void]
    cf.CFAttributedStringCreate.restype = c_void
    cf.CFAttributedStringCreate.argtypes = [c_void, c_void, c_void]
    cf.CFURLCreateFromFileSystemRepresentation.restype = c_void
    cf.CFURLCreateFromFileSystemRepresentation.argtypes = [c_void, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]
    cf.CFRelease.argtypes = [c_void]

    cg.CGColorSpaceCreateDeviceRGB.restype = c_void
    cg.CGBitmapContextCreate.restype = c_void
    cg.CGBitmapContextCreate.argtypes = [c_void, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t, c_void, ctypes.c_uint32]
    cg.CGContextSetRGBFillColor.argtypes = [c_void, c_float, c_float, c_float, c_float]
    cg.CGContextFillRect.argtypes = [c_void, ctypes.c_double * 4]
    cg.CGContextSetTextPosition.argtypes = [c_void, c_float, c_float]
    cg.CGBitmapContextCreateImage.restype = c_void
    cg.CGBitmapContextCreateImage.argtypes = [c_void]
    cg.CGColorCreateGenericRGB.restype = c_void
    cg.CGColorCreateGenericRGB.argtypes = [c_void, c_float, c_float, c_float, c_float]

    ct.CTFontCreateWithName.restype = c_void
    ct.CTFontCreateWithName.argtypes = [c_void, c_float, c_void]
    ct.CTLineCreateWithAttributedString.restype = c_void
    ct.CTLineCreateWithAttributedString.argtypes = [c_void]
    ct.CTLineGetTypographicBounds.restype = c_float
    ct.CTLineGetTypographicBounds.argtypes = [c_void, c_void, c_void, c_void]
    ct.CTLineDraw.argtypes = [c_void, c_void]

    imageio.CGImageDestinationCreateWithURL.restype = c_void
    imageio.CGImageDestinationCreateWithURL.argtypes = [c_void, c_void, ctypes.c_size_t, c_void]
    imageio.CGImageDestinationAddImage.argtypes = [c_void, c_void, c_void]
    imageio.CGImageDestinationFinalize.restype = ctypes.c_bool
    imageio.CGImageDestinationFinalize.argtypes = [c_void]

    def cf_string(text):
        return cf.CFStringCreateWithCString(None, text.encode("utf-8"), 0x08000100)

    def draw_native(output, style, lines, width, height, bottom, line_height):
        color_space = cg.CGColorSpaceCreateDeviceRGB()
        context = cg.CGBitmapContextCreate(None, width, height, 8, width * 4, color_space, 1)
        if not context:
            raise RuntimeError("无法创建字幕画布")

        font_name = cf_string("PingFang SC")
        font = ct.CTFontCreateWithName(font_name, style["font_size"], None)
        foreground = cg.CGColorCreateGenericRGB(*style["foreground"])
        font_key = c_void.in_dll(ct, "kCTFontAttributeName").value
        color_key = c_void.in_dll(ct, "kCTForegroundColorAttributeName").value
        keys = (c_void * 2)(font_key, color_key)
        values = (c_void * 2)(font, foreground)
        attributes = cf.CFDictionaryCreate(None, keys, values, 2, None, None)

        total_height = line_height * len(lines)
        cg.CGContextSetRGBFillColor(context, *style["background"])
        cg.CGContextFillRect(context, (ctypes.c_double * 4)(8, max(2, bottom - 10), width - 16, min(height - 4, total_height + 20)))

        for index, line_text in enumerate(reversed(lines)):
            string = cf_string(line_text)
            attributed = cf.CFAttributedStringCreate(None, string, attributes)
            line = ct.CTLineCreateWithAttributedString(attributed)
            line_width = ct.CTLineGetTypographicBounds(line, None, None, None)
            x = max(12, (width - line_width) / 2)
            y = bottom + index * line_height + 9
            cg.CGContextSetTextPosition(context, x, y)
            ct.CTLineDraw(line, context)
            cf.CFRelease(line)
            cf.CFRelease(attributed)
            cf.CFRelease(string)

        image = cg.CGBitmapContextCreateImage(context)
        output_bytes = str(Path(output).resolve()).encode("utf-8")
        url = cf.CFURLCreateFromFileSystemRepresentation(None, output_bytes, len(output_bytes), False)
        png_type = cf_string("public.png")
        destination = imageio.CGImageDestinationCreateWithURL(url, png_type, 1, None)
        imageio.CGImageDestinationAddImage(destination, image, None)
        if not imageio.CGImageDestinationFinalize(destination):
            raise RuntimeError("字幕图片写入失败")

        for item in (destination, png_type, url, image, attributes, foreground, font, font_name, context, color_space):
            cf.CFRelease(item)


# ------------------------------------------------------- Windows / Linux 后备
FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)


def _load_font(size):
    from PIL import ImageFont

    for path in FONT_CANDIDATES:
        try:
            if Path(path).exists():
                return ImageFont.truetype(path, size, index=0)
        except OSError:
            continue
    return ImageFont.load_default(size)


def draw_pillow(output, style, lines, width, height, bottom, line_height):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    drawer = ImageDraw.Draw(image)
    font = _load_font(style["font_size"])
    total_height = line_height * len(lines)

    background = tuple(int(round(channel * 255)) for channel in style["background"])
    drawer.rectangle(
        [8, max(2, bottom - 10), width - 8, min(height - 4, bottom - 10 + total_height + 20)],
        fill=background,
    )

    foreground = tuple(int(round(channel * 255)) for channel in style["foreground"])
    for index, line_text in enumerate(reversed(lines)):
        if not line_text:
            continue
        left, _, right, _ = drawer.textbbox((0, 0), line_text, font=font)
        x = max(12, (width - (right - left)) / 2) - left
        y = bottom + index * line_height + 9
        drawer.text((x, y), line_text, font=font, fill=foreground)

    image.save(output)


def render(output, kind, text):
    if kind not in STYLES:
        raise ValueError("不支持的字幕卡片类型")
    style = STYLES[kind]
    lines = wrap_text(text, style["line_width"])
    if not lines or not any(line for line in lines):
        raise ValueError("字幕卡片不能为空")

    line_height = style["line_height"]
    total_height = line_height * len(lines)
    width = style["width"]
    height = max(style["minimum_height"], total_height + 36)
    bottom = (height - total_height) / 2

    if sys.platform == "darwin":
        draw_native(output, style, lines, width, height, bottom, line_height)
    else:
        draw_pillow(output, style, lines, width, height, bottom, line_height)


if __name__ == "__main__":
    if len(sys.argv) < 4:
        raise SystemExit("usage: render_caption.py <output.png> <caption|price|cta> <text>")
    render(sys.argv[1], sys.argv[2], sys.argv[3])
