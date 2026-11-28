"""Print one paper wallet per page."""
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF


def qr(c, value, x, y, size):
    c.setFillColorRGB(1, 1, 1)
    c.rect(x - 6, y - 6, size + 12, size + 12, fill=1, stroke=0)
    widget = QrCodeWidget(value)
    bounds = widget.getBounds()
    width = bounds[2] - bounds[0]
    drawing = Drawing(size, size, transform=[size / width, 0, 0, size / width, 0, 0])
    drawing.add(widget)
    renderPDF.draw(drawing, c, x, y)


def draw(path, wallets, network, amount):
    c = canvas.Canvas(str(path), pagesize=letter, pageCompression=1)
    c.setTitle("Catecash paper wallets")
    for index, wallet in enumerate(wallets, 1):
        c.setFillColorRGB(.98, .98, .96)
        c.rect(0, 0, 612, 792, fill=1, stroke=0)
        c.setFillColorRGB(.08, .16, .16)
        c.setFont("Helvetica-Bold", 23)
        c.drawString(48, 722, "CATECASH  /  PAPER WALLET")
        c.setFillColorRGB(.3, .37, .37)
        c.setFont("Helvetica", 11)
        c.drawString(48, 694, f"{network.upper()}  |  Wallet {index} of {len(wallets)}")
        c.setStrokeColorRGB(.65, .7, .68)
        c.line(48, 674, 564, 674)
        c.setFillColorRGB(.08, .16, .16)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(48, 638, "RECEIVE ADDRESS")
        qr(c, wallet["address"], 48, 449, 165)
        c.setFillColorRGB(.08, .16, .16)
        c.setFont("Courier", 11)
        c.drawString(48, 429, wallet["address"])
        c.setFont("Helvetica", 10)
        c.drawString(48, 405, f"Planned amount: {amount} CATE" if amount else "Unfunded at creation")
        c.setStrokeColorRGB(.72, .5, .12)
        c.line(48, 381, 564, 381)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(48, 350, "PRIVATE SPENDING KEY  -  KEEP SECRET")
        qr(c, wallet["wif"], 48, 155, 165)
        c.setFillColorRGB(.08, .16, .16)
        c.setFont("Courier", 10)
        c.drawString(48, 131, wallet["wif"])
        c.setFont("Helvetica", 9)
        c.setFillColorRGB(.3, .37, .37)
        c.drawString(48, 81, "Anyone with this key can spend the funds. Print and store securely.")
        c.drawString(48, 65, "PDFs are unencrypted. Delete digital copies after secure printing.")
        c.showPage()
    c.save()
