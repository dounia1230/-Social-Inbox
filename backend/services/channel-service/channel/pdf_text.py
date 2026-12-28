"""Read a bounded sample of text from a scanned PDF in an isolated process."""

import io
import json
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
    pages = []
    remaining = MAX_CHARS
    for number, page in enumerate(reader.pages[:MAX_PAGES], start=1):
        text = (page.extract_text() or "")[:remaining].strip()
        if text:
            pages.append({"number": number, "text": text})
            remaining -= len(text)
        if not remaining:
            break
    sys.stdout.buffer.write(json.dumps(pages, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
