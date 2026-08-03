"""MUNBYN ITPP068 (80mm ESC/POS サーマルレシートプリンタ) を macOS から使うライブラリ。

    from itpp068 import Printer

    with Printer.open() as p:
        p.text("こんにちは、世界", scale=2, align="center")
        p.qr("https://example.com")
        p.feed(2)
        p.cut()

日本語は Pillow で組版してラスタ画像として送るため、プリンタ側の文字コード
(GB18030 系) に依存せず確実に印字できる。
"""

from __future__ import annotations

from .code import BarcodeKind, HriPosition, QRErrorCorrection, QRModel
from .device import (
    PRODUCT_ID,
    VENDOR_ID,
    CupsQueue,
    DeviceInfo,
    cups_devices,
    cups_queues,
    find_device,
    find_devices,
    receipt_printer_queues,
)
from .documents import UnsupportedDocumentError, detect_kind
from .errors import (
    BarcodeDataError,
    DeviceNotFoundError,
    FontNotFoundError,
    ImageError,
    ITPP068Error,
    NotBidirectionalError,
    TransportError,
)
from .fonts import FontSpec, available_fonts, font_spec, load_font, resolve_font
from .pdf import PdfError
from .printer import Printer, print_file, print_text
from .raster import PRINT_WIDTH_DOTS, PRINT_WIDTH_DOTS_58MM
from .status import PrinterStatus
from .text import Align, TextStyle, render_text, wrap_text
from .transport import (
    CupsRawTransport,
    FakeTransport,
    Transport,
    UsbTransport,
    open_transport,
)

__version__ = "0.1.0"

__all__ = [
    "PRINT_WIDTH_DOTS",
    "PRINT_WIDTH_DOTS_58MM",
    "PRODUCT_ID",
    "VENDOR_ID",
    "Align",
    "BarcodeDataError",
    "BarcodeKind",
    "CupsQueue",
    "CupsRawTransport",
    "DeviceInfo",
    "DeviceNotFoundError",
    "FakeTransport",
    "FontNotFoundError",
    "FontSpec",
    "HriPosition",
    "ITPP068Error",
    "ImageError",
    "NotBidirectionalError",
    "PdfError",
    "Printer",
    "PrinterStatus",
    "QRErrorCorrection",
    "QRModel",
    "TextStyle",
    "Transport",
    "TransportError",
    "UnsupportedDocumentError",
    "UsbTransport",
    "__version__",
    "available_fonts",
    "cups_devices",
    "cups_queues",
    "detect_kind",
    "find_device",
    "find_devices",
    "font_spec",
    "load_font",
    "open_transport",
    "print_file",
    "print_text",
    "receipt_printer_queues",
    "render_text",
    "resolve_font",
    "wrap_text",
]
