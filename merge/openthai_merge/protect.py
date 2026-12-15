"""ปกป้องข้อมูลส่วนบุคคลในไฟล์ผลลัพธ์: เข้ารหัส (ถอดกลับได้) / รหัสแทน (ถอดกลับไม่ได้) / ปิดบังบางส่วน

- "encrypt": AES-256-GCM, กุญแจจากรหัสผ่านด้วย scrypt (salt สุ่มต่อไฟล์) ค่าในเซลล์รูปแบบ ENC1:<salt>:<nonce+ciphertext>
  ค่าเดียวกันได้รหัสต่างกันทุกครั้ง (nonce สุ่ม) ถอดกลับได้ด้วยรหัสผ่านเดิมเท่านั้น
- "pseudonym": HMAC-SHA256 ด้วยรหัสลับ → ID-XXXXXXXXXXXXXXXX ค่าเดียวกันได้รหัสเดียวกันทุกไฟล์ (ใช้จับคู่ต่อได้)
  ปรับค่าก่อน (ตัดขีด/ช่องว่าง เลขไทย ตัวพิมพ์) เพื่อให้ 1-2345 กับ 12345 ได้รหัสเดียวกัน ถอดกลับไม่ได้
- "mask": ปิดบังบางส่วน เช่น 1-1001-xxxxx-xx-1, สมxxx ใจxx ถอดกลับไม่ได้
ไม่มีการเก็บรหัสผ่านไว้ที่ใดเลย
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
from dataclasses import dataclass, field

import polars as pl

METHODS = {
    "encrypt": "เข้ารหัส ถอดกลับได้ด้วยรหัสผ่าน (AES-256-GCM)",
    "pseudonym": "แปลงเป็นรหัสแทน ถอดกลับไม่ได้ (HMAC-SHA256)",
    "mask": "ปิดบังบางส่วน ถอดกลับไม่ได้",
}
PREFIX = "ENC1:"
_PSEUDO_SALT = b"OpenThaiMerge-pseudonym-v1"


class ProtectError(Exception):
    pass


@dataclass
class ProtectSpec:
    columns: dict[str, str] = field(default_factory=dict)   # ชื่อคอลัมน์ -> วิธี
    password: str = ""     # สำหรับ encrypt
    secret: str = ""       # สำหรับ pseudonym

    def active(self) -> bool:
        return any(m in METHODS for m in self.columns.values())

    def validate(self) -> None:
        ms = set(self.columns.values())
        if "encrypt" in ms and len(self.password) < 8:
            raise ProtectError("รหัสผ่านสำหรับเข้ารหัสต้องยาวอย่างน้อย 8 ตัวอักษร")
        if "pseudonym" in ms and len(self.secret) < 8:
            raise ProtectError("รหัสลับสำหรับรหัสแทนต้องยาวอย่างน้อย 8 ตัวอักษร")


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


class Encryptor:
    def __init__(self, password: str):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        self.salt = os.urandom(16)
        self.aes = AESGCM(_derive(password, self.salt))
        self.tag = _b64(self.salt)

    def __call__(self, v: str) -> str:
        nonce = os.urandom(12)
        return f"{PREFIX}{self.tag}:{_b64(nonce + self.aes.encrypt(nonce, v.encode('utf-8'), None))}"


class Decryptor:
    def __init__(self, password: str):
        self.password = password
        self.cache: dict[str, object] = {}

    def __call__(self, v: str) -> str:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            _, tag, body = v.split(":", 2)
            aes = self.cache.get(tag)
            if aes is None:
                aes = self.cache[tag] = AESGCM(_derive(self.password, _unb64(tag)))
            raw = _unb64(body)
            return aes.decrypt(raw[:12], raw[12:], None).decode("utf-8")
        except InvalidTag:
            raise ProtectError("รหัสผ่านไม่ถูกต้อง หรือข้อมูลถูกแก้ไข")
        except (ValueError, IndexError):
            raise ProtectError("รูปแบบข้อมูลที่เข้ารหัสไม่ถูกต้อง")


def _pseudo_norm(v: str) -> str:
    v = v.translate(str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789"))
    return re.sub(r"[\s\-_.,/]+", "", v).upper()


class Pseudonymizer:
    def __init__(self, secret: str):
        self.key = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), _PSEUDO_SALT, 200_000)

    def __call__(self, v: str) -> str:
        d = hmac.new(self.key, _pseudo_norm(v).encode("utf-8"), hashlib.sha256).digest()
        return "ID-" + base64.b32encode(d).decode()[:16]


def mask_value(v: str) -> str:
    s = v.strip()
    digits = re.sub(r"\D", "", s.translate(str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")))
    if len(digits) == 13 and len(digits) >= len(re.sub(r"[\s\-]", "", s)):
        return f"{digits[0]}-{digits[1:5]}-xxxxx-xx-{digits[12]}"
    if digits and len(digits) >= len(re.sub(r"[\s\-+()]", "", s)):   # เบอร์โทร/รหัสตัวเลข
        keep = max(1, len(digits) // 4)
        return digits[:keep] + "x" * (len(digits) - 2 * keep) + digits[-keep:] if len(digits) > 2 else "x" * len(digits)
    words = s.split()
    return " ".join(w[:2] + "x" * max(1, len(w) - 2) if len(w) > 2 else w[:1] + "x" for w in words)


def protect_frame(df: pl.DataFrame, spec: ProtectSpec, tools: dict) -> pl.DataFrame:
    """ใช้ spec กับคอลัมน์ที่มีใน df (คอลัมน์ที่ไม่มีข้ามไป) — tools เก็บตัวเข้ารหัสไว้ใช้ทั้งไฟล์"""
    out = []
    for col, method in spec.columns.items():
        if col not in df.columns or method not in METHODS:
            continue
        if method not in tools:
            tools[method] = {"encrypt": lambda: Encryptor(spec.password),
                             "pseudonym": lambda: Pseudonymizer(spec.secret),
                             "mask": lambda: mask_value}[method]()
        fn = tools[method]
        ser = df.get_column(col).cast(pl.String)
        vals = [None if v is None or v.strip() == "" else fn(v) for v in ser.to_list()]
        out.append(pl.Series(col, vals, dtype=pl.String))
    return df.with_columns(out) if out else df


def decrypt_frame(df: pl.DataFrame, dec: Decryptor) -> tuple[pl.DataFrame, int]:
    n = 0
    out = []
    for c in df.columns:
        ser = df.get_column(c)
        if ser.dtype != pl.String:
            continue
        has = ser.str.starts_with(PREFIX).fill_null(False)
        k = int(has.sum())
        if not k:
            continue
        n += k
        vals = [dec(v) if (v is not None and v.startswith(PREFIX)) else v for v in ser.to_list()]
        out.append(pl.Series(c, vals, dtype=pl.String))
    return (df.with_columns(out) if out else df), n
