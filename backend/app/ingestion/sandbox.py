"""Parses one untrusted file in a separate process with hard limits and without the service's secrets.

A file that exhausts memory, loops or crashes a C library takes down this process only.
"""

import asyncio
import contextlib
import json
import os
import resource
import sys
import tempfile
from pathlib import Path
from typing import Any

from .parse import Unreadable, parse

MEMORY, CPU_SECONDS, WALL_SECONDS, OUTPUT = 1536 * 1024 * 1024, 120, 180, 100 * 1024 * 1024


async def parse_safely(kind: str, source: Path, *, memory: int = MEMORY, wall: float = WALL_SECONDS) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="parse-") as work:
        result = Path(work) / "result.json"
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-c",
            _START.format(root=str(Path(__file__).parents[2])),
            kind,
            str(source),
            str(result),
            str(memory),
            cwd=work,
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": work},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            await asyncio.wait_for(process.wait(), wall)
        except TimeoutError:
            raise Unreadable("too_complex") from None
        finally:
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, 9)
                await process.wait()
        if not result.exists():
            raise Unreadable("too_complex" if process.returncode in (-9, -24, 3) else "damaged")
        answer: dict[str, Any] = json.loads(await asyncio.to_thread(result.read_text, encoding="utf-8"))
    if "error" in answer:
        raise Unreadable(answer["error"])
    return answer


_START = "import sys; sys.path.insert(0, {root!r}); from app.ingestion.sandbox import child; child()"


def child() -> None:
    kind, source, target, memory = sys.argv[1:5]
    for limit, value in (
        (resource.RLIMIT_AS, int(memory)),
        (resource.RLIMIT_CPU, CPU_SECONDS),
        (resource.RLIMIT_FSIZE, OUTPUT),
        (resource.RLIMIT_NOFILE, 64),
        (resource.RLIMIT_CORE, 0),
    ):
        resource.setrlimit(limit, (value, value))
    try:
        answer = parse(kind, Path(source))
    except Unreadable as exc:
        answer = {"error": exc.code}
    except MemoryError:
        os._exit(3)
    except Exception:
        answer = {"error": "damaged"}  # libraries report broken files with many kinds of errors
    partial = Path(target + ".part")
    partial.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
    partial.rename(target)
