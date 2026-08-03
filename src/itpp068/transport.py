"""プリンタへバイト列を届けるトランスポート層。

3 種類を提供する。

``UsbTransport``
    libusb 経由で USB のバルクエンドポイントへ直接書き込む。macOS では
    ``sudo`` 不要で動作し、双方向のためステータス問い合わせにも対応する。**既定**。
``CupsRawTransport``
    CUPS の raw キューへ ``lp -o raw`` で流し込む。libusb が使えない環境向けの
    フォールバック。プリンタからの応答は読めない (片方向)。
``FakeTransport``
    書き込まれたバイト列を記録するだけ。テストと、印字せずに出力を確認したい場合に使う。
"""

from __future__ import annotations

import contextlib
import shutil
import subprocess
from abc import ABC, abstractmethod
from types import TracebackType
from typing import Any

from .device import DeviceInfo, find_device, receipt_printer_queues
from .errors import DeviceNotFoundError, NotBidirectionalError, TransportError

#: 1 回の USB バルク転送で送るバイト数の上限。
#: プリンタの入力バッファは 2048 バイトだが、バルク転送はフロー制御されるため
#: これより大きくても取りこぼさない。転送 1 回あたりの待ち時間を抑える目的で分割する。
DEFAULT_CHUNK_SIZE = 4096

#: USB 転送のタイムアウト (ミリ秒)。
DEFAULT_TIMEOUT_MS = 10_000


class Transport(ABC):
    """プリンタとの通信路。"""

    #: プリンタからの応答を読み取れるか。
    bidirectional: bool = False

    @abstractmethod
    def write(self, data: bytes) -> None:
        """バイト列をプリンタへ送る (実際の送出は ``flush`` まで遅延しうる)。"""

    def read(self, size: int = 64, timeout_ms: int = 2000) -> bytes:
        """プリンタからの応答を読む。

        Raises:
            NotBidirectionalError: 片方向のトランスポートの場合。
        """
        raise NotBidirectionalError(
            f"{type(self).__name__} は片方向のため、プリンタからの応答を読み取れません。"
            "ステータス取得には USB 接続 (UsbTransport) を使ってください。"
        )

    # flush と close は「必要な実装だけが上書きすればよい」任意フックであり、
    # 抽象メソッドにはしない (B027 は意図どおりなので抑止する)。
    def flush(self) -> None:  # noqa: B027
        """バッファしているデータを送出する。

        即時送信するトランスポートでは何もしなくてよいため、既定は空実装。
        """

    def close(self) -> None:  # noqa: B027
        """通信路を閉じる。

        後始末の要らないトランスポートのために、既定は空実装。
        """

    def __enter__(self) -> Transport:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if exc is None:
                self.flush()
        finally:
            self.close()


class UsbTransport(Transport):
    """libusb 経由で USB バルクエンドポイントへ直接書き込むトランスポート。"""

    bidirectional = True

    def __init__(
        self,
        info: DeviceInfo | None = None,
        *,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> None:
        """
        Args:
            info: 使用するデバイス。``None`` なら自動で 1 台選ぶ。
            timeout_ms: 1 回の転送のタイムアウト (ミリ秒)。
            chunk_size: 1 回の転送で送る最大バイト数。
        """
        import usb.core
        import usb.util

        self.info = info or find_device()
        self.timeout_ms = timeout_ms
        self.chunk_size = chunk_size
        self.bidirectional = self.info.endpoint_in is not None

        device = usb.core.find(
            idVendor=self.info.vendor_id,
            idProduct=self.info.product_id,
            **({"serial_number": self.info.serial} if self.info.serial else {}),
        )
        if device is None:
            raise DeviceNotFoundError(f"USB デバイスを開けません: {self.info.describe()}")

        # macOS にはプリンタクラス用のカーネルドライバが無いため通常は不要だが、
        # Linux 等で usblp が掴んでいる場合に備えて外す。
        try:
            if device.is_kernel_driver_active(self.info.interface):
                device.detach_kernel_driver(self.info.interface)
        except Exception:  # pyusb はプラットフォームにより多様な例外を投げる
            pass

        try:
            usb.util.claim_interface(device, self.info.interface)
        except Exception as exc:
            raise TransportError(
                f"USB インタフェースを確保できません: {exc}\n"
                "CUPS のプリントキューなど、"
                "他のプロセスがプリンタを使用していないか確認してください。"
            ) from exc

        self._usb = usb.util
        self._device: Any = device
        self._closed = False

    def write(self, data: bytes) -> None:
        if self._closed:
            raise TransportError("閉じた UsbTransport には書き込めません。")
        view = memoryview(data)
        for start in range(0, len(view), self.chunk_size):
            chunk = view[start : start + self.chunk_size]
            try:
                written = self._device.write(
                    self.info.endpoint_out, chunk, timeout=self.timeout_ms
                )
            except Exception as exc:
                raise TransportError(f"USB への書き込みに失敗しました: {exc}") from exc
            if written != len(chunk):
                raise TransportError(
                    f"USB への書き込みが不完全です ({written}/{len(chunk)} バイト)。"
                )

    def read(self, size: int = 64, timeout_ms: int = 2000) -> bytes:
        if self.info.endpoint_in is None:
            raise NotBidirectionalError(
                "このデバイスは bulk IN エンドポイントを持たないため応答を読めません。"
            )
        if self._closed:
            raise TransportError("閉じた UsbTransport からは読み取れません。")
        try:
            return bytes(self._device.read(self.info.endpoint_in, size, timeout=timeout_ms))
        except Exception as exc:
            raise TransportError(f"USB からの読み取りに失敗しました: {exc}") from exc

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        # 解放に失敗しても、呼び出し側にできることは無いので握りつぶす。
        with contextlib.suppress(Exception):
            self._usb.release_interface(self._device, self.info.interface)
        with contextlib.suppress(Exception):
            self._usb.dispose_resources(self._device)


class CupsRawTransport(Transport):
    """CUPS の raw キューへ ``lp -o raw`` で送るトランスポート (片方向)。

    CUPS はジョブ単位で処理するため、``write`` はバッファに溜めるだけで、
    ``flush``/``close`` のタイミングで 1 ジョブとして送出する。
    """

    bidirectional = False

    def __init__(self, queue: str, *, title: str = "itpp068") -> None:
        """
        Args:
            queue: CUPS のプリントキュー名。
            title: ジョブ名 (``lp -t``)。
        """
        self.queue = queue
        self.title = title
        self._buffer = bytearray()
        self._closed = False

    def write(self, data: bytes) -> None:
        if self._closed:
            raise TransportError("閉じた CupsRawTransport には書き込めません。")
        self._buffer.extend(data)

    def flush(self) -> None:
        if not self._buffer:
            return
        payload = bytes(self._buffer)
        self._buffer.clear()
        lp = shutil.which("lp") or "/usr/bin/lp"
        try:
            result = subprocess.run(
                [lp, "-d", self.queue, "-o", "raw", "-t", self.title, "-"],
                input=payload,
                capture_output=True,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise TransportError(f"lp コマンドの実行に失敗しました: {exc}") from exc
        if result.returncode != 0:
            message = result.stderr.decode(errors="replace").strip() or "(詳細不明)"
            raise TransportError(f"lp コマンドが失敗しました (queue={self.queue}): {message}")

    def close(self) -> None:
        if self._closed:
            return
        self.flush()
        self._closed = True


class FakeTransport(Transport):
    """書き込まれたバイト列を記録するだけのトランスポート。

    テストのほか、感熱紙を消費せずに送信内容を確認したい場合にも使える。
    ``responses`` にバイト列を積んでおくと ``read`` がそれを順に返す。
    """

    bidirectional = True

    def __init__(self, responses: list[bytes] | None = None) -> None:
        self.buffer = bytearray()
        self.responses = list(responses or [])
        self.flush_count = 0
        self.closed = False

    @property
    def data(self) -> bytes:
        """これまでに書き込まれた全バイト列。"""
        return bytes(self.buffer)

    def write(self, data: bytes) -> None:
        if self.closed:
            raise TransportError("閉じた FakeTransport には書き込めません。")
        self.buffer.extend(data)

    def read(self, size: int = 64, timeout_ms: int = 2000) -> bytes:
        if not self.responses:
            raise TransportError("FakeTransport に読み取り用の応答が積まれていません。")
        return self.responses.pop(0)[:size]

    def flush(self) -> None:
        self.flush_count += 1

    def close(self) -> None:
        self.closed = True

    def clear(self) -> None:
        """記録済みのバイト列を捨てる。"""
        self.buffer.clear()


def open_transport(
    *,
    serial: str | None = None,
    cups_queue: str | None = None,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> Transport:
    """利用可能なトランスポートを自動選択して開く。

    USB (libusb) を優先し、開けなければ CUPS の raw キューへフォールバックする。
    自動フォールバックの対象は、接続先 URI からレシートプリンタと判断できるキューに
    限る。ESC/POS のバイト列を無関係なプリンタへ流し込むと大量の紙を無駄にするため、
    判断がつかないキューは ``cups_queue`` で明示された場合にのみ使う。

    Args:
        serial: USB デバイスのシリアル番号を指定して 1 台に絞る。
        cups_queue: 明示すると USB を試さずこのキューを使う。
        timeout_ms: USB 転送のタイムアウト (ミリ秒)。

    Raises:
        DeviceNotFoundError: USB でも CUPS でもプリンタに到達できない場合。
    """
    if cups_queue is not None:
        return CupsRawTransport(cups_queue)

    usb_error: Exception | None = None
    try:
        return UsbTransport(find_device(serial=serial), timeout_ms=timeout_ms)
    except (DeviceNotFoundError, TransportError) as exc:
        usb_error = exc

    queues = receipt_printer_queues()
    if queues:
        return CupsRawTransport(queues[0].name)

    raise DeviceNotFoundError(
        f"プリンタに接続できません。\n"
        f"  USB: {usb_error}\n"
        "  CUPS: レシートプリンタを指すプリントキューが見つかりませんでした。\n"
        "キュー名が分かっている場合は cups_queue= / --cups-queue で明示してください。"
    )
