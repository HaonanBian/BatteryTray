"""Render the three styles at notification-area sizes."""

from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont
# pystray saves PNG-backed ICO files. Register both encoders before the
# first tray thread saves an image, so Pillow needn't load every format.
from PIL import IcoImagePlugin, PngImagePlugin  # noqa: F401

from ..icon import _solid_device, build_device_icon, effective_tray_theme

ACCENTS = (
    ("#0766CF", "#84BEFF"), ("#007369", "#65DBBF"),
    ("#B43660", "#FFA1B7"), ("#7250C8", "#C2A7FF"),
    ("#965419", "#FFBD7A"), ("#465568", "#CFDAEF"),
)


@lru_cache(maxsize=4)
def _font(size):
    try:
        return ImageFont.truetype("segoeuib.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def tray_image(config, device):
    theme = effective_tray_theme(config.tray_theme)
    if not device:
        return build_device_icon("device", None, connected=False, tray_theme=theme)
    if config.style == 0:
        return build_device_icon(device.kind, device.percent, device.charging,
                                 device.connected, tray_theme=theme)

    dark = theme == "dark"
    ink = "#F5F7FC" if dark else "#17202D"
    track = "#424752" if dark else "#EDF0F4"
    hue = ACCENTS[config.seed if config.custom else config.theme][dark]
    if config.custom:
        hue = (config.night if dark else config.day)[0] or hue
    pct = device.percent if device.connected else None
    if pct is None:
        hue = "#818897"
    elif not device.charging and pct <= config.low_battery_threshold:
        hue = "#FF938B" if dark else "#C22D2E"
    elif pct == 100:
        hue = "#6DE2AD" if dark else "#06764F"

    image = Image.new("RGBA", (256, 256))
    pen = ImageDraw.Draw(image)
    if config.style == 1:
        box = (10, 10, 246, 246)
        pen.ellipse(box, outline=track, width=16)
        if pct:
            pen.arc(box, -90, -90 + 3.6 * pct, fill=hue, width=17)
        glyph = _solid_device(device.kind, 132, tuple(bytes.fromhex(ink[1:])))
        image.alpha_composite(glyph, (62, 62))
        if device.charging:
            pen.ellipse((171, 171, 250, 250), fill="#10A974")
            pen.polygon([(215, 181), (190, 216), (207, 216), (203, 241),
                         (229, 204), (211, 204)], fill="#102033")
    else:
        # A Windows notification icon is square. Widen the numerals and keep
        # the terminal small so 100 is still legible at 16 physical pixels.
        pen.rounded_rectangle((2, 43, 237, 212), 36, fill=track, outline=ink, width=10)
        pen.rounded_rectangle((242, 96, 255, 160), 5, fill=ink)
        if pct:
            fill = Image.blend(Image.new("RGB", (1, 1), track),
                               Image.new("RGB", (1, 1), hue), .39).getpixel((0, 0))
            right = 15 + round(209 * pct / 100)
            pen.rounded_rectangle((15, 56, right, 199), min(23, (right - 15) // 2), fill=fill)
        text = str(pct) if pct is not None else "--"
        font = _font(124 if pct == 100 else 161)
        l, t, r, b = pen.textbbox((0, 0), text, font=font)
        pen.text((119 - (l + r) / 2, 128 - (t + b) / 2), text, font=font, fill=ink)
        if device.charging:
            pen.rounded_rectangle((70, 222, 170, 243), 10, fill="#10A974")
    return image.resize((64, 64), Image.Resampling.LANCZOS)
