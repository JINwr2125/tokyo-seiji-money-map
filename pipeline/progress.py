"""tqdm プログレスバー（未インストール時は何もしない）。"""

from __future__ import annotations

from typing import Iterable, Iterator, TypeVar

T = TypeVar("T")


def tqdm_available() -> bool:
    try:
        import tqdm  # noqa: F401
    except ImportError:
        return False
    return True


def write_log(message: str, *, quiet: bool = False) -> None:
    if quiet:
        return
    try:
        from tqdm import tqdm

        tqdm.write(message)
    except ImportError:
        print(message)


def track(
    iterable: Iterable[T],
    *,
    desc: str,
    total: int | None = None,
    unit: str = "件",
    disable: bool = False,
) -> Iterable[T]:
    if disable:
        return iterable
    try:
        from tqdm import tqdm

        return tqdm(iterable, desc=desc, total=total, unit=unit, dynamic_ncols=True)
    except ImportError:
        return iterable


class ProgressBar:
    def __init__(
        self,
        total: int | None = None,
        *,
        desc: str,
        unit: str = "件",
        disable: bool = False,
    ) -> None:
        self._bar = None
        if not disable:
            try:
                from tqdm import tqdm

                self._bar = tqdm(total=total, desc=desc, unit=unit, dynamic_ncols=True)
            except ImportError:
                self._bar = None

    def update(self, n: int = 1) -> None:
        if self._bar is not None:
            self._bar.update(n)

    def set_postfix(self, **kwargs) -> None:
        if self._bar is not None:
            self._bar.set_postfix(kwargs, refresh=False)

    def close(self) -> None:
        if self._bar is not None:
            self._bar.close()
            self._bar = None

    def __enter__(self) -> ProgressBar:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
