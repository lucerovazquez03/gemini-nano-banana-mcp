---
name: gemini-image-generate
description: Generate and download images via Google Gemini web (browser automation/CDP). Use when asked to create an image with Gemini, generate an image from a prompt automatically, or download a Gemini-generated image. Requires a logged-in Chrome/Brave session with remote debugging.
---

# Gemini Image Generate

Automates Gemini web UI to generate and download an image.

## Preconditions
- Chrome/Brave running with CDP: `--remote-debugging-port=9222` (default `http://127.0.0.1:9222`).
- User already logged into `https://gemini.google.com/` in that browser.
- `uv` installed (recommended) or Python 3.10+ with `playwright` package.

## Run

```bash
uv run {baseDir}/gemini_image.py "PROMPT" --out /tmp/opencode/gemini-image.jpg --timeout 150
```

- stdout = final image path.
- stderr = progress/errors.
- Add `--keep-tab` to debug; default closes the tab after download.

## Agent workflow
1. Run the script with the user's prompt.
2. Confirm the output path exists.
3. Return the path to the user (and attach/read if needed).

## Manual fallback (Brave MCP)
If script unavailable, use browser MCP:
1. Open `https://gemini.google.com/app?hl=es` (image mode: `/image`).
2. Dismiss popup ("Ahora no") if shown.
3. Fill textbox "Introduce una petición para Gemini" with prompt.
4. Click "Enviar mensaje".
5. Wait for generated image (look for "Más opciones"/"Compartir imagen").
6. Click "Más opciones" -> menuitem "Descargar".
7. Close tab; return downloaded file from `~/Downloads`.

## Safety
- Never ask for or store passwords. Uses existing browser session.
- Do not claim success unless the image file exists.