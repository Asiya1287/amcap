from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def make_card(title: str, subtitle: str, filename: str) -> dict[str, str | int]:
    image = Image.new("RGB", (1200, 630), color="#153d32")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((60, 60, 1140, 570), radius=36, fill="#eef5ef")
    try:
        title_font = ImageFont.truetype("arial.ttf", 64)
        subtitle_font = ImageFont.truetype("arial.ttf", 30)
    except OSError:
        title_font = ImageFont.load_default()
        subtitle_font = ImageFont.load_default()
    draw.text((110, 180), title, fill="#153d32", font=title_font)
    draw.text((110, 295), subtitle, fill="#527063", font=subtitle_font)
    output_dir = Path.cwd() / "outputs"
    output_dir.mkdir(exist_ok=True)
    output = output_dir / f"{filename}.png"
    image.save(output, format="PNG", optimize=True)
    return {"path": str(output), "width": image.width, "height": image.height, "format": "image/png"}
