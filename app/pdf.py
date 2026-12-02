"""Website-style folding sheets and single-sided banknotes on landscape US Letter."""
from pathlib import Path

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ART = Path(__file__).resolve().parent / "artwork"
W, H = 792, 612
INK = (.09, .22, .15)
PAPER = (.97, .96, .86)
SHADE = (.87, .92, .82)
NOTE_CREAM = (.97, .94, .79)
NOTE_GREEN = (.07, .23, .13)
NOTE_GOLD = (.56, .43, .17)
NOTE_BAND = (.96, .97, .91)


def rect(c, x, y, w, h, color):
    c.setFillColorRGB(*color)
    c.rect(x, y, w, h, fill=1, stroke=0)


def text(c, value, x, y, size=8, bold=False):
    c.setFillColorRGB(*INK)
    c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    c.drawString(x, y, value.encode("latin-1", "replace").decode("latin-1"))


def qr(c, value, x, y, size, background=(1, 1, 1)):
    rect(c, x, y, size, size, background)
    widget = QrCodeWidget(value)
    bounds = widget.getBounds()
    side = size * .84
    drawing = Drawing(side, side, transform=[side / (bounds[2] - bounds[0]), 0, 0,
                                             side / (bounds[3] - bounds[1]), 0, 0])
    drawing.add(widget)
    renderPDF.draw(drawing, c, x + size * .08, y + size * .08)


def art(c, denomination, x, y, w, h):
    source = ImageReader(str(ART / f"catecash-{denomination}.webp"))
    iw, ih = source.getSize()
    scale = min(w / iw, h / ih)
    dw, dh = iw * scale, ih * scale
    c.drawImage(source, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh)


def art_cover(c, denomination, w, h):
    source = ImageReader(str(ART / f"catecash-{denomination}.webp"))
    c.drawImage(source, 0, 0, w, h)


def lines(c, value, width, size, maximum):
    c.setFont("Helvetica", size)
    result = []
    for paragraph in value.splitlines() or [""]:
        line = ""
        for word in paragraph.split():
            proposed = f"{line} {word}" if line else word
            if c.stringWidth(proposed, "Helvetica", size) <= width:
                line = proposed
                continue
            if line:
                result.append(line)
                line = ""
            for char in word:
                if line and c.stringWidth(line + char, "Helvetica", size) > width:
                    result.append(line)
                    line = char
                else:
                    line += char
        result.append(line)
    if len(result) > maximum or any(c.stringWidth(line, "Helvetica", size) > width for line in result):
        raise ValueError("Note does not fit this print layout")
    return result


def key(c, title, value, x, y, w, h, small=False):
    side = min(h - 4, w * (.24 if not small else .21))
    qr(c, value, x + 2, y + (h - side) / 2, side)
    tx = x + side + 7
    text(c, title, tx, y + h - (8 if small else 13), 4.5 if small else 7, True)
    part = 18 if small else 30
    for n, chunk in enumerate(value[i:i + part] for i in range(0, len(value), part)):
        text(c, chunk, tx, y + h - (18 if small else 28) - n * (5.5 if small else 9),
             3.8 if small else 6.3, True)


def full(c, wallet, network, denomination, note, number, total, amount):
    rect(c, 0, 0, W, H, PAPER)
    c.setStrokeColorRGB(.4, .5, .4); c.setDash(3, 3)
    c.line(396, 0, 396, H); c.line(0, 306, W, 306); c.setDash()
    text(c, "CATECASH / PAPER WALLET", 22, 576, 20, True)
    text(c, f"{network.upper()}  |  WALLET {number} OF {total}  |  {denomination} CATE ARTWORK", 22, 549, 9, True)
    text(c, "FOLD PRIVATE KEY INWARD", 22, 505, 12, True)
    text(c, "Then fold the artwork over it.", 22, 484, 10)
    text(c, "NOTE", 22, 451, 9, True)
    for n, line in enumerate(lines(c, note, 348, 12, 8)):
        text(c, line, 22, 429 - n * 17, 12)
    art(c, denomination, 406, 316, 376, 280)
    rect(c, 0, 0, 396, 306, SHADE)
    text(c, "PRIVATE SPENDING KEY / KEEP SECRET", 20, 274, 12, True)
    key(c, "COMPRESSED WIF", wallet["wif"], 20, 88, 355, 165)
    text(c, "FOLD THIS SIDE INWARD", 20, 27, 9, True)
    text(c, "PUBLIC RECEIVE ADDRESS", 416, 274, 12, True)
    key(c, "TRANSPARENT P2PKH", wallet["address"], 416, 88, 355, 165)
    text(c, f"{amount} CATE per wallet" if amount else "Unfunded at creation", 416, 27, 9, True)


def card(c, wallet, network, denomination, note, number, x, y, w, h, tiny):
    rect(c, x, y, w, h, PAPER)
    c.setStrokeColorRGB(.4, .5, .4); c.setDash(2, 2); c.rect(x, y, w, h); c.setDash()
    m = 3 if tiny else 7
    text(c, f"CATECASH  {network.upper()}  {denomination} CATE  #{number}", x + m, y + h - (9 if tiny else 16), 5 if tiny else 8, True)
    ah = h * (.23 if tiny else .29)
    art(c, denomination, x + m, y + h - ah - (12 if tiny else 21), w - 2 * m, ah)
    if note:
        note_lines = lines(c, "NOTE: " + note.replace("\n", " "), w - 2 * m, 4 if tiny else 7, 2 if tiny else 3)
        for n, line in enumerate(note_lines):
            text(c, line, x + m, y + h - ah - (20 if tiny else 34) - n * (5 if tiny else 9), 4 if tiny else 7)
    rh = h * (.26 if tiny else .25)
    key(c, "PUBLIC ADDRESS", wallet["address"], x + m, y + rh + 4, w - 2 * m, rh, tiny)
    rect(c, x + 1, y + 1, w - 2, rh + 1, SHADE)
    key(c, "PRIVATE KEY / WIF", wallet["wif"], x + m, y + 2, w - 2 * m, rh, tiny)


def bill_qr(c, value, x):
    note_cartouche(c, x, 8, 72, 72)
    qr(c, value, x + 4, 12, 64, NOTE_CREAM)


def bill_text(c, value, x, y, size, mono=False):
    c.setFillColorRGB(*NOTE_GREEN)
    c.setFont("Courier-Bold" if mono else "Helvetica-Bold", size)
    c.drawString(x, y, value.encode("latin-1", "replace").decode("latin-1"))


def note_cartouche(c, x, y, w, h):
    c.setFillColorRGB(*NOTE_CREAM)
    c.setStrokeColorRGB(*NOTE_GREEN)
    c.setLineWidth(1.25)
    c.roundRect(x, y, w, h, 9, fill=1, stroke=1)
    c.setStrokeColorRGB(*NOTE_GOLD)
    c.setLineWidth(.45)
    c.roundRect(x + 3, y + 3, w - 6, h - 6, 7, fill=0, stroke=1)
    c.setFillColorRGB(*NOTE_GOLD)
    for dx in (8, w - 8):
        for dy in (8, h - 8):
            c.circle(x + dx, y + dy, 1, fill=1, stroke=0)


def bill(c, wallet, network, denomination, note, number):
    bw, bh = W / 2, H / 3
    art_cover(c, denomination, bw, bh)
    rect(c, 0, 0, bw, 54, NOTE_BAND)
    c.setStrokeColorRGB(*NOTE_GREEN)
    c.setLineWidth(.8)
    c.line(0, 52, bw, 52)
    c.line(0, 2, bw, 2)
    bill_qr(c, wallet["address"], 8)
    bill_qr(c, wallet["wif"], bw - 80)
    bill_text(c, f"{network.upper()}  /  WALLET {number}  /  RECEIVE LEFT  /  SPEND RIGHT", 88, 44, 6.6)
    for row, line in enumerate(lines(c, note.replace("\n", " "), bw - 176, 6.5, 2)):
        bill_text(c, line, 88, 36 - row * 7, 6.5)
    bill_text(c, "ADDR", 88, 19, 5.7)
    bill_text(c, wallet["address"], 121, 19, 5.5, True)
    bill_text(c, "WIF", 88, 9, 5.7)
    bill_text(c, wallet["wif"], 121, 9, 5.5, True)


def banknote_guides(c):
    """Draw the two-column, three-row trim lines on a full-bleed sheet."""
    c.setStrokeColorRGB(41 / 255, 77 / 255, 52 / 255)
    c.setLineWidth(.7)
    c.line(W / 2, 0, W / 2, H)
    for y in (H / 3, 2 * H / 3):
        c.line(0, y, W, y)


def draw(path, wallets, network, amount, *, style="fold", layout=1, denomination="1", note="", back_flip="short"):
    c = canvas.Canvas(str(path), pagesize=(W, H), pageCompression=1)
    c.setTitle("Catecash paper wallets")
    for start in range(0, len(wallets), layout):
        group = wallets[start:start + layout]
        if style == "banknote":
            for offset, wallet in enumerate(group):
                c.saveState()
                c.translate((offset % 2) * W / 2, H - (offset // 2 + 1) * H / 3)
                bill(c, wallet, network, denomination, note, start + offset + 1)
                c.restoreState()
            banknote_guides(c)
            c.showPage()
        elif layout == 1:
            full(c, group[0], network, denomination, note, start + 1, len(wallets), amount)
            c.showPage()
        else:
            cols = 2 if layout == 4 else 4
            rows = layout // cols
            w, h = W / cols, H / rows
            for offset, wallet in enumerate(group):
                x = offset % cols * w
                y = H - (offset // cols + 1) * h
                card(c, wallet, network, denomination, note, start + offset + 1, x, y, w, h, layout == 16)
            c.showPage()
    c.save()
