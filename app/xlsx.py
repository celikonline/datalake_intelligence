"""Bağımlılıksız, en küçük Excel yazıcısı: yalnız metin ve sayı hücreleri.

Metin satır içi yazılır; "=" ile başlayan değer formül olarak çalışmaz.
"""

import io
import re
import zipfile
from xml.sax.saxutils import escape

HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
NS = "http://schemas.openxmlformats.org"
MAIN = f"{NS}/spreadsheetml/2006/main"
REL = f"{NS}/officeDocument/2006/relationships"
TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _cell(value) -> str:
    if value is None:
        return "<c/>"
    if isinstance(value, bool):
        value = "Evet" if value else "Hayır"
    if isinstance(value, int | float) and abs(value) < 1e15:
        return f"<c><v>{value!r}</v></c>"
    text = escape(_BAD.sub("", str(value))[:32000])
    return f'<c t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _names(titles: list[str]) -> list[str]:
    """Excel kuralı: en çok 31 karakter, []:*?/\\ yok, büyük/küçük harften bağımsız tekil."""
    out: list[str] = []
    for title in titles:
        base = re.sub(r"[\[\]:*?/\\]", " ", _BAD.sub("", title)).strip(" '")[:31] or "Sayfa"
        name, n = base, 1
        while name.lower() in {x.lower() for x in out}:
            n += 1
            name = f"{base[:27]} {n}"
        out.append(name)
    return out


def write(sheets: list[tuple[str, list[list]]]) -> bytes:
    """sheets: (ad, satırlar)."""
    out = io.BytesIO()
    ids = range(1, len(sheets) + 1)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", (
            f'{HEAD}<Types xmlns="{NS}/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{TYPE}.sheet.main+xml"/>'
            + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                      f'ContentType="{TYPE}.worksheet+xml"/>' for i in ids) + "</Types>"))
        z.writestr("_rels/.rels", (
            f'{HEAD}<Relationships xmlns="{NS}/package/2006/relationships"><Relationship Id="rId1" '
            f'Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'))
        z.writestr("xl/_rels/workbook.xml.rels", (
            f'{HEAD}<Relationships xmlns="{NS}/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{i}" Type="{REL}/worksheet" '
                      f'Target="worksheets/sheet{i}.xml"/>' for i in ids) + "</Relationships>"))
        names = _names([name for name, _ in sheets])
        z.writestr("xl/workbook.xml", (
            f'{HEAD}<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets>'
            + "".join(f'<sheet name="{escape(n, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>'
                      for i, n in zip(ids, names, strict=True)) + "</sheets></workbook>"))
        for i, (_, rows) in zip(ids, sheets, strict=True):
            body = "".join(f"<row>{''.join(map(_cell, row))}</row>" for row in rows)
            z.writestr(f"xl/worksheets/sheet{i}.xml",
                       f'{HEAD}<worksheet xmlns="{MAIN}"><sheetData>{body}</sheetData></worksheet>')
    return out.getvalue()
