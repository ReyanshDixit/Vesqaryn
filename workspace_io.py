"""Operator-defined, single-file text capabilities on POSIX."""
import hashlib
import os
from pathlib import Path
import re
import stat

from planner import require


def identity(path):
    require(os.name == "posix", "workspace requires POSIX directory descriptors")
    root = Path(path)
    require(root.is_absolute() and str(root.resolve(strict=True)) == str(root), "canonical workspace required")
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and
            info.st_mode & 0o077 == 0, "private workspace required")
    return dict(root=str(root), device=info.st_dev, inode=info.st_ino)


def perform(grant, cancel):
    from live import clean
    op = grant["op"]
    require(op in ("read","create"), "unsupported workspace operation")
    require(set(grant) == {"root","device","inode","file","op", "text" if op=="create" else "sha256"},
            "unexpected workspace grant")
    name = grant["file"]
    require(re.fullmatch(r"[a-zA-Z0-9_-]{1,80}\.(?:txt|md)", name), "invalid workspace filename")
    root = identity(grant["root"])
    require(root.items() <= grant.items(), "workspace changed")
    directory = os.open(root["root"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        status = os.fstat(directory)
        require((status.st_dev,status.st_ino) == (root["device"],root["inode"])
                and status.st_uid == os.getuid() and not status.st_mode & 0o077, "stale workspace")
        flags = os.O_NOFOLLOW | os.O_NONBLOCK
        if op=="create":
            require(clean(grant["text"])==grant["text"],"sensitive workspace content")
            raw = grant["text"].encode("utf-8")
            require(0 < len(raw) <= 16384, "invalid workspace payload")
            flags |= os.O_RDWR | os.O_CREAT | os.O_EXCL
        else:
            flags |= os.O_RDONLY
        if cancel.is_set():
            raise InterruptedError
        fd = os.open(name,flags,0o600,dir_fd=directory)
        try:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and info.st_nlink==1
                    and info.st_size <= 16384, "unsafe workspace entry")
            if op=="create":
                if cancel.is_set():
                    raise InterruptedError
                require(os.write(fd,raw)==len(raw),"incomplete workspace write")
                os.fsync(fd)
                os.lseek(fd,0,os.SEEK_SET)
            content = os.read(fd,16385)
            digest = hashlib.sha256(content).hexdigest()
            after = os.stat(name,dir_fd=directory,follow_symlinks=False)
            require(not cancel.is_set() and after.st_nlink==1 and os.path.samestat(info,after)
                    and len(content)==after.st_size<=16384 and identity(root["root"])==root,
                    "workspace result changed")
            require(content==raw if op=="create" else digest==grant["sha256"], "workspace digest changed")
            body = content.decode("utf-8")
            require(clean(body)==body,"sensitive workspace content")
            return dict(ok=True,sha256=digest,bytes=len(content),**({"body":body} if op=="read" else {}))
        finally:
            os.close(fd)
    finally:
        os.close(directory)
