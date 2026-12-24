"""Read a bounded sample of text from a scanned PDF in an isolated process."""

import io
import os
import sys

from pypdf import PdfReader

MAX_PAGES = 5
MAX_CHARS = 24_000


def main() -> None:
    if os.name == "posix":
        import resource

        memory_limit = 384 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))

    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
    if reader.is_encrypted:
        sys.exit(2)
    text = "\n".join((page.extract_text() or "")[:MAX_CHARS] for page in reader.pages[:MAX_PAGES])
    sys.stdout.buffer.write(text[:MAX_CHARS].encode("utf-8"))


if __name__ == "__main__":
    main()
