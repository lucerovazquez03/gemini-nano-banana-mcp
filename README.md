# Gemini Image Skill / Script (Nano Banana)

Automatiza **Google Gemini** (web) para generar una imagen y descargarla localmente. Funciona con la UI de Gemini (modelo de imágenes / Nano Banana).

Flujo:
1. Conecta a un Chrome/Brave ya abierto con **CDP** (`--remote-debugging-port=9222`).
2. Abre Gemini (modo Imágenes), cierra popups si aparecen.
3. Envía el prompt.
4. Espera la imagen generada.
5. Descarga la imagen y devuelve la ruta (stdout).
6. Cierra la pestaña (background tab, no roba foco).

> Requiere estar logueado en Gemini en ese navegador.

## Requisitos (mínimos)
- **Node.js 18+** (recomendado, **cero dependencias**) — usa `fetch`/`WebSocket` nativos.
- Alternativa: Python 3.10+ con `uv` (script `gemini_image.py`, usa Playwright).
- Brave/Chrome/Chromium con remote debugging:
  - Linux: `brave-browser --remote-debugging-port=9222` (o `google-chrome ...`)
  - macOS: `open -a "Brave Browser" --args --remote-debugging-port=9222`
  - Windows: `"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" --remote-debugging-port=9222`

## Uso (Node, recomendado / sin dependencias)

```bash
node gemini-image.mjs "Una planta monstera en maceta blanca, foto de producto minimalista"
node gemini-image.mjs "prompt" --out ./mi-imagen.jpg
node gemini-image.mjs "prompt" --cdp http://127.0.0.1:9222 --download-dir ~/Downloads --timeout 150
```

## Uso (Python/uv, alternativo)

```bash
uv run gemini_image.py "prompt" --out ./mi-imagen.jpg
```

Salida: imprime la ruta final de la imagen por `stdout` (logs por `stderr`).

## Uso como skill (OpenCode / agentes)

Copiá `SKILL.md` en `~/.config/opencode/skills/gemini-image-generate/SKILL.md` o instalá este repo.

El agente ejecuta:
```bash
node /ruta/gemini-image.mjs "PROMPT" --out /tmp/opencode/gemini-image.jpg
```
y devuelve la ruta generada.

## Notas
- Selectores pensados para Gemini ES/EN; pueden cambiar si Google actualiza la UI.
- Sin credenciales: reutiliza la sesión ya logueada del navegador.
- La pestaña se crea en background (`background:true`) y las interacciones se hacen por JS/DOM para minimizar foco.
