"""Excel (.xlsx) ve CSV okuyucu: başlığı bulur, kolon türlerini tahmin eder, değerleri çevirir.

Bağımlılığı yoktur. Dosyadaki formül çalıştırılmaz; Excel'in kaydettiği son değer okunur.
"""

import csv
import io
import re
import zipfile
from collections import Counter
from collections.abc import Callable
from datetime import date
from datetime import timedelta
from xml.etree import ElementTree

from .config import fold

MAX_ROWS, MAX_COLS, MAX_CELLS, MAX_UNPACKED = 100_000, 60, 2_000_000, 150_000_000
MAX_TEXT = 200
TYPES = ("text", "number", "number_en", "date", "date_us", "skip")
BLANK = {"", "-", "–", "—", "n/a", "#n/a", "#yok", "null", "none", "#sayı/0!", "#div/0!", "#başv!",
         "#ref!", "#değer!", "#value!"}
MONTHS = {m: i + 1 for i, m in enumerate(
    ("ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim",
     "kasim", "aralik"))}
_TR = re.compile(r"[-+]?(?:[1-9]\d{0,2}(?:\.\d{3})+|\d+)(?:,\d+)?(?:[eE][-+]\d+)?")
_EN = re.compile(r"[-+]?(?:[1-9]\d{0,2}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]\d+)?")
_GROUPED = re.compile(r"[-+]?[1-9]\d{0,2}(?:\.\d{3})+")
_CODE = re.compile(r"0\d+|\d{11,}")  # baştaki sıfırı veya uzunluğu anlamlı numara
_TIME = r"(?:[T ]+\d{1,2}:\d{2}.*)?"
_ISO = re.compile(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?" + _TIME)
_DAY = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})" + _TIME)
_IDS = {"no", "kod", "kodu", "id", "numara", "numarasi", "tckn", "vkn", "yil", "ay", "telefon"}


class FileError(ValueError):
    pass


# --- Excel --------------------------------------------------------------------


def _tag(el) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _attr(el, name: str) -> str:
    return next((v for k, v in el.attrib.items() if k.rsplit("}", 1)[-1] == name), "")


def _date_styles(z: zipfile.ZipFile) -> set[int]:
    """Tarih olarak biçimlenmiş hücre stillerinin sıra numaraları."""
    if "xl/styles.xml" not in z.namelist():
        return set()
    root = ElementTree.fromstring(z.read("xl/styles.xml"))
    dates = {14, 15, 16, 17, 22, *range(27, 37), *range(50, 59)}
    for f in root.iter():
        if _tag(f) == "numFmt":
            code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", _attr(f, "formatCode")).lower()
            if re.search(r"[yd]|mmm", code):
                dates.add(int(_attr(f, "numFmtId")))
    xfs = next((e for e in root if _tag(e) == "cellXfs"), ())
    return {i for i, x in enumerate(xfs) if int(_attr(x, "numFmtId") or 0) in dates}


def _column(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def _excel(raw: bytes, sheet: str | None) -> tuple[list[str], str, list[tuple[int, list]]]:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
            raise FileError("Dosyanın içeriği çok büyük")
        book = ElementTree.fromstring(z.read("xl/workbook.xml"))
        rels = {_attr(r, "Id"): _attr(r, "Target")
                for r in ElementTree.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        sheets = {
            _attr(s, "name"): rels.get(_attr(s, "id"), "") for s in book.iter()
            if _tag(s) == "sheet" and _attr(s, "state") in ("", "visible")
        }
        sheets = {k: v for k, v in sheets.items() if "worksheets/" in v}
        if not sheets:
            raise FileError("Dosyada okunabilir sayfa yok")
        chosen = sheet if sheet in sheets else next(iter(sheets))
        epoch = date(1904, 1, 1) if any(
            _tag(e) == "workbookPr" and _attr(e, "date1904") in ("1", "true") for e in book
        ) else date(1899, 12, 30)
        strings, dates = [], _date_styles(z)
        if "xl/sharedStrings.xml" in z.namelist():
            for _, el in ElementTree.iterparse(z.open("xl/sharedStrings.xml")):
                if _tag(el) == "si":
                    # rPh okunuş bilgisidir, metnin parçası değildir.
                    strings.append("".join(
                        t.text or "" for part in el for t in
                        ([part] if _tag(part) == "t" else part if _tag(part) == "r" else [])
                        if _tag(t) == "t"))
                    el.clear()
        target = sheets[chosen].lstrip("/")
        rows, body, number, cells = [], None, 0, 0
        path = target if target.startswith("xl/") else f"xl/{target}"
        for event, el in ElementTree.iterparse(z.open(path), events=("start", "end")):
            kind = _tag(el)
            if event == "start":
                body = el if kind == "sheetData" else body
                continue
            if kind != "row":
                continue
            number = int(_attr(el, "r") or number + 1)
            row: list = []
            for c in el:
                value = _excel_value(c, strings, dates, epoch)
                at = _column(_attr(c, "r")) if _attr(c, "r") else len(row)
                if value is None:
                    if not _attr(c, "r"):
                        row.append(None)
                    continue
                if at >= MAX_COLS:
                    raise FileError(f"En çok {MAX_COLS} kolon okunabilir")
                row += [None] * (at + 1 - len(row))
                row[at] = value
            if body is not None:
                body.clear()
            if any(v is not None for v in row):
                rows.append((number, row))
                cells += len(row)
                _limit(len(rows), cells)
        return list(sheets), chosen, rows


def _excel_value(c, strings: list[str], dates: set[int], epoch: date):
    kind = _attr(c, "t") or "n"
    if kind == "inlineStr":
        text = "".join(t.text or "" for t in c.iter() if _tag(t) == "t")
        return text.strip() or None
    v = next((e.text for e in c if _tag(e) == "v"), None)
    if v is None or kind == "e":
        return None
    if kind == "s":
        return strings[int(v)].strip() or None
    if kind == "b":
        return "Evet" if v == "1" else "Hayır"
    if kind in ("str", "d"):
        return v.strip() or None
    number = float(v)
    if int(_attr(c, "s") or 0) in dates and 1 <= number < 2_958_466:
        return epoch + timedelta(int(number))
    return number


# --- CSV ----------------------------------------------------------------------


def _csv(raw: bytes) -> tuple[list[tuple[int, list]], str]:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", "replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:  # Türkçe Windows'un varsayılanı
            text = raw.decode("cp1254", "replace")
    if "\0" in text[:4000]:
        raise FileError("Dosya CSV gibi görünmüyor")
    fixed = re.match(r"sep=(.)\r?\n", text)
    if fixed:
        text = text[fixed.end():]
    head = "\n".join([x for x in text[:200_000].splitlines() if x.strip()][:20])

    def steady(d: str) -> int:
        """Aynı sayıda kolona bölünen satır sayısı."""
        widths = Counter(len(r) for r in csv.reader(io.StringIO(head), delimiter=d))
        return max((n for w, n in widths.items() if w > 1), default=0)

    mark = fixed[1] if fixed else max(";\t|,", key=steady)
    rows, cells = [], 0
    for i, r in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=mark), 1):
        row = [v.strip() or None for v in r]
        while row and row[-1] is None:
            row.pop()
        if row:
            if len(row) > MAX_COLS:
                raise FileError(f"En çok {MAX_COLS} kolon okunabilir")
            rows.append((i, row))
            cells += len(row)
            _limit(len(rows), cells)
    return rows, mark


def _limit(rows: int, cells: int) -> None:
    if rows > MAX_ROWS + 20 or cells > MAX_CELLS:
        raise FileError(f"Dosya çok büyük: en çok {MAX_ROWS:,} satır okunabilir".replace(",", "."))


# --- Değerler -----------------------------------------------------------------


def _plain(text: str) -> str:
    """Sayının yanındaki yüzde, TL ve boşlukları atar."""
    text = re.sub(r"[\s\u00a0\u202f]", "", text).replace("−", "-")
    return re.sub(r"(?i)^₺|(?:₺|TL|TRY)$|^%|%$", "", text)


def _number(v, pattern: re.Pattern, group: str, point: str) -> float | None:
    if isinstance(v, float):
        return v
    if not isinstance(v, str):
        return None
    text = _plain(v)
    return float(text.replace(group, "").replace(point, ".")) if pattern.fullmatch(text) else None


def _day(v, us: bool = False) -> date | None:
    if isinstance(v, date):
        return v
    if not isinstance(v, str):
        return None
    if m := _ISO.fullmatch(v):
        y, mo, d = int(m[1]), int(m[2]), int(m[3] or 1)
    elif m := _DAY.fullmatch(v):
        d, mo, y = int(m[1]), int(m[2]), int(m[3])
        if us:
            d, mo = mo, d
    else:
        words = fold(v).split()
        if len(words) == 2 and words[0] in MONTHS and re.fullmatch(r"\d{4}", words[1]):
            y, mo, d = int(words[1]), MONTHS[words[0]], 1
        elif (len(words) == 3 and words[1] in MONTHS and re.fullmatch(r"\d{1,2}", words[0])
              and re.fullmatch(r"\d{4}", words[2])):
            y, mo, d = int(words[2]), MONTHS[words[1]], int(words[0])
        else:
            return None
    try:
        return date(y, mo, d) if 1900 <= y <= 2100 else None
    except ValueError:
        return None


def _text(v) -> str:
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    return v.isoformat() if isinstance(v, date) else v[:MAX_TEXT]


READ: dict[str, Callable] = {
    "text": _text,
    "number": lambda v: _number(v, _TR, ".", ","),
    "number_en": lambda v: _number(v, _EN, ",", "."),
    "date": _day,
    "date_us": lambda v: _day(v, us=True),
}


def _odd(values: list) -> str | None:
    """Neredeyse tümü sayı veya tarih olan metin kolonunu bozan değerler."""
    for kind, label in (("number", "sayı"), ("number_en", "sayı"), ("date", "tarih")):
        bad = [v for v in values if READ[kind](v) is None]
        if bad and len(bad) <= 0.1 * len(values):
            return f"{len(bad)} değer {label} değil (“{_text(bad[0])[:30]}”), bu yüzden Metin seçildi"
    return None


def _guess(name: str, values: list, comma: bool) -> str:
    """Bütün dolu değerlerin uyduğu ilk tür; hiçbiri uymuyorsa metin."""
    if not values:
        return "text"
    words = fold(name).split()
    if (words and words[-1] in _IDS) or any(
        isinstance(v, str) and _CODE.fullmatch(v) for v in values
    ):
        order = ["date", "date_us"]
    else:
        numbers = ["number", "number_en"]
        order = ["date", "date_us", *(reversed(numbers) if comma else numbers)]
    return next((t for t in order if all(READ[t](v) is not None for v in values)), "text")


def _header(rows: list[tuple[int, list]]) -> int:
    """Başlık satırının listedeki yeri; üstteki rapor adı gibi satırları atlar."""
    def filled(r: list) -> int:
        return sum(v is not None for v in r)

    width = max(filled(r) for _, r in rows[:20])
    for i, (_, r) in enumerate(rows[:20]):
        if filled(r) >= max(1, 0.6 * width) and all(isinstance(v, str) for v in r if v is not None):
            return i
    return 0


def _names(cells: list) -> list[str]:
    out: list[str] = []
    for i, v in enumerate(cells):
        base = re.sub(r'[\[\]"\x00-\x1f\s]+', " ", _text(v) if v is not None else "").strip(" _")[:54]
        base = {"period": "Dönem"}.get(base.lower(), base) or f"Kolon {i + 1}"
        name, n = base, 1
        while name.lower() in {x.lower() for x in out}:
            n += 1
            name = f"{base} ({n})"
        out.append(name)
    return out


def read(raw: bytes, file_name: str, *, sheet: str | None = None, header: int | None = None,
         types: dict[str, str] | None = None, drop_total: bool | None = None) -> dict:
    """Dosyayı kolonlara ayırır. types yalnız kullanıcının değiştirdiği kolonları taşır.

    header 1'den başlayan satır numarasıdır (Excel'de görünen numara).
    """
    comma = False
    try:
        if raw[:4] == b"PK\x03\x04":
            sheets, sheet, rows = _excel(raw, sheet)
        elif raw[:4] == b"\xd0\xcf\x11\xe0":
            raise FileError("Eski .xls veya şifreli dosya okunamaz. Excel’de şifresiz .xlsx olarak kaydedin")
        elif file_name.lower().endswith((".csv", ".txt", ".tsv")):
            rows, mark = _csv(raw)
            sheets, sheet, comma = [], None, mark == ","
        else:
            raise FileError("Yalnız .xlsx ve .csv dosyaları okunur")
    except FileError:
        raise
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, IndexError, ValueError,
            OverflowError, csv.Error, NotImplementedError, RuntimeError, EOFError) as exc:
        raise FileError("Dosya okunamadı; bozuk veya desteklenmeyen biçimde") from exc
    if not rows:
        raise FileError("Dosyada veri yok")
    at = _header(rows) if header is None else next(
        (i for i, (n, _) in enumerate(rows) if n == header), None)
    if at is None:
        raise FileError(f"{header}. satır boş; başlık satırını değiştirin")
    data = [r for _, r in rows[at + 1:]]
    if not data:
        raise FileError("Başlığın altında satır yok")
    first = next(v for v in data[-1] if v is not None)
    total = isinstance(first, str) and fold(first).split()[:1] in (["toplam"], ["total"]) or (
        isinstance(first, str) and fold(first).startswith("genel toplam"))
    total = total and len(data) > 1
    dropped = total if drop_total is None else total and drop_total
    if dropped:
        data.pop()
    if len(data) > MAX_ROWS:
        _limit(len(rows) + MAX_ROWS, 0)
    width = max(len(rows[at][1]), *(len(r) for r in data))
    heads = rows[at][1] + [None] * (width - len(rows[at][1]))
    notes, columns = [], []
    for i, name in enumerate(_names(heads)):
        values = [r[i] if i < len(r) else None for r in data]
        values = [None if isinstance(v, str) and v.lower() in BLANK else v for v in values]
        full = [v for v in values if v is not None]
        if not full and heads[i] is None:
            continue
        kind = (types or {}).get(name) or _guess(name, full, comma)
        if kind not in TYPES:
            raise FileError(f"Geçersiz kolon türü: {kind}")
        made = [] if kind == "skip" else [None if v is None else READ[kind](v) for v in values]
        bad = 0 if kind == "skip" else sum(m is None for m in made) - (len(values) - len(full))
        if kind == "number" and any(isinstance(v, str) for v in full):
            strings = [_plain(v) for v in full if isinstance(v, str)]
            if any(_GROUPED.fullmatch(s) for s in strings) and not any("," in s for s in strings):
                notes.append(f"{name}: 1.234 biçimindeki değerler binlik ayraçlı okundu (1234).")
        if kind == "text" and name not in (types or {}) and (odd := _odd(full)):
            notes.append(f"{name}: {odd}.")
        if kind == "text" and any(isinstance(v, str) and len(v) > MAX_TEXT for v in full):
            notes.append(f"{name}: {MAX_TEXT} karakterden uzun metinler kısaltıldı.")
        columns.append({"name": name, "type": kind, "values": made, "bad": bad,
                        "empty": len(values) - len(full)})
    return {"sheets": sheets, "sheet": sheet, "header": rows[at][0], "rows": len(data),
            "total": total, "dropped": dropped, "columns": columns, "notes": notes}
