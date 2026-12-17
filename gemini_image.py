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


def js_click_by_text(page, texts, role=None):
    # Click via JS to avoid stealing OS window focus.
    return page.evaluate(
        """({texts, role}) => {
          const needle = texts.map(t => t.toLowerCase());
          const els = Array.from(document.querySelectorAll(role ? `[role="${role}"]` : 'button,[role="button"],[role="menuitem"]'));
          for (const el of els) {
            const label = (el.innerText || el.getAttribute('aria-label') || '').trim().toLowerCase();
            if (!label) continue;
            if (needle.some(t => label === t || label.includes(t))) {
              const r = el.getBoundingClientRect();
              const style = window.getComputedStyle(el);
              if (r.width > 0 && r.height > 0 && style.visibility !== 'hidden') { el.click(); return label; }
            }
          }
          return null;
        }""",
        {"texts": texts, "role": role},
    )


def dismiss_popup(page) -> None:
    # Gemini sometimes shows a promo dialog; "Ahora no" / "No thanks"
    for label in ["Ahora no", "No thanks", "Not now", "No, gracias"]:
        try:
            clicked = js_click_by_text(page, [label], role="button")
            if clicked:
                log(f"dismissed popup: {clicked}")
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
        # create tab in background (avoid stealing focus)
        page = None
        try:
            anchor = context.pages[0] if context.pages else context.new_page()
            cdp = context.new_cdp_session(anchor)
            target = cdp.send("Target.createTarget", {"url": "about:blank", "background": True})
            target_id = target["targetId"]
            for cand in context.pages:
                try:
                    s = context.new_cdp_session(cand)
                    info = s.send("Target.getTargetInfo")
                    if info["targetInfo"]["targetId"] == target_id:
                        page = cand
                        break
                except Exception:
                    pass
        except Exception:
            page = None
        if page is None:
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

            # Find prompt textbox and fill via JS (avoid OS focus steal)
            filled = page.evaluate(
                """(prompt) => {
                  const selectors = [
                    'div[role="textbox"][aria-label*="Gemini"]',
                    'div[role="textbox"][aria-label*="petición"]',
                    'rich-textarea div[role="textbox"]',
                    'div[role="textbox"]',
                    'textarea',
                    '[contenteditable="true"]'
                  ];
                  let el = null;
                  for (const sel of selectors) { el = document.querySelector(sel); if (el) break; }
                  if (!el) return false;
                  el.focus();
                  if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
                    el.value = prompt;
                    el.dispatchEvent(new Event('input', {bubbles:true}));
                    el.dispatchEvent(new Event('change', {bubbles:true}));
                  } else {
                    document.execCommand('selectAll', false, null);
                    document.execCommand('insertText', false, prompt);
                    if ((el.innerText || '').trim() !== prompt.trim()) {
                      el.textContent = prompt;
                      el.dispatchEvent(new InputEvent('input', {inputType:'insertText', data: prompt, bubbles:true}));
                    }
                  }
                  return true;
                }""",
                prompt,
            )
            if not filled:
                raise RuntimeError("Could not find Gemini prompt textbox")
            log("prompt filled")
            page.wait_for_timeout(500)

            # Send via JS click (avoid focus)
            sent = js_click_by_text(page, ["Enviar mensaje", "Send message", "Enviar"], role="button")
            if not sent:
                try:
                    page.keyboard.press("Enter")
                    sent = "enter"
                except Exception:
                    pass
            if not sent:
                raise RuntimeError("Could not find Send button")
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

            def _click_download():
                # Try direct download button first
                for name in ["Descargar imagen", "Download image", "Descargar foto", "Download photo", "Download full size"]:
                    try:
                        b = page.get_by_role("button", name=name, exact=False)
                        if b.count() > 0 and b.first.is_visible():
                            b.first.click(timeout=3000)
                            return True
                    except Exception:
                        pass
                # Open "Más opciones" menu on the generated image (prefer image-card menu)
                for name in ["Más opciones", "More options"]:
                    try:
                        btns = page.get_by_role("button", name=name, exact=False)
                        for i in range(btns.count()):
                            b = btns.nth(i)
                            if b.is_visible():
                                b.click(timeout=3000)
                                page.wait_for_timeout(800)
                                # Click Download menuitem
                                for mname in ["Descargar", "Download", "Descargar imagen", "Download image"]:
                                    try:
                                        mi = page.get_by_role("menuitem", name=mname, exact=False)
                                        if mi.count() > 0 and mi.first.is_visible():
                                            mi.first.click(timeout=3000)
                                            return True
                                    except Exception:
                                        pass
                                # close menu if not found, try next
                                page.keyboard.press("Escape")
                                page.wait_for_timeout(300)
                    except Exception:
                        pass
                # fallback: any visible Descargar button
                for name in ["Descargar", "Download"]:
                    try:
                        b = page.get_by_role("button", name=name, exact=False)
                        if b.count() > 0 and b.first.is_visible():
                            b.first.click(timeout=3000)
                            return True
                    except Exception:
                        pass
                return False

            image_path = None
            # Prefer Playwright download capture (works over CDP)
            try:
                with page.expect_download(timeout=30000) as dl_info:
                    if not _click_download():
                        raise RuntimeError("Could not find download control")
                dl = dl_info.value
                suggested = dl.suggested_filename or "gemini-image.png"
                # save to download_dir
                target = download_dir / suggested
                # avoid overwrite
                if target.exists():
                    stem, suf = target.stem, target.suffix
                    target = download_dir / f"{stem}-{int(time.time())}{suf}"
                dl.save_as(str(target))
                image_path = target
                log(f"downloaded: {image_path}")
            except PWTimeout:
                # Fallback: watch filesystem (click may have happened but download event not captured)
                log("playwright download event timeout; falling back to filesystem watch")
                image_path = wait_for_new_file(download_dir, before, timeout_s=60)
                log(f"downloaded (fs): {image_path}")
            except RuntimeError:
                raise
            except Exception as e:
                # last fallback: filesystem
                log(f"download capture failed ({e}); falling back to filesystem watch")
                image_path = wait_for_new_file(download_dir, before, timeout_s=60)
                log(f"downloaded (fs): {image_path}")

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
