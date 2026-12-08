"""Gercek Excel dosyasi (.xlsx) yazar: tek sayfa, kalin ve sabit baslik satiri, sutun genislikleri.

Ek kutuphane gerekmez; .xlsx bir zip icindeki birkac xml dosyasidir. Metinler hucre icine (inlineStr)
yazilir, sayilar sayi olarak; boylece Excel'de toplama/suzme dogrudan calisir.
"""
from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

_YASAK = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # xml'de bulunamayan denetim karakterleri

_ICERIK_TURLERI = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""
_KOK_ILISKI = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
_KITAP_ILISKI = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
# stil 0: normal, stil 1: kalin baslik (gri zemin)
_STILLER = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="11"/><name val="Arial"/></font><font><b/><sz val="11"/><name val="Arial"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFE2E8F0"/></patternFill></fill></fills>
<borders count="1"><border/></borders>
<cellStyleXfs count="1"><xf/></cellStyleXfs>
<cellXfs count="2"><xf fontId="0"/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/></cellXfs>
</styleSheet>"""


def _sutun_harfi(i: int) -> str:
    ad = ""
    i += 1
    while i:
        i, k = divmod(i - 1, 26)
        ad = chr(65 + k) + ad
    return ad


def _hucre(ref: str, deger, stil: int = 0) -> str:
    s = f' s="{stil}"' if stil else ""
    if isinstance(deger, bool) or deger is None:
        deger = "" if deger is None else ("evet" if deger else "hayır")
    if isinstance(deger, (int, float)):
        return f'<c r="{ref}"{s}><v>{deger}</v></c>'
    metin = escape(_YASAK.sub("", str(deger)))
    return f'<c r="{ref}"{s} t="inlineStr"><is><t xml:space="preserve">{metin}</t></is></c>'


def yaz(basliklar: list[str], satirlar: list[list], sayfa_adi: str = "Rapor") -> bytes:
    genislik = [len(str(b)) for b in basliklar]
    for satir in satirlar:
        for i, d in enumerate(satir[:len(genislik)]):
            genislik[i] = max(genislik[i], len(str(d if d is not None else "")))
    sutunlar = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{min(max(g, 6), 50) + 2}" customWidth="1"/>'
                       for i, g in enumerate(genislik))
    xml_satirlar = ['<row r="1">' + "".join(_hucre(f"{_sutun_harfi(i)}1", b, 1) for i, b in enumerate(basliklar)) + "</row>"]
    for n, satir in enumerate(satirlar, start=2):
        xml_satirlar.append(f'<row r="{n}">' + "".join(_hucre(f"{_sutun_harfi(i)}{n}", d) for i, d in enumerate(satir)) + "</row>")
    sayfa = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
             '</sheetView></sheetViews>'
             f'<cols>{sutunlar}</cols><sheetData>{"".join(xml_satirlar)}</sheetData>'
             f'<autoFilter ref="A1:{_sutun_harfi(max(len(basliklar) - 1, 0))}{max(len(satirlar) + 1, 1)}"/>'
             '</worksheet>')
    kitap = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
             f'<sheets><sheet name="{escape(sayfa_adi[:31])}" sheetId="1" r:id="rId1"/></sheets>'
             '<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
             f"'{escape(sayfa_adi[:31])}'!$A$1:${_sutun_harfi(max(len(basliklar) - 1, 0))}${max(len(satirlar) + 1, 1)}"
             '</definedName></definedNames></workbook>')
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _ICERIK_TURLERI)
        z.writestr("_rels/.rels", _KOK_ILISKI)
        z.writestr("xl/workbook.xml", kitap)
        z.writestr("xl/_rels/workbook.xml.rels", _KITAP_ILISKI)
        z.writestr("xl/styles.xml", _STILLER)
        z.writestr("xl/worksheets/sheet1.xml", sayfa)
    return tampon.getvalue()
