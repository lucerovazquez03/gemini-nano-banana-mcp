#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright>=1.40"]
# ///
"""
Generate an image with Google Gemini (web UI) and download it locally.

Requirements:
- Google Chrome/Brave running with remote debugging enabled (CDP), e.g.:
    brave --remote-debugging-port=9222
  (or Chrome with the same flag). You must already be logged into Gemini in that browser.
- uv (https://docs.astral.sh/uv/) OR Python + `pip install playwright`.

Usage:
  uv run gemini_image.py "a white monstera in a pot, product photo" 
  python gemini_image.py "prompt" --out ./out.jpg
  python gemini_image.py "prompt" --cdp http://127.0.0.1:9222 --download-dir ~/Downloads

The script prints the downloaded image path to stdout (last line).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

DEFAULT_CDP = os.environ.get("GEMINI_CDP_URL", "http://127.0.0.1:9222")
DEFAULT_DOWNLOAD_DIR = Path(os.environ.get("GEMINI_DOWNLOAD_DIR", str(Path.home() / "Downloads")))
GEMINI_URL = "https://gemini.google.com/app?hl=es"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def wait_for_new_file(directory: Path, before: set[Path], timeout_s: int) -> Path:
    deadline = time.time() + timeout_s
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    while time.time() < deadline:
        candidates = []
        for p in directory.iterdir():
            if p in before or not p.is_file():
                continue
            if p.suffix.lower() not in exts:
                continue
            # skip partial downloads
            if p.name.endswith(".crdownload") or p.name.endswith(".tmp"):
                continue
            candidates.append(p)
        if candidates:
            # pick newest
            newest = max(candidates, key=lambda p: p.stat().st_mtime)
            # ensure size is stable
            size1 = newest.stat().st_size
            time.sleep(1)
            if newest.exists() and newest.stat().st_size == size1 and size1 > 0:
                return newest
        time.sleep(1)
    raise TimeoutError(f"No new image downloaded in {directory} within {timeout_s}s")


def dismiss_popup(page) -> None:
    # Gemini sometimes shows a promo dialog; "Ahora no" / "No thanks"
    for label in ["Ahora no", "No thanks", "Not now", "No, gracias"]:
        try:
            btn = page.get_by_role("button", name=label, exact=False)
            if btn.count() > 0 and btn.first.is_visible():
                btn.first.click(timeout=2000)
                log(f"dismissed popup: {label}")
                time.sleep(1)
                return
        except Exception:
            pass


def generate_image(prompt: str, cdp_url: str, download_dir: Path, timeout_s: int, out: Path | None, keep_tab: bool) -> Path:
    download_dir.mkdir(parents=True, exist_ok=True)
    before = set(download_dir.iterdir()) if download_dir.exists() else set()

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        try:
            log(f"opening Gemini: {GEMINI_URL}")
            page.goto(GEMINI_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2500)
            dismiss_popup(page)

            # Go to Images mode
            try:
                img_link = page.get_by_role("link", name="Imágenes")
                if img_link.count() > 0:
                    img_link.first.click(timeout=5000)
                    page.wait_for_timeout(2000)
                    dismiss_popup(page)
            except Exception:
                # fallback: direct URL
                page.goto("https://gemini.google.com/image?hl=es", wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2500)
                dismiss_popup(page)

            # Find prompt textbox
            textbox = page.get_by_role("textbox", name="Introduce una petición para Gemini")
            if textbox.count() == 0:
                textbox = page.locator('div[role="textbox"], textarea, [contenteditable="true"]').first
            textbox.first.click(timeout=10000)
            textbox.first.fill(prompt)
            log("prompt filled")

            # Send
            sent = False
            for name in ["Enviar mensaje", "Send message", "Enviar"]:
                try:
                    btn = page.get_by_role("button", name=name, exact=False)
                    if btn.count() > 0 and btn.first.is_visible():
                        btn.first.click(timeout=5000)
                        sent = True
                        break
                except Exception:
                    pass
            if not sent:
                # fallback: press Enter
                page.keyboard.press("Enter")
            log("prompt sent; waiting for image generation...")

            # Wait for a generated image to appear. Gemini shows generated image cards/buttons.
            deadline = time.time() + timeout_s
            found_image = False
            while time.time() < deadline:
                # Common signals: "Descargar imagen" button, "Compartir imagen" button, or an img with generated content
                for name in ["Descargar imagen", "Download image", "Más opciones", "More options", "Compartir imagen", "Share image"]:
                    try:
                        b = page.get_by_role("button", name=name, exact=False)
                        if b.count() > 0 and b.first.is_visible():
                            found_image = True
                            break
                    except Exception:
                        pass
                if found_image:
                    break
                # also detect menuitem Download if menu already open
                try:
                    mi = page.get_by_role("menuitem", name="Descargar")
                    if mi.count() > 0 and mi.first.is_visible():
                        found_image = True
                        break
                except Exception:
                    pass
                page.wait_for_timeout(2000)

            if not found_image:
                raise TimeoutError(f"Image not generated within {timeout_s}s")

            log("image generated; downloading...")
            # Open more-options menu then click Download
            downloaded = False
            # Try direct download button first
            for name in ["Descargar imagen", "Download image", "Descargar foto", "Download photo"]:
                try:
                    b = page.get_by_role("button", name=name, exact=False)
                    if b.count() > 0 and b.first.is_visible():
                        b.first.click(timeout=3000)
                        downloaded = True
                        break
                except Exception:
                    pass

            if not downloaded:
                # Open "Más opciones" menu on the generated image
                for name in ["Más opciones", "More options"]:
                    try:
                        b = page.get_by_role("button", name=name, exact=False)
                        if b.count() > 0 and b.first.is_visible():
                            b.first.click(timeout=3000)
                            page.wait_for_timeout(1000)
                            break
                    except Exception:
                        pass
                # Click Download menuitem
                for name in ["Descargar", "Download", "Descargar imagen", "Download image"]:
                    try:
                        mi = page.get_by_role("menuitem", name=name, exact=False)
                        if mi.count() > 0 and mi.first.is_visible():
                            mi.first.click(timeout=3000)
                            downloaded = True
                            break
                    except Exception:
                        pass
                if not downloaded:
                    # fallback: button named Descargar
                    for name in ["Descargar", "Download"]:
                        try:
                            b = page.get_by_role("button", name=name, exact=False)
                            if b.count() > 0 and b.first.is_visible():
                                b.first.click(timeout=3000)
                                downloaded = True
                                break
                        except Exception:
                            pass

            if not downloaded:
                raise RuntimeError("Could not find download control")

            image_path = wait_for_new_file(download_dir, before, timeout_s=60)
            log(f"downloaded: {image_path}")

            if out:
                out.parent.mkdir(parents=True, exist_ok=True)
                data = image_path.read_bytes()
                out.write_bytes(data)
                image_path = out
                log(f"copied to: {out}")

            return image_path
        finally:
            if not keep_tab:
                try:
                    page.close()
                except Exception:
                    pass


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate/download an image via Gemini web UI (CDP).")
    ap.add_argument("prompt", help="Image prompt to send to Gemini")
    ap.add_argument("--cdp", default=DEFAULT_CDP, help=f"CDP URL (default: {DEFAULT_CDP})")
    ap.add_argument("--download-dir", default=str(DEFAULT_DOWNLOAD_DIR), help="Directory where browser downloads go")
    ap.add_argument("--out", default="", help="Optional output path to copy the image to")
    ap.add_argument("--timeout", type=int, default=120, help="Seconds to wait for generation")
    ap.add_argument("--keep-tab", action="store_true", help="Do not close the Gemini tab after download")
    args = ap.parse_args()

    try:
        path = generate_image(
            prompt=args.prompt,
            cdp_url=args.cdp,
            download_dir=Path(args.download_dir).expanduser(),
            timeout_s=args.timeout,
            out=Path(args.out).expanduser() if args.out else None,
            keep_tab=args.keep_tab,
        )
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    # stdout = path for easy scripting/MCP capture
    print(str(path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
