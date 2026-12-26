"""Made-up browser screenshots for the fake runner."""
import io

from PIL import Image, ImageDraw

from server.runner import jpeg


def frame(title: str, lines: list[str], step: int) -> str:
    """A fake browser screenshot: address bar, a heading, a few lines, a highlighted box."""
    image = Image.new("RGB", (720, 450), (246, 247, 249))
    pen = ImageDraw.Draw(image)
    pen.rectangle([0, 0, 720, 36], fill=(29, 35, 48))
    pen.rounded_rectangle([12, 7, 600, 29], 8, fill=(58, 66, 82))
    pen.text((24, 12), "https://jobs.example.com/search", fill=(220, 226, 236))
    pen.text((24, 56), title, fill=(29, 35, 48))
    for i, line in enumerate(lines):
        y = 96 + i * 44
        pen.rounded_rectangle([24, y, 696, y + 34], 6, fill=(255, 255, 255), outline=(227, 230, 234))
        pen.text((36, y + 11), line, fill=(60, 66, 80))
    highlight = 96 + (step % max(1, len(lines))) * 44
    pen.rounded_rectangle([22, highlight - 2, 698, highlight + 36], 7, outline=(232, 93, 63), width=3)
    out = io.BytesIO()
    image.save(out, "PNG")
    return jpeg(out.getvalue())
