"""原子地往会员电脑上写文件：先写临时文件再换名。大脑的页面、交付物都走这里，只用标准库。"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path


def write(path: Path, data: bytes) -> None:
    """把 data 写成 path：先写到旁边的临时文件，写完再换名——写一半断电也不会留下半个文件。

    写不成（没权限、磁盘满了……）就把临时文件收走再抛 OSError：留着一个 .tmp，日后会被当成目录里的一份正经文件。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        handle, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        with os.fdopen(handle, "wb") as writing:
            writing.write(data)
            writing.flush()
            os.fsync(writing.fileno())
        os.replace(temporary, path)
        _sync_directory(path.parent)
    except OSError:
        if temporary is not None:
            _abandon(temporary)
        raise


def copy(source: Path, target: Path) -> None:
    """把 source 这个文件复制成 target，也是先写临时文件、写完再换名；source 读不到、target 写不成都抛 OSError。

    一边读一边写，多大的文件都不必整个读进内存（成片视频走这里）。
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        handle, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
        temporary = Path(name)
        with source.open("rb") as reading, os.fdopen(handle, "wb") as writing:
            shutil.copyfileobj(reading, writing)
            writing.flush()
            os.fsync(writing.fileno())
        os.replace(temporary, target)
        _sync_directory(target.parent)
    except OSError:
        if temporary is not None:
            _abandon(temporary)
        raise


def _sync_directory(folder: Path) -> None:
    """尽量刷新目录项；不支持的平台或文件系统不阻止已经成功的写入。"""
    try:
        descriptor = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _abandon(temporary: Path) -> None:
    """写了一半的临时文件收走；收不走也不挡着真正的报错。"""
    try:
        temporary.unlink(missing_ok=True)
    except OSError:
        pass
