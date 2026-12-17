# Gemini Image Skill / Script

Automatiza **Google Gemini** (web) para generar una imagen y descargarla localmente.

Flujo:
1. Conecta a un Chrome/Brave ya abierto con **CDP** (`--remote-debugging-port=9222`).
2. Abre Gemini (modo Imágenes), cierra popups si aparecen.
3. Envía el prompt.
4. Espera la imagen generada.
5. Descarga la imagen y devuelve la ruta (stdout).
6. Cierra la pestaña.

> Requiere estar logueado en Gemini en ese navegador.

## Requisitos
- **uv** (recomendado) o Python 3.10+.
- Brave/Chrome/Chromium con remote debugging:
  - Linux: `brave-browser --remote-debugging-port=9222` (o `google-chrome --remote-debugging-port=9222`)
  - macOS: abrir Chrome/Brave con `--remote-debugging-port=9222`
  - Windows: `"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" --remote-debugging-port=9222`

## Uso

```bash
# con uv (instala dependencias automáticamente)
uv run gemini_image.py "Una planta monstera en maceta blanca, foto de producto minimalista"

# guardar con nombre específico
uv run gemini_image.py "prompt" --out ./mi-imagen.jpg

# opciones
uv run gemini_image.py "prompt" --cdp http://127.0.0.1:9222 --download-dir ~/Downloads --timeout 150
```

Salida: imprime la ruta final de la imagen por `stdout` (logs por `stderr`).

## Uso como skill (OpenCode / agentes)

Copiá `SKILL.md` a tu carpeta de skills (ej. `~/.config/opencode/skills/gemini-image-generate/SKILL.md`) o usá este repo como skill. El agente puede ejecutar:

```bash
uv run /ruta/gemini_image.py "PROMPT" --out /tmp/opencode/gemini.jpg
```

y luego devolver/adjuntar la ruta generada.

## Notas
- Los selectores están pensados para la UI de Gemini en español/inglés (pueden cambiar si Google actualiza la UI).
- La descarga se toma de la carpeta de descargas del navegador.
- No expone credenciales: reutiliza la sesión ya logueada del navegador.
