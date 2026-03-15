"""Health and capacity checks for RecallLocal runtime readiness."""

from __future__ import annotations

import shutil
import socket
import sys
import tempfile
from pathlib import Path


def check_dependencies() -> tuple[dict[str, bool], bool]:
    """Run dependency checks, print a report, and return results with startup readiness."""
    results: dict[str, bool] = {}
    critical_failures = 0
    warnings = 0
    optional_missing = 0

    critical_checks = {
        "Python 3.11+",
        "ChromaDB accessible",
        "PyMuPDF (fitz) available",
        "Pillow available",
        "Watchdog available",
        "DB directory writable",
    }

    warning_checks = {
        "Byaldi (ColQwen2) available",
        "LibreOffice available (DOCX support)",
    }

    optional_checks = {
        "Ollama running (optional VLM)",
    }

    def add_result(name: str, passed: bool) -> None:
        """Store a check result in insertion order."""
        results[name] = passed

    # 1. Python 3.11+
    add_result("Python 3.11+", sys.version_info >= (3, 11))

    # 2. ChromaDB accessible
    chroma_tmp = Path(tempfile.mkdtemp())
    chroma_ok = False
    try:
        import chromadb  # type: ignore

        _ = chromadb.PersistentClient(path=str(chroma_tmp))
        chroma_ok = True
    except Exception:
        chroma_ok = False
    finally:
        shutil.rmtree(chroma_tmp, ignore_errors=True)
    add_result("ChromaDB accessible", chroma_ok)

    # 3. PyMuPDF (fitz) available
    try:
        import fitz  # type: ignore

        _ = fitz
        add_result("PyMuPDF (fitz) available", True)
    except ImportError:
        add_result("PyMuPDF (fitz) available", False)

    # 4. Pillow available
    try:
        from PIL import Image  # type: ignore

        _ = Image
        add_result("Pillow available", True)
    except ImportError:
        add_result("Pillow available", False)

    # 5. Watchdog available
    try:
        import watchdog  # type: ignore

        _ = watchdog
        add_result("Watchdog available", True)
    except ImportError:
        add_result("Watchdog available", False)

    # 6. pynput available
    try:
        import pynput  # type: ignore

        _ = pynput
        add_result("pynput available", True)
    except ImportError:
        add_result("pynput available", False)

    # 7. pystray available
    try:
        import pystray  # type: ignore

        _ = pystray
        add_result("pystray available", True)
    except ImportError:
        add_result("pystray available", False)

    # 8. sentence-transformers available
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore

        _ = SentenceTransformer
        add_result("sentence-transformers available", True)
    except ImportError:
        add_result("sentence-transformers available", False)

    # 9. Byaldi (ColQwen2) available (warning)
    try:
        from byaldi import RAGMultiModalModel  # type: ignore

        _ = RAGMultiModalModel
        add_result("Byaldi (ColQwen2) available", True)
    except ImportError:
        add_result("Byaldi (ColQwen2) available", False)

    # 10. open-clip available (fallback)
    try:
        import open_clip  # type: ignore

        _ = open_clip
        add_result("open-clip available (fallback)", True)
    except ImportError:
        add_result("open-clip available (fallback)", False)

    # 11. DB directory writable
    db_dir = Path.home() / ".recalllocal" / "db"
    db_ok = False
    try:
        db_dir.mkdir(parents=True, exist_ok=True)
        probe = db_dir / ".write_test.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        db_ok = True
    except Exception:
        db_ok = False
    add_result("DB directory writable", db_ok)

    # 12. Thumbnail cache dir writable
    thumb_dir = Path.home() / ".recalllocal" / "thumbnails"
    thumb_ok = False
    try:
        thumb_dir.mkdir(parents=True, exist_ok=True)
        probe = thumb_dir / ".write_test.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        thumb_ok = True
    except Exception:
        thumb_ok = False
    add_result("Thumbnail cache dir writable", thumb_ok)

    # 13. LibreOffice available (warning)
    libreoffice_ok = False
    win_path = Path("C:/Program Files/LibreOffice/program/soffice.exe")
    mac_path = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    linux_bin = shutil.which("soffice")
    if win_path.exists() or mac_path.exists() or linux_bin is not None:
        libreoffice_ok = True
    add_result("LibreOffice available (DOCX support)", libreoffice_ok)

    # 14. Ollama running (optional)
    ollama_ok = False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    try:
        sock.connect(("127.0.0.1", 11434))
        ollama_ok = True
    except Exception:
        ollama_ok = False
    finally:
        sock.close()
    add_result("Ollama running (optional VLM)", ollama_ok)

    print("╔══════════════════════════════════════╗")
    print("║     RecallLocal — Health Check       ║")
    print("╚══════════════════════════════════════╝")
    print()

    for name, passed in results.items():
        if name in warning_checks:
            if passed:
                print(f"✅  {name}")
            elif name == "Byaldi (ColQwen2) available":
                warnings += 1
                print("⚠️  Byaldi (ColQwen2) - not found (CLIP fallback will be used)")
            else:
                warnings += 1
                print("⚠️  LibreOffice - not found (DOCX indexing unavailable)")
            continue

        if name in optional_checks:
            if passed:
                print("✅  Ollama running (optional VLM)")
            else:
                optional_missing += 1
                print("ℹ️  Ollama - not running (optional, VLM re-ranking disabled)")
            continue

        if passed:
            print(f"✅  {name}")
        else:
            print(f"❌  {name}")
            if name in critical_checks:
                critical_failures += 1

    can_start = critical_failures == 0

    print()
    print("──────────────────────────────────────")
    print(f"Critical failures : {critical_failures}")
    print(f"Warnings          : {warnings}")
    print(f"Optional missing  : {optional_missing}")
    print("──────────────────────────────────────")
    if can_start:
        print("✅ RecallLocal can start.")
    else:
        print("❌ Fix critical failures before starting.")

    return results, can_start


def estimate_index_size(folder_paths: list[str | Path]) -> dict[str, int | str]:
    """Estimate index size and processing time from supported files in folders."""
    zeros: dict[str, int | str] = {
        "total_files": 0,
        "pdf_count": 0,
        "docx_count": 0,
        "image_count": 0,
        "estimated_pages": 0,
        "estimated_time_minutes": "~0 min",
    }
    try:
        pdf_count = 0
        docx_count = 0
        image_count = 0

        for raw_path in folder_paths:
            folder = Path(raw_path).expanduser()
            if not folder.exists():
                continue
            try:
                for entry in folder.rglob("*"):
                    if not entry.is_file():
                        continue
                    suffix = entry.suffix.lower()
                    if suffix == ".pdf":
                        pdf_count += 1
                    elif suffix == ".docx":
                        docx_count += 1
                    elif suffix in {".jpg", ".jpeg", ".png"}:
                        image_count += 1
            except PermissionError:
                continue

        total_files = pdf_count + docx_count + image_count
        estimated_pages = (pdf_count * 10) + (docx_count * 5) + image_count
        estimated_minutes = max(1, int(round((estimated_pages * 2) / 60.0))) if estimated_pages > 0 else 0

        return {
            "total_files": total_files,
            "pdf_count": pdf_count,
            "docx_count": docx_count,
            "image_count": image_count,
            "estimated_pages": estimated_pages,
            "estimated_time_minutes": f"~{estimated_minutes} min",
        }
    except Exception:
        return zeros
