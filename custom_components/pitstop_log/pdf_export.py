"""Export PDF du carnet d'entretien — 100 % Python pur (stdlib), sans dépendance.

Génère un PDF A4 : page de garde (photo + infos du véhicule), tableau de tous
les entretiens (tri chronologique), puis les pièces jointes : images en pleine
page et factures PDF fusionnées page par page. Si un PDF joint est illisible
ou chiffré, une page-annexe (infos + lien) est ajoutée à la place.
"""

from __future__ import annotations

import logging
import math
import os
import re
import zlib
import xml.etree.ElementTree as ET
from datetime import date, datetime
from typing import Any

_LOGGER = logging.getLogger(__name__)

PAGE_W = 595.27  # A4 en points
PAGE_H = 841.89
MARGIN = 42.0
CONTENT_W = PAGE_W - 2 * MARGIN

EXPORTS_DIR = "www/pitstop_log/exports"
EXPORTS_URL_PREFIX = "/local/pitstop_log/exports"
INVOICE_DIR = "www/pitstop_log/invoices"
PHOTOS_DIR = "www/pitstop_log/photos"

LABELS = {
    "fr": {
        "cover_title": "Carnet d'entretien",
        "exported": "Exporté le",
        "odometer": "Kilométrage",
        "history_title": "Historique des entretiens",
        "attachments": "Pièces jointes",
        "no_attachments": "Aucune pièce jointe.",
        "no_entries": "Aucune entrée dans le carnet.",
        "annex": "Pièce jointe non intégrable",
        "annex_hint": "Ce document n'a pas pu être fusionné automatiquement.",
        "open_link": "Lien :",
        "brand_model": "Marque · modèle",
        "registration": "Immatriculation",
        "first_registration_date": "Date de 1ère immatriculation",
        "tire_pressure": "Pression pneus (AV/AR)",
        "col_date": "Date",
        "col_km": "Km",
        "col_actions": "Natures",
        "col_cost": "Coût",
        "col_file": "Fichier",
        "total_cost": "Total des coûts",
        "avg_year": "Moyenne annuelle",
        "per_year": "an",
        "page": "Page",
    },
    "en": {
        "cover_title": "Maintenance logbook",
        "exported": "Exported on",
        "odometer": "Odometer",
        "history_title": "Maintenance history",
        "attachments": "Attachments",
        "no_attachments": "No attachments.",
        "no_entries": "No entries in the logbook.",
        "annex": "Attachment not embeddable",
        "annex_hint": "This document could not be merged automatically.",
        "open_link": "Link:",
        "brand_model": "Brand · model",
        "registration": "Registration",
        "first_registration_date": "First registration date",
        "tire_pressure": "Tyre pressure (F/R)",
        "col_date": "Date",
        "col_km": "Km",
        "col_actions": "Natures",
        "col_cost": "Cost",
        "col_file": "File",
        "total_cost": "Total cost",
        "avg_year": "Annual average",
        "per_year": "yr",
        "page": "Page",
    },
}


# ---------------------------------------------------------------------------
# Utilitaires texte / dates
# ---------------------------------------------------------------------------

def _pdf_str(text: Any) -> bytes:
    """Chaîne PDF entre parenthèses, encodée WinAnsi (accents FR OK)."""
    raw = str(text if text is not None else "").encode("cp1252", "replace")
    raw = raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return b"(" + raw + b")"


def _fmt_date(iso: str, lang: str) -> str:
    """AAAA-MM-JJ -> format d'affichage selon la langue."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    if not m:
        return str(iso or "")
    y, mo, d = m.groups()
    if lang == "en":
        return f"{mo}/{d}/{y}"
    if lang == "fr":
        return f"{d}/{mo}/{y}"
    return f"{y}-{mo}-{d}"


def _fmt_cost(value: Any, lang: str = "en") -> str:
    """Coût formaté : toujours 2 décimales + € ; séparateur décimal selon
    la langue (FR « 89,50 € », EN « 89.50 € »). Virgule acceptée en entrée."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        try:
            v = float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            return f"{value} €"
    text = f"{v:.2f}"
    if lang == "fr":
        text = text.replace(".", ",")
    return f"{text} €"


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max(0, max_chars - 1)] + "…"


def _wrap_text(text: str, max_chars: int) -> list[str]:
    """Découper un texte en lignes de max_chars caractères (mots entiers).

    Un mot plus long que max_chars est découpé en dur. Retourne toujours
    au moins une ligne.
    """
    if not text:
        return [""]
    lines: list[str] = []
    cur = ""
    for word in text.split(" "):
        while len(word) > max_chars:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:max_chars])
            word = word[max_chars:]
        candidate = word if not cur else cur + " " + word
        if len(candidate) <= max_chars or not cur:
            cur = candidate
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------------------
# Mini writer PDF
# ---------------------------------------------------------------------------

class PdfDoc:
    """Writer PDF minimal : catalogue, arbre de pages, textes, images."""

    def __init__(self) -> None:
        # objs[i] = objet i (l'index 0 est un placeholder) :
        # 1 = catalogue, 2 = pages, 3 = F1, 4 = F2
        self.objs: list[bytes] = [
            b"",
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [] /Count 0 >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        ]
        self.page_nums: list[int] = []
        self.images: dict[str, int] = {}

    def _new(self, body: bytes) -> int:
        self.objs.append(body)
        return len(self.objs) - 1  # index == numéro d'objet (objs[0] = placeholder)

    # -- images ------------------------------------------------------------

    def add_jpeg(self, data: bytes) -> str:
        w, h = _jpeg_size(data)
        name = f"Im{len(self.images) + 1}"
        body = (
            b"<< /Type /XObject /Subtype /Image /Width %d /Height %d "
            b"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n"
            % (w, h, len(data))
        ) + data + b"\nendstream"
        self.images[name] = self._new(body)
        return name

    def add_rgb(self, w: int, h: int, rgb: bytes) -> str:
        name = f"Im{len(self.images) + 1}"
        comp = zlib.compress(rgb, 6)
        body = (
            b"<< /Type /XObject /Subtype /Image /Width %d /Height %d "
            b"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"
            % (w, h, len(comp))
        ) + comp + b"\nendstream"
        self.images[name] = self._new(body)
        return name

    # -- pages -------------------------------------------------------------

    def add_page(self, ops: list[bytes]) -> int:
        content = zlib.compress(b"\n".join(ops), 6)
        cnum = self._new(
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(content)
            + content
            + b"\nendstream"
        )
        xobj = b""
        if self.images:
            xobj = b" /XObject << " + b" ".join(
                b"/%s %d 0 R" % (name.encode(), num) for name, num in self.images.items()
            ) + b" >>"
        pnum = self._new(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] "
            b"/Resources << /Font << /F1 3 0 R /F2 4 0 R >>%s >> /Contents %d 0 R >>"
            % (PAGE_W, PAGE_H, xobj, cnum)
        )
        self.page_nums.append(pnum)
        return pnum

    # -- fusion d'un PDF existant ------------------------------------------

    def import_pdf(self, data: bytes) -> int:
        """Fusionne les pages d'un PDF existant. Retourne le nombre de pages ajoutées."""
        if b"/Encrypt" in data[-16384:]:
            raise ValueError("PDF chiffré")
        objs = _parse_pdf_objects(data)
        cat_num, cat_body = _find_catalog(objs)
        m = re.search(rb"/Pages\s+(\d+)\s+0\s+R", cat_body)
        if not m:
            raise ValueError("pas de /Pages")
        kid_nums = _page_tree_kids(objs, int(m.group(1)))
        if not kid_nums:
            raise ValueError("pas de pages")
        for k in kid_nums:
            if k not in objs:
                raise ValueError("objet page manquant")

        old_nums = sorted(objs)
        base = len(self.objs)
        mapping = {old: base + i for i, old in enumerate(old_nums)}
        for old in old_nums:
            body = objs[old]
            head, stream = _split_stream(body)
            # réécriture des références hors flux uniquement
            head = re.sub(
                rb"(\d+)\s+(\d+)\s+R",
                lambda mm: b"%d %s R"
                % (mapping.get(int(mm.group(1)), int(mm.group(1))), mm.group(2)),
                head,
            )
            new_body = head + (b"stream\n" + stream + b"\nendstream" if stream is not None else b"")
            self.objs.append(new_body)
        # les pages importées pointent vers notre arbre /Pages (objet 2)
        added = 0
        for old in kid_nums:
            new = mapping[old]
            self.objs[new] = re.sub(
                rb"/Parent\s+\d+\s+0\s+R", b"/Parent 2 0 R", self.objs[new]
            )
            self.page_nums.append(new)
            added += 1
        return added

    # -- sérialisation -------------------------------------------------------

    def build(self) -> bytes:
        kids = b" ".join(b"%d 0 R" % n for n in self.page_nums)
        self.objs[2] = (
            b"<< /Type /Pages /Kids [" + kids + b"] /Count %d >>" % len(self.page_nums)
        )
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0] * len(self.objs)
        for i in range(1, len(self.objs)):
            offsets[i] = len(out)
            out += b"%d 0 obj\n" % i + self.objs[i] + b"\nendobj\n"
        xref_pos = len(out)
        n = len(self.objs)
        out += b"xref\n0 %d\n" % n
        out += b"0000000000 65535 f \n"
        for i in range(1, n):
            out += b"%010d 00000 n \n" % offsets[i]
        out += (
            b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (n, xref_pos)
        )
        return bytes(out)


# ---------------------------------------------------------------------------
# Opérateurs de contenu (bytes)
# ---------------------------------------------------------------------------

def op_text(x: float, y: float, size: float, bold: bool, text: Any) -> bytes:
    font = b"F2" if bold else b"F1"
    return b"BT /" + font + b" %.1f Tf %.1f %.1f Td " % (size, x, y) + _pdf_str(text) + b" Tj ET"


def op_text_centered(y: float, size: float, bold: bool, text: Any) -> bytes:
    approx_w = len(str(text)) * size * 0.5
    return op_text((PAGE_W - approx_w) / 2, y, size, bold, text)


def op_line(x1: float, y1: float, x2: float, y2: float, w: float = 0.7) -> bytes:
    return b"%.2f w %.1f %.1f m %.1f %.1f l S" % (w, x1, y1, x2, y2)


def op_image(name: str, x: float, y: float, w: float, h: float) -> bytes:
    return b"q %.2f 0 0 %.2f %.2f %.2f cm /%s Do Q" % (w, h, x, y, name.encode())


def _jpeg_exif_orientation(data: bytes) -> int:
    """Lire la balise EXIF Orientation (tag 0x0112) d'un JPEG ; 1 si absente.

    Les photos de téléphone sont souvent stockées en paysage avec une
    orientation EXIF (6 = pivoter 90°) : sans correction, le PDF les affiche
    à l'envers (paysage au lieu de portrait).
    """
    try:
        if data[:2] != b"\xff\xd8":
            return 1
        i = 2
        while i + 4 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            if marker == 0xDA:  # SOS : début des données image
                break
            seg_len = int.from_bytes(data[i + 2 : i + 4], "big")
            if marker == 0xE1 and data[i + 4 : i + 10] == b"Exif\x00\x00":
                return _exif_orientation_tiff(data[i + 10 : i + 2 + seg_len])
            i += 2 + seg_len
    except Exception:
        pass
    return 1


def _exif_orientation_tiff(tiff: bytes) -> int:
    """Orientation depuis le bloc TIFF d'un segment APP1 Exif."""
    if len(tiff) < 8:
        return 1
    if tiff[:2] == b"II":
        endian = "little"
    elif tiff[:2] == b"MM":
        endian = "big"
    else:
        return 1
    if int.from_bytes(tiff[2:4], endian) != 42:
        return 1
    ifd0 = int.from_bytes(tiff[4:8], endian)
    if ifd0 + 2 > len(tiff):
        return 1
    count = int.from_bytes(tiff[ifd0 : ifd0 + 2], endian)
    for k in range(count):
        off = ifd0 + 2 + 12 * k
        if off + 12 > len(tiff):
            break
        tag = int.from_bytes(tiff[off : off + 2], endian)
        typ = int.from_bytes(tiff[off + 2 : off + 4], endian)
        if tag == 0x0112 and typ == 3:  # Orientation, SHORT
            return int.from_bytes(tiff[off + 8 : off + 10], endian) or 1
    return 1


def _fit_dims(iw: int, ih: int, orient: int, box_w: float, box_h: float) -> tuple[float, float]:
    """Dimensions affichées de l'image dans la boîte (EXIF 5-8 = dimensions inversées)."""
    if orient in (5, 6, 7, 8):
        scale = min(box_w / ih, box_h / iw)
        return ih * scale, iw * scale
    scale = min(box_w / iw, box_h / ih)
    return iw * scale, ih * scale


def op_image_oriented(
    name: str, px: float, py: float, iw: int, ih: int, orient: int, dw: float, dh: float
) -> bytes:
    """Placer une image avec sa matrice cm selon l'orientation EXIF (1-8).

    px, py = coin bas-gauche de la boîte affichée ; dw, dh = dimensions affichées
    (inversées pour les orientations 5-8).
    """
    if orient in (5, 6, 7, 8):
        a, b, c, d, e, f = {
            5: (0.0, dh, dw, 0.0, px, py),
            6: (0.0, -dh, dw, 0.0, px, py + dh),
            7: (0.0, -dh, -dw, 0.0, px + dw, py + dh),
            8: (0.0, dh, -dw, 0.0, px + dw, py),
        }[orient]
    else:
        a, b, c, d, e, f = {
            1: (dw, 0.0, 0.0, dh, px, py),
            2: (-dw, 0.0, 0.0, dh, px + dw, py),
            3: (-dw, 0.0, 0.0, -dh, px + dw, py + dh),
            4: (dw, 0.0, 0.0, -dh, px, py + dh),
        }[orient]
    return b"q %.2f %.2f %.2f %.2f %.2f %.2f cm /%s Do Q" % (
        a, b, c, d, e, f, name.encode(),
    )


def op_footer(page_index: int, total_hint: str, lang: str) -> bytes:
    label = LABELS.get(lang, LABELS["en"])["page"]
    return op_text_centered(28, 8, False, f"{total_hint} — {label} {page_index}")


# ---------------------------------------------------------------------------
# Décodage images (stdlib uniquement)
# ---------------------------------------------------------------------------

def _jpeg_size(data: bytes) -> tuple[int, int]:
    """Lire la taille d'un JPEG via son marqueur SOF."""
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h = int.from_bytes(data[i + 5 : i + 7], "big")
            w = int.from_bytes(data[i + 7 : i + 9], "big")
            return w, h
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = int.from_bytes(data[i + 2 : i + 4], "big")
        i += 2 + seg_len
    raise ValueError("SOF introuvable")


def _png_to_rgb(data: bytes) -> tuple[int, int, bytes]:
    """Décoder un PNG (8 bits, non interlacé) en RGB brut. Lève ValueError sinon."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("pas un PNG")
    pos = 8
    w = h = None
    bit_depth = color_type = None
    interlace = 0
    idat = bytearray()
    palette = b""
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos : pos + 4], "big")
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w = int.from_bytes(chunk[0:4], "big")
            h = int.from_bytes(chunk[4:8], "big")
            bit_depth = chunk[8]
            color_type = chunk[9]
            interlace = chunk[12]
        elif ctype == b"PLTE":
            palette = chunk
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
    if w is None or bit_depth != 8 or interlace != 0:
        raise ValueError("PNG non supporté (bit depth/interlace)")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise ValueError("PNG color type non supporté")
    raw = zlib.decompress(bytes(idat))
    stride = w * channels
    out = bytearray()
    prev = bytearray(stride)
    p = 0
    for _y in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1 : p + 1 + stride])
        p += 1 + stride
        if f == 1:  # Sub
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif f == 2:  # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:  # Average
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + (a + prev[i]) // 2) & 0xFF
        elif f == 4:  # Paeth
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        elif f != 0:
            raise ValueError("filtre PNG inconnu")
        # conversion en RGB (alpha composité sur blanc)
        for x in range(w):
            s = x * channels
            if color_type == 0:
                g = line[s]
                out += bytes((g, g, g))
            elif color_type == 2:
                out += line[s : s + 3]
            elif color_type == 3:
                idx = line[s] * 3
                out += palette[idx : idx + 3]
            elif color_type == 4:
                g, a = line[s], line[s + 1]
                out += bytes(((g * a + 255 * (255 - a)) // 255,) * 3)
            else:  # 6 RGBA
                r, g, b, a = line[s], line[s + 1], line[s + 2], line[s + 3]
                out += bytes(
                    (
                        (r * a + 255 * (255 - a)) // 255,
                        (g * a + 255 * (255 - a)) // 255,
                        (b * a + 255 * (255 - a)) // 255,
                    )
                )
        prev = line
    return w, h, bytes(out)


# ---------------------------------------------------------------------------
# Parseur PDF (pour la fusion) — xref classique, xref stream, balayage brut
# ---------------------------------------------------------------------------

def _read_obj_at(data: bytes, offset: int) -> bytes:
    m = re.match(rb"\s*\d+\s+\d+\s+obj\b", data[offset : offset + 64])
    if not m:
        raise ValueError("pas un objet")
    start = offset + m.end()
    end = data.find(b"endobj", start)
    if end == -1:
        raise ValueError("endobj manquant")
    return data[start:end].strip(b"\r\n ")


def _split_stream(body: bytes) -> tuple[bytes, bytes | None]:
    """Sépare l'en-tête (dict) du flux : head ne contient PAS le mot 'stream'."""
    m = re.search(rb"stream\r?\n", body)
    if not m:
        return body, None
    end = body.rfind(b"endstream")
    if end == -1:
        return body, None
    return body[: m.start()], body[m.end() : end]


def _parse_classic_xref(data: bytes, pos: int) -> tuple[dict[int, Any], int | None]:
    m = re.match(rb"xref\s+(\d+)\s+(\d+)\s*\r?\n", data[pos : pos + 64])
    if not m:
        raise ValueError("pas une xref classique")
    start, count = int(m.group(1)), int(m.group(2))
    entries: dict[int, Any] = {}
    off = pos + m.end()
    for i in range(count):
        line = data[off + i * 20 : off + (i + 1) * 20]
        mm = re.match(rb"(\d{10})\s(\d{5})\s([fn])", line)
        if mm and mm.group(3) == b"n":
            entries[start + i] = int(mm.group(1))
    prev_m = re.search(rb"/Prev\s+(\d+)", data[pos : pos + 2048])
    return entries, (int(prev_m.group(1)) if prev_m else None)


def _parse_xref_stream(data: bytes, pos: int) -> tuple[dict[int, Any], int | None]:
    body = _read_obj_at(data, pos)
    head, stream = _split_stream(body)
    if stream is None:
        raise ValueError("xref stream sans flux")
    if b"/FlateDecode" in head:
        stream = zlib.decompress(stream)
    w_m = re.search(rb"/W\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s*\]", head)
    if not w_m:
        raise ValueError("pas de /W")
    w0, w1, w2 = (int(x) for x in w_m.groups())
    size_m = re.search(rb"/Size\s+(\d+)", head)
    size = int(size_m.group(1)) if size_m else 0
    idx_m = re.search(rb"/Index\s*\[(.*?)\]", head, re.S)
    idx = [int(x) for x in re.findall(rb"\d+", idx_m.group(1))] if idx_m else [0, size]
    entries: dict[int, Any] = {}
    p = 0
    for k in range(0, len(idx) - 1, 2):
        start, count = idx[k], idx[k + 1]
        for j in range(count):
            if p + w0 + w1 + w2 > len(stream):
                break
            ftype = int.from_bytes(stream[p : p + w0] or b"\x00", "big")
            f2 = int.from_bytes(stream[p + w0 : p + w0 + w1] or b"\x00", "big")
            f3 = int.from_bytes(stream[p + w0 + w1 : p + w0 + w1 + w2] or b"\x00", "big")
            p += w0 + w1 + w2
            if ftype == 1:
                entries[start + j] = f2
            elif ftype == 2:
                entries[start + j] = (f2, f3)
    prev_m = re.search(rb"/Prev\s+(\d+)", head)
    return entries, (int(prev_m.group(1)) if prev_m else None)


def _expand_object_streams(data: bytes, objs: dict[int, bytes], entries: dict[int, Any]) -> None:
    """Développer les objets compressés des /ObjStm (xref type 2)."""
    stm_cache: dict[int, tuple[int, bytes, int]] = {}
    for num, entry in list(entries.items()):
        if not isinstance(entry, tuple):
            continue
        stm_num, idx = entry
        if stm_num not in stm_cache:
            body = objs.get(stm_num)
            if body is None and isinstance(entries.get(stm_num), int):
                body = _read_obj_at(data, entries[stm_num])
            if body is None:
                continue
            head, stream = _split_stream(body)
            if stream is None:
                continue
            if b"/FlateDecode" in head:
                stream = zlib.decompress(stream)
            n_m = re.search(rb"/N\s+(\d+)", head)
            f_m = re.search(rb"/First\s+(\d+)", head)
            if not n_m or not f_m:
                continue
            stm_cache[stm_num] = (int(f_m.group(1)), stream, int(n_m.group(1)))
        first, raw, n = stm_cache[stm_num]
        header = raw[:first].split()
        if len(header) < 2 * n:
            continue
        pairs = [(int(header[2 * i]), int(header[2 * i + 1])) for i in range(n)]
        if idx >= n:
            continue
        objnum, off = pairs[idx]
        end = pairs[idx + 1][1] if idx + 1 < n else len(raw) - first
        objs[objnum] = raw[first + off : first + end].strip(b"\r\n ")


def _expand_all_objstms(objs: dict[int, bytes]) -> None:
    """Développe tout /ObjStm présent dans objs (même sans entrée xref de type 2)."""
    for _num, body in list(objs.items()):
        if b"/ObjStm" not in body:
            continue
        head, stream = _split_stream(body)
        if stream is None:
            continue
        try:
            if b"/FlateDecode" in head:
                stream = zlib.decompress(stream)
        except Exception:
            continue
        n_m = re.search(rb"/N\s+(\d+)", head)
        f_m = re.search(rb"/First\s+(\d+)", head)
        if not n_m or not f_m:
            continue
        n, first = int(n_m.group(1)), int(f_m.group(1))
        header = stream[:first].split()
        if len(header) < 2 * n:
            continue
        for i in range(n):
            try:
                onum = int(header[2 * i])
                off = int(header[2 * i + 1])
                end = (
                    int(header[2 * i + 3])
                    if 2 * i + 3 < len(header)
                    else len(stream) - first
                )
            except (IndexError, ValueError):
                break
            if onum not in objs:
                objs[onum] = stream[first + off : first + end].strip(b"\r\n ")


def _raw_scan_objects(data: bytes) -> dict[int, bytes]:
    """Balayage brut des « N G obj ... endobj » (repli si la xref est illisible)."""
    objs: dict[int, bytes] = {}
    for m in re.finditer(rb"(\d+)\s+(\d+)\s+obj\b", data):
        num = int(m.group(1))
        if num in objs:
            continue
        end = data.find(b"endobj", m.end())
        if end == -1:
            continue
        objs[num] = data[m.end() : end].strip(b"\r\n ")
    return objs


def _has_catalog(objs: dict[int, bytes]) -> bool:
    return any(re.search(rb"/Type\s*/Catalog\b", body) for body in objs.values())


def _parse_pdf_objects(data: bytes) -> dict[int, bytes]:
    """Retourne {numéro: corps brut de l'objet} (xref classique/stream/ObjStm + repli balayage)."""
    entries: dict[int, Any] = {}
    positions = [int(m.group(1)) for m in re.finditer(rb"startxref\s+(\d+)", data)]
    for pos in reversed(positions):
        seen: set[int] = set()
        while pos and 0 < pos < len(data) and pos not in seen:
            seen.add(pos)
            try:
                if data[pos : pos + 4] == b"xref":
                    new_entries, prev = _parse_classic_xref(data, pos)
                    # xref hybride : /XRefStm dans la trailer classique
                    xm = re.search(rb"/XRefStm\s+(\d+)", data[pos : pos + 4096])
                    if xm:
                        try:
                            stm_entries, _p = _parse_xref_stream(data, int(xm.group(1)))
                            new_entries.update(stm_entries)
                        except Exception:
                            pass
                else:
                    new_entries, prev = _parse_xref_stream(data, pos)
                entries.update(new_entries)
                pos = prev
            except Exception:
                break
    objs: dict[int, bytes] = {}
    for num, entry in entries.items():
        if isinstance(entry, int):
            try:
                objs[num] = _read_obj_at(data, entry)
            except Exception:
                pass
    _expand_object_streams(data, objs, entries)
    if not _has_catalog(objs):
        # repli : balayage brut + expansion de tous les ObjStm trouvés
        for num, body in _raw_scan_objects(data).items():
            objs.setdefault(num, body)
        _expand_all_objstms(objs)
    if not objs:
        raise ValueError("aucun objet PDF trouvé")
    return objs


def _page_tree_kids(
    objs: dict[int, bytes], pages_num: int, seen: set[int] | None = None
) -> list[int]:
    """Numéros des objets /Page de l'arbre (récursif ; /Kids direct ou indirect)."""
    if seen is None:
        seen = set()
    if pages_num in seen:
        return []
    seen.add(pages_num)
    body = objs.get(pages_num)
    if body is None:
        raise ValueError("objet /Pages introuvable")
    m = re.search(rb"/Kids\s*\[(.*?)\]", body, re.S)
    if m:
        refs = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", m.group(1))]
    else:
        mi = re.search(rb"/Kids\s+(\d+)\s+0\s+R", body)
        arr = objs.get(int(mi.group(1))) if mi else None
        if arr is None:
            raise ValueError("pas de /Kids")
        refs = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", arr)]
    out: list[int] = []
    for r in refs:
        kb = objs.get(r)
        if kb is None:
            continue
        if re.search(rb"/Type\s*/Pages(?![A-Za-z])", kb):
            out.extend(_page_tree_kids(objs, r, seen))
        elif re.search(rb"/Type\s*/Page(?![A-Za-z])", kb):
            out.append(r)
    return out


def _find_catalog(objs: dict[int, bytes]) -> tuple[int, bytes]:
    for num, body in objs.items():
        if re.search(rb"/Type\s*/Catalog\b", body):
            return num, body
    raise ValueError("catalogue introuvable")


# ---------------------------------------------------------------------------
# Mise en page du carnet
# ---------------------------------------------------------------------------

def _file_path(config_path: str, sub_dir: str, url: str) -> str:
    name = os.path.basename(str(url).split("?")[0])
    return os.path.join(config_path, sub_dir, name)


def _read_bytes(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Mini convertisseur SVG -> chemins vectoriels PDF (logos de marques)
# ---------------------------------------------------------------------------
# Sous-ensemble suffisant pour les SVG de brands/ : <path> dans <svg>/<g>,
# fill / stroke / stroke-width / fill-rule (attribut ou style="..."),
# transform translate/scale/matrix sur <g>, viewBox sur <svg>.
# Commandes de path gérées : M m L l H h V v C c S s Q q T t A a Z z.


def _affine_compose(m1: tuple, m2: tuple) -> tuple:
    """Composer deux affines (a,b,c,d,e,f) : appliquer m1 puis m2."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a2 * a1 + c2 * b1,
        b2 * a1 + d2 * b1,
        a2 * c1 + c2 * d1,
        b2 * c1 + d2 * d1,
        a2 * e1 + c2 * f1 + e2,
        b2 * e1 + d2 * f1 + f2,
    )


def _affine_apply(m: tuple, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


_IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _parse_transform(text: str | None) -> tuple:
    """Parser translate(...) / scale(...) / matrix(...) -> affine."""
    m = _IDENT
    if not text:
        return m
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text):
        nums = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if name == "translate":
            tx = nums[0] if nums else 0.0
            ty = nums[1] if len(nums) > 1 else 0.0
            t = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif name == "scale":
            sx = nums[0] if nums else 1.0
            sy = nums[1] if len(nums) > 1 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif name == "matrix" and len(nums) >= 6:
            t = tuple(float(v) for v in nums[:6])
        else:
            continue
        # SVG : transform="A B" = matrice A·B -> B s'applique AVANT A au point
        m = _affine_compose(t, m)
    return m


_SVG_NAMED_COLORS = {
    "black": (0.0, 0.0, 0.0),
    "white": (1.0, 1.0, 1.0),
    "red": (1.0, 0.0, 0.0),
    "green": (0.0, 0.5, 0.0),
    "blue": (0.0, 0.0, 1.0),
    "yellow": (1.0, 1.0, 0.0),
    "gray": (0.5, 0.5, 0.5),
    "grey": (0.5, 0.5, 0.5),
}


def _svg_color(value, default=(0.0, 0.0, 0.0)):
    """'#rrggbb' / '#rgb' / nom simple -> tuple RGB 0..1 ; 'none' -> None."""
    if value is None:
        return default
    v = str(value).strip().lower()
    if v in ("", "none", "transparent"):
        return None
    if v.startswith("#"):
        h = v[1:]
        try:
            if len(h) == 3:
                return tuple(int(c * 2, 16) / 255.0 for c in h)
            if len(h) >= 6:
                return (
                    int(h[0:2], 16) / 255.0,
                    int(h[2:4], 16) / 255.0,
                    int(h[4:6], 16) / 255.0,
                )
        except ValueError:
            return default
        return default
    return _SVG_NAMED_COLORS.get(v, default)


def _parse_style(style: str | None) -> dict:
    """Parser un attribut style="fill:#fff;stroke:none" -> dict."""
    out: dict[str, str] = {}
    for part in str(style or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _fmt_num(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


_SVG_NUM = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _svg_arc_to_cubics(x0, y0, rx, ry, phi_deg, large, sweep, x1, y1):
    """Arc SVG (paramétrage endpoint) -> liste de cubiques ((c1),(c2),(p))."""
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0 or (x0 == x1 and y0 == y1):
        return []
    phi = math.radians(phi_deg)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx, dy = (x0 - x1) / 2.0, (y0 - y1) / 2.0
    x1p = cos_p * dx + sin_p * dy
    y1p = -sin_p * dx + cos_p * dy
    lam = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if lam > 1:
        s = math.sqrt(lam)
        rx *= s
        ry *= s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if bool(large) == bool(sweep):
        co = -co
    cxp = co * rx * y1p / ry
    cyp = -co * ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (x0 + x1) / 2.0
    cy = sin_p * cxp + cos_p * cyp + (y0 + y1) / 2.0

    def angle(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        n = math.hypot(ux, uy) * math.hypot(vx, vy)
        a = math.acos(max(-1.0, min(1.0, dot / n))) if n else 0.0
        if ux * vy - uy * vx < 0:
            a = -a
        return a

    theta1 = angle(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = angle(
        (x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry
    )
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi
    segs = max(1, int(math.ceil(abs(dtheta) / (math.pi / 2.0))))
    delta = dtheta / segs

    def pt(tt):
        return (
            cx + rx * math.cos(tt) * cos_p - ry * math.sin(tt) * sin_p,
            cy + rx * math.cos(tt) * sin_p + ry * math.sin(tt) * cos_p,
        )

    def deriv(tt):
        return (
            -rx * math.sin(tt) * cos_p - ry * math.cos(tt) * sin_p,
            -rx * math.sin(tt) * sin_p + ry * math.cos(tt) * cos_p,
        )

    cubics = []
    t = theta1
    for _ in range(segs):
        t2 = t + delta
        k = 4.0 / 3.0 * math.tan(delta / 4.0)
        p1 = pt(t)
        p2 = pt(t2)
        d1 = deriv(t)
        d2 = deriv(t2)
        c1 = (p1[0] + k * d1[0], p1[1] + k * d1[1])
        c2 = (p2[0] - k * d2[0], p2[1] - k * d2[1])
        cubics.append((c1, c2, p2))
        t = t2
    return cubics


def _svg_path_ops(d: str, m: tuple) -> list[bytes]:
    """Convertir un attribut d SVG en opérateurs de tracé PDF (affine m appliquée).

    Lexer dédié : les flags des arcs (A/a) sont des caractères 0/1 accolables
    (ex. « A12 12 0 000 12 » = rx ry rot large sweep x y), donc lus 1 par 1.
    """
    ops: list[bytes] = []
    cur = [0.0, 0.0]
    sub_start = [0.0, 0.0]
    prev_cubic: tuple[float, float] | None = None
    prev_quad: tuple[float, float] | None = None
    n = len(d)
    i = 0
    cmd: str | None = None

    def pt(x, y):
        return _affine_apply(m, x, y)

    def skip_sep(i):
        while i < n and d[i] in " \t\r\n,":
            i += 1
        return i

    def read_num(i):
        i = skip_sep(i)
        mch = _SVG_NUM.match(d, i)
        if not mch:
            return None, i
        return float(mch.group(0)), mch.end()

    def read_flag(i):
        i = skip_sep(i)
        if i < n and d[i] in "01":
            return d[i] == "1", i + 1
        v, i2 = read_num(i)
        return (v is not None and v != 0), i2

    def emit_m(x, y):
        p = pt(x, y)
        ops.append(f"{_fmt_num(p[0])} {_fmt_num(p[1])} m".encode())

    def emit_l(x, y):
        p = pt(x, y)
        ops.append(f"{_fmt_num(p[0])} {_fmt_num(p[1])} l".encode())

    def emit_c(c1, c2, p):
        pc1, pc2, pp = pt(*c1), pt(*c2), pt(*p)
        ops.append(
            f"{_fmt_num(pc1[0])} {_fmt_num(pc1[1])} {_fmt_num(pc2[0])} {_fmt_num(pc2[1])} {_fmt_num(pp[0])} {_fmt_num(pp[1])} c".encode()
        )

    def read_nums(i, count):
        vals = []
        for _ in range(count):
            v, i = read_num(i)
            if v is None:
                return None, i
            vals.append(v)
        return vals, i

    while i < n:
        ch = d[i]
        if ch in "MmLlHhVvCcSsQqTtAaZz":
            cmd = ch
            i += 1
            if cmd.upper() == "Z":
                ops.append(b"h")
                cur = list(sub_start)
                prev_cubic = prev_quad = None
                cmd = None
            continue
        if cmd is None:
            i = skip_sep(i)
            continue
        base = cmd.upper()
        rel = cmd.islower()
        if base == "M":
            vals, i = read_nums(i, 2)
            if not vals:
                # pas un nombre ici : si c'est une lettre de commande elle sera
                # lue au tour suivant, sinon on avance pour éviter une boucle infinie
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            x, y = vals
            if rel:
                x += cur[0]
                y += cur[1]
            emit_m(x, y)
            cur = [x, y]
            sub_start = [x, y]
            prev_cubic = prev_quad = None
            cmd = "l" if rel else "L"
        elif base == "L":
            vals, i = read_nums(i, 2)
            if not vals:
                # pas un nombre ici : si c'est une lettre de commande elle sera
                # lue au tour suivant, sinon on avance pour éviter une boucle infinie
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            x, y = vals
            if rel:
                x += cur[0]
                y += cur[1]
            emit_l(x, y)
            cur = [x, y]
            prev_cubic = prev_quad = None
        elif base == "H":
            vals, i = read_nums(i, 1)
            if not vals:
                # pas un nombre ici : si c'est une lettre de commande elle sera
                # lue au tour suivant, sinon on avance pour éviter une boucle infinie
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            x = vals[0] + (cur[0] if rel else 0.0)
            emit_l(x, cur[1])
            cur[0] = x
            prev_cubic = prev_quad = None
        elif base == "V":
            vals, i = read_nums(i, 1)
            if not vals:
                # pas un nombre ici : si c'est une lettre de commande elle sera
                # lue au tour suivant, sinon on avance pour éviter une boucle infinie
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            y = vals[0] + (cur[1] if rel else 0.0)
            emit_l(cur[0], y)
            cur[1] = y
            prev_cubic = prev_quad = None
        elif base == "C":
            vals, i = read_nums(i, 6)
            if not vals:
                # pas un nombre ici : si c'est une lettre de commande elle sera
                # lue au tour suivant, sinon on avance pour éviter une boucle infinie
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            x1, y1, x2, y2, x, y = vals
            if rel:
                x1 += cur[0]; y1 += cur[1]
                x2 += cur[0]; y2 += cur[1]
                x += cur[0]; y += cur[1]
            emit_c((x1, y1), (x2, y2), (x, y))
            prev_cubic = (x2, y2)
            cur = [x, y]
            prev_quad = None
        elif base == "S":
            vals, i = read_nums(i, 4)
            if not vals:
                # pas un nombre ici : si c'est une lettre de commande elle sera
                # lue au tour suivant, sinon on avance pour éviter une boucle infinie
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            x2, y2, x, y = vals
            if rel:
                x2 += cur[0]; y2 += cur[1]
                x += cur[0]; y += cur[1]
            if prev_cubic is not None:
                x1 = 2 * cur[0] - prev_cubic[0]
                y1 = 2 * cur[1] - prev_cubic[1]
            else:
                x1, y1 = cur
            emit_c((x1, y1), (x2, y2), (x, y))
            prev_cubic = (x2, y2)
            cur = [x, y]
            prev_quad = None
        elif base == "Q":
            vals, i = read_nums(i, 4)
            if not vals:
                # pas un nombre ici : si c'est une lettre de commande elle sera
                # lue au tour suivant, sinon on avance pour éviter une boucle infinie
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            x1, y1, x, y = vals
            if rel:
                x1 += cur[0]; y1 += cur[1]
                x += cur[0]; y += cur[1]
            emit_c(
                (cur[0] + 2.0 / 3.0 * (x1 - cur[0]), cur[1] + 2.0 / 3.0 * (y1 - cur[1])),
                (x + 2.0 / 3.0 * (x1 - x), y + 2.0 / 3.0 * (y1 - y)),
                (x, y),
            )
            prev_quad = (x1, y1)
            cur = [x, y]
            prev_cubic = None
        elif base == "T":
            vals, i = read_nums(i, 2)
            if not vals:
                # pas un nombre ici : si c'est une lettre de commande elle sera
                # lue au tour suivant, sinon on avance pour éviter une boucle infinie
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            x, y = vals
            if rel:
                x += cur[0]
                y += cur[1]
            if prev_quad is not None:
                x1 = 2 * cur[0] - prev_quad[0]
                y1 = 2 * cur[1] - prev_quad[1]
            else:
                x1, y1 = cur
            emit_c(
                (cur[0] + 2.0 / 3.0 * (x1 - cur[0]), cur[1] + 2.0 / 3.0 * (y1 - cur[1])),
                (x + 2.0 / 3.0 * (x1 - x), y + 2.0 / 3.0 * (y1 - y)),
                (x, y),
            )
            prev_quad = (x1, y1)
            cur = [x, y]
            prev_cubic = None
        elif base == "A":
            rx, i = read_num(i)
            ry, i = read_num(i)
            phi, i = read_num(i)
            large, i = read_flag(i)
            sweep, i = read_flag(i)
            vals, i = read_nums(i, 2)
            if rx is None or ry is None or phi is None or not vals:
                if not (i < n and d[i] in "MmLlHhVvCcSsQqTtAaZz"):
                    i += 1
                continue
            x, y = vals
            if rel:
                x += cur[0]
                y += cur[1]
            for c1, c2, p in _svg_arc_to_cubics(
                cur[0], cur[1], rx, ry, phi, large, sweep, x, y
            ):
                emit_c(c1, c2, p)
            cur = [x, y]
            prev_cubic = prev_quad = None
        else:
            i = skip_sep(i)
    return ops


def _svg_walk(elem, state: dict, m: tuple, out: list[bytes]) -> None:
    """Parcourir l'arbre SVG en héritant fill/stroke/transform, émettre les paths."""
    tag = elem.tag.split("}")[-1] if isinstance(elem.tag, str) else ""
    if tag in ("defs", "metadata", "title", "desc", "style"):
        return
    style = _parse_style(elem.get("style"))

    def attr(key, cur):
        return style.get(key, elem.get(key, cur))

    new = {
        "fill": attr("fill", state["fill"]),
        "stroke": attr("stroke", state["stroke"]),
        "stroke_width": attr("stroke-width", state["stroke_width"]),
        "fill_rule": attr("fill-rule", state["fill_rule"]),
    }
    # le transform de l'élément s'applique AVANT le mapping viewBox -> boîte PDF
    m2 = _affine_compose(_parse_transform(elem.get("transform")), m)
    if tag == "path":
        path_ops = _svg_path_ops(elem.get("d", ""), m2)
        if path_ops:
            fill = _svg_color(new["fill"], default=(0.0, 0.0, 0.0))
            stroke = _svg_color(new["stroke"], default=None)
            try:
                sw = float(new["stroke_width"]) if new["stroke_width"] else 1.0
            except ValueError:
                sw = 1.0
            a, b, c, d, _e, _f = m2
            scale = math.sqrt(abs(a * d - b * c)) or 1.0
            out.append(b"q")
            if fill is not None:
                out.append(f"{fill[0]:.3f} {fill[1]:.3f} {fill[2]:.3f} rg".encode())
            if stroke is not None:
                out.append(f"{stroke[0]:.3f} {stroke[1]:.3f} {stroke[2]:.3f} RG".encode())
                out.append(f"{_fmt_num(sw * scale)} w".encode())
            out.extend(path_ops)
            evenodd = str(new["fill_rule"]).strip().lower() == "evenodd"
            if fill is not None and stroke is not None:
                out.append(b"B*" if evenodd else b"B")
            elif fill is not None:
                out.append(b"f*" if evenodd else b"f")
            else:
                out.append(b"S")
            out.append(b"Q")
    for child in elem:
        _svg_walk(child, new, m2, out)


def _svg_to_pdf_ops(
    data: bytes, box_x: float, box_y: float, box_w: float, box_h: float
) -> list[bytes]:
    """Convertir un SVG en opérateurs PDF tracés dans la boîte (x, y, w, h).

    box_y est le BAS de la boîte en coordonnées PDF (y vers le haut) ; le
    viewBox SVG (y vers le bas) est mis à l'échelle (conservé) et centré,
    avec retournement de l'axe Y.
    """
    root = ET.fromstring(data)
    vb = root.get("viewBox")
    if vb:
        parts = [float(v) for v in re.split(r"[\s,]+", vb.strip()) if v]
        vx, vy, vw, vh = (parts + [0.0, 0.0, 24.0, 24.0])[:4]
    else:
        w = float(re.sub(r"[^0-9.]", "", root.get("width") or "24") or 24)
        h = float(re.sub(r"[^0-9.]", "", root.get("height") or "24") or 24)
        vx, vy, vw, vh = 0.0, 0.0, w, h
    if vw <= 0 or vh <= 0:
        return []
    s = min(box_w / vw, box_h / vh)
    e = box_x + (box_w - vw * s) / 2.0 - s * vx
    f = box_y + box_h + s * vy
    pdf_m = (s, 0.0, 0.0, -s, e, f)
    out: list[bytes] = []
    state = {"fill": "#000000", "stroke": None, "stroke_width": "1", "fill_rule": "nonzero"}
    _svg_walk(root, state, pdf_m, out)
    return out


def _cover_logo_ops(vehicle: dict) -> list[bytes]:
    """Logo de la marque (SVG brands/) en haut à droite de la page de garde."""
    url = str(vehicle.get("brand_logo") or "")
    name = os.path.basename(url.split("?")[0]) if url else ""
    if not name.lower().endswith(".svg"):
        return []
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brands", name)
    data = _read_bytes(path)
    if not data:
        return []
    box = 36.0
    try:
        return _svg_to_pdf_ops(data, PAGE_W - MARGIN - box, PAGE_H - 86.0 - box, box, box)
    except Exception:
        _LOGGER.warning("Logo SVG illisible, ignoré dans le PDF : %s", name, exc_info=True)
        return []


def _cover_page(doc: PdfDoc, config_path: str, vehicle: dict, lang: str, page_index: int) -> None:
    L = LABELS.get(lang, LABELS["en"])
    ops: list[bytes] = []
    ops.append(op_text_centered(PAGE_H - 90, 24, True, L["cover_title"]))
    ops.append(op_text_centered(PAGE_H - 118, 16, False, vehicle.get("name") or ""))
    ops.extend(_cover_logo_ops(vehicle))
    photo_url = vehicle.get("photo") or ""
    photo_data = _read_bytes(_file_path(config_path, PHOTOS_DIR, photo_url)) if photo_url else None
    info_y = PAGE_H - 170
    if photo_data:
        try:
            if photo_data[:2] == b"\xff\xd8":
                name = doc.add_jpeg(photo_data)
            elif photo_data[:8] == b"\x89PNG\r\n\x1a\n":
                w, h, rgb = _png_to_rgb(photo_data)
                name = doc.add_rgb(w, h, rgb)
            else:
                name = None
            if name:
                orient = (
                    _jpeg_exif_orientation(photo_data)
                    if photo_data[:2] == b"\xff\xd8"
                    else 1
                )
                iw, ih = _jpeg_size(photo_data) if photo_data[:2] == b"\xff\xd8" else (w, h)
                box_w, box_h = 260.0, 260.0
                dw, dh = _fit_dims(iw, ih, orient, box_w, box_h)
                ops.append(
                    op_image_oriented(name, (PAGE_W - dw) / 2, info_y - dh, iw, ih, orient, dw, dh)
                )
                info_y -= dh + 24
        except Exception:
            pass
    brand_model = " · ".join(x for x in [vehicle.get("brand"), vehicle.get("model")] if x)
    if vehicle.get("model_year"):
        brand_model += f" ({vehicle['model_year']})"
    today = date.today().isoformat()
    def _fmt_bar(v):
        if v is None or v == "":
            return "\u2014"
        text = f"{float(v):g}"
        return text.replace(".", ",") if lang == "fr" else text

    tp_front = vehicle.get("tire_pressure_front")
    tp_rear = vehicle.get("tire_pressure_rear")
    lines = [
        (L["brand_model"], brand_model or "—"),
        (L["registration"], vehicle.get("registration") or "—"),
        (
            L["first_registration_date"],
            _fmt_date(
                (vehicle.get("first_registration_date") or vehicle.get("purchase_date") or ""),
                lang,
            )
            or "—",
        ),
        (L["odometer"], f"{vehicle.get('odometer', 0):,} km".replace(",", " "),),
    ]
    if tp_front is not None or tp_rear is not None:
        lines.append(
            (L["tire_pressure"], f"{_fmt_bar(tp_front)} / {_fmt_bar(tp_rear)} bar")
        )
    lines.append((L["exported"], _fmt_date(today, lang)))
    y = info_y
    for label, value in lines:
        ops.append(op_text(MARGIN + 60, y, 11, True, label + " :"))
        ops.append(op_text(MARGIN + 200, y, 11, False, value))
        y -= 22
    ops.append(op_footer(page_index, str(vehicle.get("name") or ""), lang))
    doc.add_page(ops)


def _cost_summary(
    entries: list[dict], vehicle: dict, today: str | None = None
) -> tuple[float, float | None]:
    """Total des coûts et moyenne annuelle du carnet.

    La moyenne porte sur la période couverte par le carnet : de la première
    entrée datée jusqu'à aujourd'hui (repli : date de 1ère immatriculation, puis 1er janvier
    de l'année-modèle). Période < 30 jours -> moyenne non calculable (None).
    """
    total = 0.0
    dates: list[str] = []
    for h in entries:
        c = h.get("cost")
        if isinstance(c, bool):
            continue
        if isinstance(c, (int, float)):
            total += float(c)
        elif c not in (None, ""):
            try:
                total += float(str(c).replace(",", "."))
            except ValueError:
                pass
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", str(h.get("date") or ""))
        if m:
            dates.append(m.group(1))
    start: str | None = None
    if dates:
        start = min(dates)
    if start is None:
        _frd = vehicle.get("first_registration_date") or vehicle.get("purchase_date") or ""
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", str(_frd))
        if m:
            start = m.group(1)
    if start is None:
        try:
            my = int(vehicle.get("model_year"))
        except (TypeError, ValueError):
            my = 0
        if 1900 <= my <= 9999:
            start = f"{my}-01-01"
    avg: float | None = None
    if start:
        end = today or date.today().isoformat()
        try:
            days = (date.fromisoformat(end) - date.fromisoformat(start)).days
        except ValueError:
            days = -1
        if days >= 30:
            avg = total / (days / 365.25)
    return total, avg


def _table_pages(doc: PdfDoc, entries: list[dict], vehicle: dict, lang: str, start_index: int) -> int:
    L = LABELS.get(lang, LABELS["en"])
    cols = [
        (L["col_date"], 70),
        (L["col_km"], 55),
        (L["col_actions"], 220),
        (L["col_cost"], 60),
        (L["col_file"], 60),
    ]
    row_h = 18.0
    top = PAGE_H - MARGIN - 40
    bottom = MARGIN + 40
    page_index = start_index
    ops: list[bytes] = []

    def header() -> None:
        ops.append(op_text(MARGIN, top + 22, 15, True, f"{L['history_title']} ({len(entries)})"))
        x = MARGIN
        y = top
        ops.append(op_line(MARGIN, y + 6, PAGE_W - MARGIN, y + 6, 1.2))
        for label, width in cols:
            ops.append(op_text(x + 3, y - 8, 9, True, label))
            x += width
        ops.append(op_line(MARGIN, y - 14, PAGE_W - MARGIN, y - 14, 0.7))
        return y - 14

    y = header()
    if not entries:
        ops.append(op_text(MARGIN, y - 20, 10, False, L["no_entries"]))
        y -= 24
    actions_x = MARGIN + sum(w for _, w in cols[:2]) + 3
    actions_max_chars = int((cols[2][1] - 6) / 4.6)  # ~46 cars à 9 pt
    line_h = 11.0
    for h in entries:
        actions = h.get("actions") or []
        if not isinstance(actions, list):
            actions = [actions]
        actions_s = " + ".join(str(a) for a in actions)
        # Toutes les natures sont affichées : retour à la ligne si besoin (plus de « … »)
        action_lines = _wrap_text(actions_s, actions_max_chars)
        needed = max(row_h, len(action_lines) * line_h + 7.0)
        if y - needed < bottom:
            ops.append(op_footer(page_index, L["cover_title"], lang))
            doc.add_page(ops)
            page_index += 1
            ops = []
            y = header()
        x = MARGIN
        vals = [
            _fmt_date(h.get("date") or "", lang),
            f"{h.get('km', ''):,} km".replace(",", " ") if h.get("km") is not None else "",
            None,  # colonne Natures dessinée ligne par ligne ci-dessous
            (_fmt_cost(h.get("cost"), lang) if h.get("cost") is not None else ""),
            (os.path.basename(str(h.get("invoice_url") or "")).split(".")[-1].upper() if h.get("invoice_url") else ""),
        ]
        for (label, width), val in zip(cols, vals):
            if val is None:
                x += width
                continue
            if label == L["col_km"] or label == L["col_cost"]:
                w = len(str(val)) * 4.5
                ops.append(op_text(x + width - 4 - w, y - 12, 9, False, val))
            else:
                ops.append(op_text(x + 3, y - 12, 9, False, val))
            x += width
        for i, line in enumerate(action_lines):
            ops.append(op_text(actions_x, y - 12 - i * line_h, 9, False, line))
        y -= needed
        ops.append(op_line(MARGIN, y + 4, PAGE_W - MARGIN, y + 4, 0.4))
    # Récapitulatif des coûts : total + moyenne annuelle (1re entrée -> aujourd'hui)
    total, avg = _cost_summary(entries, vehicle)
    if y - 48 < bottom:
        ops.append(op_footer(page_index, L["cover_title"], lang))
        doc.add_page(ops)
        page_index += 1
        ops = []
        y = header()
    cost_x = MARGIN + sum(w for _, w in cols[:3])
    cost_w = cols[3][1]
    y -= 6
    ops.append(op_line(MARGIN, y + 6, PAGE_W - MARGIN, y + 6, 1.0))
    total_s = _fmt_cost(total, lang)
    avg_s = f"{_fmt_cost(avg, lang)}/{L['per_year']}" if avg is not None else "—"
    for label, val in ((L["total_cost"], total_s), (L["avg_year"], avg_s)):
        y -= 16
        ops.append(op_text(MARGIN, y, 10, True, label + " :"))
        ops.append(op_text(cost_x + cost_w - 4 - len(val) * 4.5, y, 10, True, val))
    ops.append(op_footer(page_index, L["cover_title"], lang))
    doc.add_page(ops)
    return page_index + 1


def _attachment_image_page(doc: PdfDoc, config_path: str, entry: dict, url: str, lang: str, page_index: int, with_title: bool) -> None:
    L = LABELS.get(lang, LABELS["en"])
    path = _file_path(config_path, INVOICE_DIR, url)
    data = _read_bytes(path)
    ops: list[bytes] = []
    y_title = PAGE_H - MARGIN
    if with_title:
        ops.append(op_text(MARGIN, y_title, 15, True, L["attachments"]))
        y_title -= 10
    caption = f"{_fmt_date(entry.get('date') or '', lang)} — {entry.get('actions')} — {os.path.basename(url)}"
    ops.append(op_text(MARGIN, y_title - 14, 9, False, _truncate(str(caption), 110)))
    ops.append(op_line(MARGIN, y_title - 20, PAGE_W - MARGIN, y_title - 20, 0.7))
    if data:
        try:
            orient = 1
            if data[:2] == b"\xff\xd8":
                name = doc.add_jpeg(data)
                iw, ih = _jpeg_size(data)
                orient = _jpeg_exif_orientation(data)
            elif data[:8] == b"\x89PNG\r\n\x1a\n":
                iw, ih, rgb = _png_to_rgb(data)
                name = doc.add_rgb(iw, ih, rgb)
            else:
                raise ValueError("format image inconnu")
            box_w = CONTENT_W
            box_h = y_title - 30 - (MARGIN + 30)
            dw, dh = _fit_dims(iw, ih, orient, box_w, box_h)
            ops.append(
                op_image_oriented(
                    name,
                    (PAGE_W - dw) / 2,
                    MARGIN + 30 + (box_h - dh),
                    iw,
                    ih,
                    orient,
                    dw,
                    dh,
                )
            )
        except Exception:
            ops.append(op_text(MARGIN, y_title - 40, 10, False, L["annex_hint"] + " " + os.path.basename(url)))
    else:
        ops.append(op_text(MARGIN, y_title - 40, 10, False, L["annex_hint"] + " " + os.path.basename(url)))
    ops.append(op_footer(page_index, L["attachments"], lang))
    doc.add_page(ops)


def _annex_page(doc: PdfDoc, entry: dict, url: str, lang: str, page_index: int) -> None:
    L = LABELS.get(lang, LABELS["en"])
    ops: list[bytes] = []
    ops.append(op_text(MARGIN, PAGE_H - MARGIN, 15, True, L["annex"]))
    ops.append(op_line(MARGIN, PAGE_H - MARGIN - 8, PAGE_W - MARGIN, PAGE_H - MARGIN - 8, 0.7))
    y = PAGE_H - MARGIN - 40
    actions = entry.get("actions") or []
    if not isinstance(actions, list):
        actions = [actions]
    ops.append(op_text(MARGIN, y, 10, False, f"{_fmt_date(entry.get('date') or '', lang)} — {' + '.join(str(a) for a in actions)}"))
    y -= 20
    ops.append(op_text(MARGIN, y, 10, True, L["annex_hint"]))
    y -= 20
    ops.append(op_text(MARGIN, y, 9, False, f"{L['open_link']} {url}"))
    ops.append(op_footer(page_index, L["attachments"], lang))
    doc.add_page(ops)


def build_logbook_pdf(
    config_path: str, vehicle: dict[str, Any], history: list[dict[str, Any]], lang: str
) -> bytes:
    """Construire le PDF complet du carnet. Retourne les octets du PDF."""
    L = LABELS.get(lang, LABELS["en"])
    doc = PdfDoc()
    # Tri du PLUS RÉCENT au plus ancien (page 2 + pièces jointes, même ordre) ;
    # les entrées sans date passent en dernier
    entries = sorted(
        history, key=lambda h: str(h.get("date") or ""), reverse=True
    )
    page_index = 1
    _cover_page(doc, config_path, vehicle, lang, page_index)
    page_index = _table_pages(doc, entries, vehicle, lang, page_index)
    atts = [h for h in entries if h.get("invoice_url")]
    if not atts:
        ops = [op_text(MARGIN, PAGE_H - MARGIN, 15, True, L["attachments"]),
               op_text(MARGIN, PAGE_H - MARGIN - 30, 10, False, L["no_attachments"]),
               op_footer(page_index, L["attachments"], lang)]
        doc.add_page(ops)
        page_index += 1
    for i, h in enumerate(atts):
        url = str(h["invoice_url"])
        ext = os.path.basename(url).rsplit(".", 1)[-1].lower() if "." in url else ""
        if ext == "pdf":
            data = _read_bytes(_file_path(config_path, INVOICE_DIR, url))
            if data:
                try:
                    doc.import_pdf(data)
                    continue
                except Exception as err:
                    _LOGGER.warning(
                        "Fusion PDF impossible pour %s : %s: %s",
                        url,
                        type(err).__name__,
                        err,
                    )
            _annex_page(doc, h, url, lang, page_index)
        else:
            _attachment_image_page(doc, config_path, h, url, lang, page_index, with_title=(i == 0))
        page_index += 1
    return doc.build()


def export_logbook_pdf(
    config_path: str,
    vehicle_id: str,
    vehicle: dict[str, Any],
    history: list[dict[str, Any]],
    lang: str,
) -> str:
    """Générer le PDF et l'écrire dans www/pitstop_log/exports/. Retourne l'URL /local/."""
    import re as _re

    safe = _re.sub(r"[^a-z0-9_]+", "_", str(vehicle_id).lower()).strip("_") or "vehicle"
    pdf = build_logbook_pdf(config_path, vehicle, history, lang)
    out_dir = os.path.join(config_path, EXPORTS_DIR)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{safe}.pdf")
    with open(out_path, "wb") as f:
        f.write(pdf)
    return f"{EXPORTS_URL_PREFIX}/{safe}.pdf"
