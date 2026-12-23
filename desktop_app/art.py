"""Small, locally drawn assets for the TaskPlanner desktop note."""

from PIL import Image, ImageDraw

PALETTE = {
    "paper": "#F8F1E2",
    "paper_dark": "#D4C2A6",
    "ink": "#302A25",
    "muted": "#695E50",
    "card": "#FFFBF3",
    "button": "#EBDCC4",
    "button_active": "#E1CAA6",
    "accent": "#934733",
    "accent_hover": "#773321",
    "green": "#315D4D",
    "checked_paper": "#EAF0E6",
}


def icon(name: str, *, selected: bool = False, size: int = 22) -> Image.Image:
    """Draw a 4× source and downsample for smooth edges at desktop sizes."""
    image = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(image)
    accent = PALETTE["accent"]
    ink = PALETTE["ink"]
    if name == "clip":
        if selected:
            draw.rounded_rectangle((6, 6, 89, 89), radius=21, fill=PALETTE["button"])
        color = accent if selected else ink
        draw.arc((27, 13, 70, 53), 180, 360, fill=color, width=6)
        draw.line((27, 33, 27, 67), fill=color, width=6)
        draw.line((69, 33, 69, 59), fill=color, width=6)
        draw.arc((27, 54, 59, 85), 0, 180, fill=color, width=6)
        draw.line((57, 69, 57, 38), fill=color, width=6)
        draw.arc((39, 28, 59, 48), 180, 360, fill=color, width=6)
        draw.line((40, 38, 40, 61), fill=color, width=6)
    elif name == "check":
        background = PALETTE["green"] if selected else PALETTE["card"]
        border = PALETTE["green"] if selected else PALETTE["paper_dark"]
        draw.rounded_rectangle((10, 10, 85, 85), radius=18, fill=background, outline=border, width=6)
        if selected:
            draw.line([(25, 48), (41, 64), (70, 33)], fill=PALETTE["card"], width=8, joint="curve")
    elif name == "plus":
        draw.line((28, 48, 68, 48), fill=PALETTE["card"], width=7)
        draw.line((48, 28, 48, 68), fill=PALETTE["card"], width=7)
    elif name == "fold":
        draw.polygon([(0, 95), (95, 0), (95, 95)], fill=PALETTE["button_active"])
        draw.polygon([(0, 95), (66, 66), (95, 0)], fill=PALETTE["card"])
        draw.line((1, 94, 94, 1), fill=PALETTE["paper_dark"], width=3)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def tray_icon() -> Image.Image:
    image = Image.new("RGBA", (128, 128))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((21, 23, 111, 116), radius=13, fill="#493D3430")
    draw.polygon([(17, 19), (104, 19), (104, 87), (80, 111), (17, 111)],
                 fill=PALETTE["paper"], outline=PALETTE["paper_dark"], width=3)
    draw.polygon([(80, 87), (104, 87), (80, 111)], fill=PALETTE["button_active"])
    draw.line((33, 59, 84, 59), fill=PALETTE["ink"], width=5)
    draw.line((33, 77, 67, 77), fill=PALETTE["muted"], width=5)
    image.alpha_composite(icon("clip", selected=True, size=47), (40, 1))
    return image.resize((64, 64), Image.Resampling.LANCZOS)
