"""Local JPEG OCR and ICAO TD3 passport parsing. Never log image contents."""
import re
from datetime import date, datetime
from functools import lru_cache
from io import BytesIO
from threading import Lock

import numpy as np
import pycountry
from fastapi import HTTPException
from PIL import Image, ImageOps

from .ai_service import Identity

_lock = Lock()


@lru_cache(maxsize=1)
def engine():
    from rapidocr import RapidOCR
    return RapidOCR()


def check_digit(value: str) -> str:
    # ICAO 9303: letters are 10 through 35, filler is zero.
    total = sum((0 if char == "<" else int(char, 36)) * (7, 3, 1)[i % 3]
                for i, char in enumerate(value))
    return str(total % 10)


def checked_line(line):
    if not re.fullmatch(r"[A-Z0-9<]{9}\d[A-Z1]{3}\d{7}[MFX<]\d{7}[A-Z0-9<]{14}[0-9<]\d", line):
        return False
    return all(check_digit(field) == digit for field, digit in (
        (line[:9], line[9]), (line[13:19], line[19]), (line[21:27], line[27]),
        (line[:10] + line[13:20] + line[21:43], line[43])
    )) and (check_digit(line[28:42]) == line[42] or line[28:43] == "<" * 15)


def read_date(raw, printed, birth=False):
    matches = {day for day in printed if day.strftime("%y%m%d") == raw}
    if len(matches) == 1:
        return matches.pop()
    # Do not guess a person's birth century without a four-digit printed year.
    if birth:
        return None
    try:
        value = date(2000 + int(raw[:2]), int(raw[2:4]), int(raw[4:]))
        if date.today().year - 25 <= value.year <= date.today().year + 15:
            return value
    except ValueError:
        pass
    return None


def printed_dates(texts):
    result = []
    for text in texts:
        for raw in re.findall(r"\d{2}[./-]\d{2}[./-]\d{4}", text):
            try:
                result.append(datetime.strptime(re.sub(r"[.-]", "/", raw), "%d/%m/%Y").date())
            except ValueError:
                continue
    return result


def parse(lines, texts):
    candidates = [row for row in lines if checked_line(row)]
    if len(candidates) != 1:
        raise HTTPException(422, "Passport check digits unreadable or inconsistent. Use a straight, clear photo of one full data page.")
    row = candidates[0]
    upper = next((s for s in lines if re.fullmatch(r"P[A-Z<][A-Z]{3}[A-Z<]{39}", s)), "")
    if not upper and not any("PASSPORT" in t.upper() for t in texts):
        raise HTTPException(422, "Cannot identify a passport. Include both machine-readable lines.")
    name = None
    if upper and "<<" in upper[5:]:
        surname, given = upper[5:].split("<<", 1)
        name = " ".join((given + "<" + surname).replace("<", " ").split()) or None
    code = row[10:13].replace("1", "I")
    country = pycountry.countries.get(alpha_3=code)
    nationality = ("Indian" if code == "IND" else country.name) if country else None
    dates = printed_dates(texts)
    birth = read_date(row[13:19], dates, birth=True)
    expiry = read_date(row[21:27], dates)
    # These examples have a printed DD/MM/YYYY issue date, absent from the MRZ.
    other = [d for d in dates if d not in (birth, expiry)]
    issued = None
    if birth and expiry and len(other) == 1 and birth < other[0] < expiry:
        if expiry in dates or any("ISSUE" in t.upper() for t in texts):
            issued = other[0]
    return Identity(document_type="Passport", full_name=name,
                    document_number=row[:9].rstrip("<") or None, nationality=nationality,
                    date_of_birth=birth, issue_date=issued, expiry_date=expiry)


def retry_printed_number(reader, pixels, boxes, lines, row):
    """Only accept a second reading supported by printed text and all TD3 checks."""
    number = row[:9].rstrip("<")
    if not number or number not in lines or check_digit(row[:9]) == row[9]:
        return row
    box = boxes[lines.index(number)]
    x, y = box.min(axis=0).astype(int)
    right, bottom = box.max(axis=0).astype(int)
    readings = []
    for margin in (6, 12):
        crop = pixels[max(0, y-margin):bottom+margin, max(0, x-margin):right+margin]
        # Increase contrast to separate similar letter/digit shapes.
        binary = np.where(crop.mean(axis=2) > 145, 255, 0).astype(np.uint8)
        result = reader(binary, use_det=False, use_cls=False)
        for text, score in zip(result.txts or [], result.scores or []):
            candidate = text.ljust(9, "<") + row[9:]
            if score >= 0.9 and len(text) == len(number) and checked_line(candidate):
                readings.append(candidate)
    return readings[0] if len(readings) == 2 and len(set(readings)) == 1 else row


def extract_passport(content: bytes) -> Identity:
    try:
        with Image.open(BytesIO(content), formats=["JPEG", "WEBP"]) as original:
            if original.width * original.height > 20_000_000 or not 0.55 <= original.width / original.height <= 3:
                raise HTTPException(422, "Use one cropped passport page of up to 20 megapixels.")
            image = ImageOps.exif_transpose(original).convert("RGB")
            image = image.resize((1400, round(image.height * 1400 / image.width)))
            pixels = np.array(image)[:, :, ::-1].copy()
    except (ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, "Could not decode this JPEG or WebP image.") from None
    with _lock:
        try:
            reader = engine()
            # RapidOCR retains call options. Always restore detection after a name crop.
            result = reader(pixels, use_det=True, use_cls=False)
            texts = list(result.txts or [])
            lines = [re.sub(r"\s", "", text.upper()) for text in texts]
            # Long filler runs can confuse OCR. Re-read a short name only if the
            # printed name and two trailing fillers confirm that it is complete.
            for i, line in enumerate(lines):
                if re.fullmatch(r"[A-Z0-9<]{9}\d[A-Z1]{3}\d{7}[MFX<]\d{7}[A-Z0-9<]{14}[0-9<]\d", line):
                    line = lines[i] = retry_printed_number(reader, pixels, result.boxes, lines, line)
                if i == 0 or not checked_line(line) or lines[i - 1].startswith("P<"):
                    continue
                box = result.boxes[i - 1]
                x, y = box.min(axis=0).astype(int)
                right, bottom = box.max(axis=0).astype(int)
                crop = pixels[max(0,y-6):bottom+6, max(0,x-4):x+int((right-x)*0.46)]
                if crop.size:
                    short = reader(crop, use_det=False, use_cls=False)
                    for part in short.txts or []:
                        if (re.fullmatch(r"P<[A-Z]{3}<<[A-Z]+<{2,}", part)
                                and part[7:].strip("<") in lines):
                            lines[i - 1] = part.ljust(44, "<")
        except Exception:
            raise HTTPException(503, "Local OCR unavailable. Check the RapidOCR installation and weights.") from None
    return parse(lines, texts)
