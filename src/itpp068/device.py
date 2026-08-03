"""USB デバイスの探索。

ITPP068 は Epson の VID/PID (`04b8:0e20`) を名乗るクローン実装で、USB の文字列
ディスクリプタ上は ``EPSON TM-m30-ii`` と申告する。一方 IEEE-1284 のデバイス ID は
``MFG:Printer;MDL:POS-80;CMD:ESC/POS;CLS:PRINTER;`` を返す。

そのため VID/PID だけに頼らず、「USB プリンタクラス (0x07) のインタフェースを持つ
デバイス」を広く列挙したうえで、既知の VID/PID を優先する方針をとる。
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

from .errors import DeviceNotFoundError

#: 実機で確認した ITPP068 の USB 識別子 (Epson の ID を名乗るクローン)。
VENDOR_ID = 0x04B8
PRODUCT_ID = 0x0E20

#: USB のプリンタクラス。
USB_CLASS_PRINTER = 0x07

#: 双方向通信に対応するプリンタクラスのプロトコル番号。
USB_PROTOCOL_BIDIRECTIONAL = 0x02


@dataclass(frozen=True)
class DeviceInfo:
    """探索で見つかった USB プリンタ 1 台分の情報。"""

    vendor_id: int
    product_id: int
    bus: int | None
    address: int | None
    interface: int
    endpoint_out: int
    endpoint_in: int | None
    serial: str | None = None
    manufacturer: str | None = None
    product: str | None = None

    @property
    def is_known_itpp068(self) -> bool:
        """既知の ITPP068 の VID/PID と一致するか。"""
        return (self.vendor_id, self.product_id) == (VENDOR_ID, PRODUCT_ID)

    @property
    def bidirectional(self) -> bool:
        """プリンタからの応答を読み取れるか。"""
        return self.endpoint_in is not None

    def describe(self) -> str:
        """人間向けの 1 行表記。"""
        ids = f"{self.vendor_id:04x}:{self.product_id:04x}"
        label = " ".join(filter(None, (self.manufacturer, self.product))) or "(不明)"
        parts = [ids, label]
        if self.serial:
            parts.append(f"serial={self.serial}")
        if self.bus is not None and self.address is not None:
            parts.append(f"bus={self.bus} addr={self.address}")
        parts.append("双方向" if self.bidirectional else "片方向")
        return "  ".join(parts)


def _string_descriptor(dev: Any, index: int) -> str | None:
    """文字列ディスクリプタを読む。読めなければ ``None``。"""
    if not index:
        return None
    try:
        import usb.util

        value = usb.util.get_string(dev, index)
    except Exception:
        return None
    return value.strip() or None if isinstance(value, str) else None


def _printer_interfaces(dev: Any) -> list[Any]:
    """デバイスが持つプリンタクラスのインタフェースを返す。"""
    try:
        config = dev.get_active_configuration()
    except Exception:
        return []
    return [intf for intf in config if intf.bInterfaceClass == USB_CLASS_PRINTER]


def _endpoints(intf: Any) -> tuple[int | None, int | None]:
    """インタフェースの bulk OUT / bulk IN エンドポイントアドレスを返す。"""
    import usb.util

    out_ep = in_ep = None
    for ep in intf:
        if usb.util.endpoint_type(ep.bmAttributes) != usb.util.ENDPOINT_TYPE_BULK:
            continue
        if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_OUT:
            if out_ep is None:
                out_ep = ep.bEndpointAddress
        elif in_ep is None:
            in_ep = ep.bEndpointAddress
    return out_ep, in_ep


def find_devices(*, serial: str | None = None) -> list[DeviceInfo]:
    """接続中の USB プリンタを列挙する。

    既知の ITPP068 (VID/PID 一致) が先頭に来るよう並べ替えて返す。

    Args:
        serial: 指定するとシリアル番号が一致するものだけを返す。

    Returns:
        見つかったデバイスのリスト。1 台も無ければ空リスト。
    """
    try:
        import usb.core
    except ImportError as exc:  # pragma: no cover - pyusb は必須依存
        raise DeviceNotFoundError(
            "pyusb が読み込めません。`pip install pyusb` と libusb の導入を確認してください。"
        ) from exc

    found: list[DeviceInfo] = []
    for dev in usb.core.find(find_all=True) or []:
        for intf in _printer_interfaces(dev):
            out_ep, in_ep = _endpoints(intf)
            if out_ep is None:
                continue  # 送信できないプリンタは扱えない
            info = DeviceInfo(
                vendor_id=dev.idVendor,
                product_id=dev.idProduct,
                bus=getattr(dev, "bus", None),
                address=getattr(dev, "address", None),
                interface=intf.bInterfaceNumber,
                endpoint_out=out_ep,
                endpoint_in=in_ep,
                serial=_string_descriptor(dev, dev.iSerialNumber),
                manufacturer=_string_descriptor(dev, dev.iManufacturer),
                product=_string_descriptor(dev, dev.iProduct),
            )
            if serial is not None and info.serial != serial:
                continue
            found.append(info)
            break  # 1 デバイスにつきプリンタインタフェースは 1 つで足りる

    found.sort(key=lambda d: not d.is_known_itpp068)
    return found


def find_device(*, serial: str | None = None) -> DeviceInfo:
    """プリンタを 1 台だけ選んで返す。

    Raises:
        DeviceNotFoundError: 該当するプリンタが見つからない場合。
    """
    devices = find_devices(serial=serial)
    if not devices:
        hint = f"シリアル {serial} の " if serial else ""
        raise DeviceNotFoundError(
            f"{hint}USB プリンタが見つかりません。"
            "電源とケーブルを確認し、`itpp068 devices` で認識状況を確認してください。"
        )
    return devices[0]


@dataclass(frozen=True)
class CupsDevice:
    """``lpinfo -v`` が報告する CUPS のデバイス URI。"""

    uri: str
    device_id: str | None = None
    make_and_model: str | None = None


#: ``lpinfo -l -v`` はネットワーク上のプリンタも探索するため 15 秒以上かかる。
#: 短いタイムアウトだと「デバイスなし」と誤って報告してしまう。
_LPINFO_TIMEOUT_SEC = 45


def cups_devices() -> list[CupsDevice]:
    """``lpinfo -l -v`` を解析し、USB 接続のプリンタデバイスを返す。

    CUPS が入っていない、または実行できない場合は空リストを返す (例外にしない)。
    ネットワーク探索を伴うため、実行に十数秒かかることがある。
    """
    lpinfo = shutil.which("lpinfo") or "/usr/sbin/lpinfo"
    try:
        result = subprocess.run(
            [lpinfo, "-l", "-v"],
            capture_output=True,
            text=True,
            timeout=_LPINFO_TIMEOUT_SEC,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []

    devices: list[CupsDevice] = []
    uri: str | None = None
    device_id: str | None = None
    model: str | None = None

    def commit() -> None:
        nonlocal uri, device_id, model
        if uri and uri.startswith("usb://"):
            devices.append(CupsDevice(uri=uri, device_id=device_id, make_and_model=model))
        uri = device_id = model = None

    for line in result.stdout.splitlines():
        stripped = line.strip()
        if "uri = " in stripped:
            commit()
            uri = stripped.split("uri = ", 1)[1].strip()
        elif stripped.startswith("device-id = "):
            device_id = stripped.split("= ", 1)[1].strip()
        elif stripped.startswith("make-and-model = "):
            model = stripped.split("= ", 1)[1].strip()
    commit()
    return devices


@dataclass(frozen=True)
class CupsQueue:
    """登録済みの CUPS プリントキュー。"""

    name: str
    uri: str

    @property
    def looks_like_receipt_printer(self) -> bool:
        """このキューが本ライブラリの対象となるレシートプリンタを指しているか。

        ESC/POS のバイト列を無関係なプリンタ (レーザー等) へ流し込むと大量の
        紙を無駄にするため、自動選択の対象はここで厳しく絞る。
        """
        if not self.uri.startswith("usb://"):
            return False
        lowered = self.uri.lower()
        return any(marker in lowered for marker in ("pos-80", "pos-58", "printer/pos"))


def _run_lpstat(*args: str) -> str | None:
    """``lpstat`` を実行して標準出力を返す。使えなければ ``None``。"""
    lpstat = shutil.which("lpstat") or "/usr/bin/lpstat"
    try:
        result = subprocess.run(
            [lpstat, *args], capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def cups_queues() -> list[CupsQueue]:
    """登録済みの CUPS プリントキューを、その接続先 URI とともに返す。

    ``lpstat -v`` の出力はロケールによって ``device for NAME: uri`` にも
    ``NAMEのデバイス: uri`` にもなり、``LC_ALL`` を設定しても macOS では英語に
    戻らない。そこでキュー名はロケール非依存の ``lpstat -e`` から取り、
    ``lpstat -v`` の各行からは行末の URI だけを読む。

    CUPS が使えない場合は空リストを返す (例外にしない)。
    """
    names_output = _run_lpstat("-e")
    if names_output is None:
        return []
    names = [line.strip() for line in names_output.splitlines() if line.strip()]

    uri_output = _run_lpstat("-v")
    if uri_output is None:
        return []

    queues: list[CupsQueue] = []
    for line in uri_output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        uri = stripped.rsplit(None, 1)[-1]
        # 同じ行に複数のキュー名が部分一致しうるため、最も長い一致を採る。
        matched = [name for name in names if name in stripped[: len(stripped) - len(uri)]]
        if not matched:
            continue
        queues.append(CupsQueue(name=max(matched, key=len), uri=uri))
    return queues


def receipt_printer_queues() -> list[CupsQueue]:
    """レシートプリンタを指していると判断できる CUPS キューだけを返す。"""
    return [q for q in cups_queues() if q.looks_like_receipt_printer]
