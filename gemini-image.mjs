#!/usr/bin/env node
/**
 * gemini-image.mjs — Generate & download an image via Gemini web (zero deps).
 *
 * Requirements: Node 18+ (uses built-in fetch/WebSocket). A Chrome/Brave/Chromium
 * already running with --remote-debugging-port=9222 and logged into gemini.google.com.
 *
 * Usage:
 *   node gemini-image.mjs "a white monstera in a pot, minimalist product photo"
 *   node gemini-image.mjs "prompt" --out ./image.jpg --cdp http://127.0.0.1:9222
 *
 * Prints the downloaded image path to stdout.
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';

const args = process.argv.slice(2);
const getArg = (name, def) => { const i = args.indexOf(name); return i >= 0 && args[i+1] ? args[i+1] : def; };
const has = (name) => args.includes(name);
const prompt = args.find(a => !a.startsWith('--') && args[args.indexOf(a)-1]?.startsWith('--') !== true) || args.find(a => !a.startsWith('-'));
const PROMPT = (() => { // first positional
  for (let i=0;i<args.length;i++){ if(!args[i].startsWith('--')) { if(i>0 && ['--out','--cdp','--download-dir','--timeout'].includes(args[i-1])) continue; return args[i]; } }
  return null;
})();

const CDP = getArg('--cdp', process.env.GEMINI_CDP_URL || 'http://127.0.0.1:9222');
const OUT = getArg('--out', '');
const DOWNLOAD_DIR = path.resolve(getArg('--download-dir', process.env.GEMINI_DOWNLOAD_DIR || path.join(os.homedir(), 'Downloads')));
const TIMEOUT = parseInt(getArg('--timeout', '150'), 10) * 1000;
const KEEP_TAB = has('--keep-tab');

if (!PROMPT) {
  console.error('Usage: node gemini-image.mjs "prompt" [--out file.jpg] [--cdp http://127.0.0.1:9222] [--timeout 150]');
  process.exit(2);
}

const log = (...m) => console.error(...m);
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

async function cdpVersion() {
  const url = CDP.replace(/\/$/, '') + '/json/version';
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Cannot reach CDP at ${url} (${res.status}). Start Brave/Chrome with --remote-debugging-port=9222`);
  return res.json();
}

function connectWs(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  const listeners = new Set();
  const open = new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve);
    ws.addEventListener('error', (e) => reject(new Error('WebSocket error: ' + (e.message || 'connect failed'))));
  });
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(typeof ev.data === 'string' ? ev.data : String(ev.data));
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
    for (const fn of listeners) fn(msg);
  });
  const send = (method, params={}, sessionId) => new Promise((resolve, reject) => {
    const msg = { id: ++id, method, params };
    if (sessionId) msg.sessionId = sessionId;
    pending.set(msg.id, (m) => m.error ? reject(new Error(m.error.message || JSON.stringify(m.error))) : resolve(m.result));
    ws.send(JSON.stringify(msg));
  });
  const on = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };
  const close = () => { try { ws.close(); } catch {} };
  return { open, send, on, close, ws };
}

async function main() {
  const version = await cdpVersion();
  const wsUrl = version.webSocketDebuggerUrl;
  if (!wsUrl) throw new Error('No webSocketDebuggerUrl from CDP. Is the browser running with --remote-debugging-port?');
  const cdp = connectWs(wsUrl);
  await cdp.open;
  log('connected to CDP');

  // Create a separate window so Gemini renders reliably.
  const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank', newWindow: true, width: 1100, height: 800 });
  const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
  log('window created');

  let downloadedPath = null;
  const downloadDone = new Promise((resolve) => {
    cdp.on((msg) => {
      if (msg.method === 'Browser.downloadWillBegin' && (msg.sessionId === sessionId || !msg.sessionId)) {
        msg.params._sessionId = msg.sessionId;
        // store suggested filename
        cdp._suggested = msg.params.suggestedFilename;
        cdp._downloadGuid = msg.params.guid;
        log('download started:', cdp._suggested);
      }
      if (msg.method === 'Browser.downloadProgress') {
        if (msg.params.state === 'completed') {
          // Browser.setDownloadBehavior allowAndName saves as GUID; prefer actual guid file
          const guidName = msg.params.guid;
          const suggested = cdp._suggested;
          const guidPath = guidName ? path.join(DOWNLOAD_DIR, guidName) : null;
          const suggestedPath = suggested ? path.join(DOWNLOAD_DIR, suggested) : null;
          if (guidPath && fs.existsSync(guidPath)) resolve(guidPath);
          else if (suggestedPath && fs.existsSync(suggestedPath)) resolve(suggestedPath);
          else resolve(guidPath || suggestedPath || null);
        } else if (msg.params.state === 'canceled') {
          resolve(null);
        }
      }
    });
  });

  try {
    await cdp.send('Page.enable', {}, sessionId);
    await cdp.send('Runtime.enable', {}, sessionId);
    await cdp.send('Browser.setDownloadBehavior', { behavior: 'allowAndName', downloadPath: DOWNLOAD_DIR, eventsEnabled: true });

    log('opening Gemini...');
    await cdp.send('Page.navigate', { url: 'https://gemini.google.com/app?hl=es' }, sessionId);
    await sleep(3000);

    // dismiss popup
    await cdp.send('Runtime.evaluate', { expression: `(() => { const btn=[...document.querySelectorAll('button')].find(b=>/ahora no|no thanks|not now/i.test(b.innerText||'')); if(btn){btn.click(); return true;} return false; })()` , awaitPromise: false }, sessionId);
    await sleep(800);

    // switch to image mode
    await cdp.send('Runtime.evaluate', { expression: `(() => { const a=[...document.querySelectorAll('a')].find(x=>/imágenes|images/i.test((x.innerText||'').trim())); if(a){a.click(); return true;} location.href='https://gemini.google.com/image?hl=es'; return false; })()` }, sessionId);
    await sleep(2500);
    await cdp.send('Runtime.evaluate', { expression: `(() => { const btn=[...document.querySelectorAll('button')].find(b=>/ahora no|no thanks|not now/i.test(b.innerText||'')); if(btn){btn.click(); return true;} return false; })()` }, sessionId);
    await sleep(800);

    // fill prompt
    const fill = await cdp.send('Runtime.evaluate', {
      expression: `(function(prompt){
        const selectors=['div[role="textbox"][aria-label*="Gemini"]','div[role="textbox"][aria-label*="petición"]','rich-textarea div[role="textbox"]','div[role="textbox"]','textarea','[contenteditable="true"]'];
        let el=null; for(const s of selectors){ el=document.querySelector(s); if(el) break; }
        if(!el) return {ok:false};
        el.focus();
        document.execCommand('selectAll', false, null);
        document.execCommand('insertText', false, prompt);
        if((el.innerText||el.value||'').trim() !== prompt.trim()){
          if(el.tagName==='TEXTAREA'||el.tagName==='INPUT'){ el.value=prompt; el.dispatchEvent(new Event('input',{bubbles:true})); }
          else { el.textContent=prompt; el.dispatchEvent(new InputEvent('input',{inputType:'insertText',data:prompt,bubbles:true})); }
        }
        return {ok:true};
      })(${JSON.stringify(PROMPT)})`,
      returnByValue: true,
    }, sessionId);
    if (!fill.result?.value?.ok) throw new Error('Could not find Gemini prompt textbox');
    log('prompt filled');
    await sleep(600);

    // send
    const sent = await cdp.send('Runtime.evaluate', {
      expression: `(() => { const labels=['enviar mensaje','send message','enviar']; const btns=[...document.querySelectorAll('button')]; for(const b of btns){ const l=(b.getAttribute('aria-label')||b.innerText||'').trim().toLowerCase(); if(labels.some(x=>l.includes(x))){ const r=b.getBoundingClientRect(); if(r.width>0&&r.height>0){ b.click(); return true; } } } return false; })()`,
      returnByValue: true,
    }, sessionId);
    if (!sent.result?.value) {
      // fallback enter
      await cdp.send('Input.dispatchKeyEvent', { type:'keyDown', key:'Enter', code:'Enter', windowsVirtualKeyCode:13, nativeVirtualKeyCode:13 }, sessionId);
      await cdp.send('Input.dispatchKeyEvent', { type:'keyUp', key:'Enter', code:'Enter', windowsVirtualKeyCode:13, nativeVirtualKeyCode:13 }, sessionId);
    }
    log('prompt sent; waiting for image generation...');
    // Give Gemini time to load, then focus the tab so it renders (user asked for this)
    await sleep(10000);
    try { await cdp.send('Target.activateTarget', { targetId }); log('focused tab'); } catch {}

    // wait for generated image (look for download/share/more options)
    const deadline = Date.now() + TIMEOUT;
    let ready = false;
    while (Date.now() < deadline) {
      const check = await cdp.send('Runtime.evaluate', {
        expression: `(() => {
          const labels=['más opciones','more options','descargar imagen','download image','compartir imagen','share image'];
          for(const b of [...document.querySelectorAll('button')]){ const l=(b.getAttribute('aria-label')||b.innerText||'').trim().toLowerCase(); if(labels.some(x=>l.includes(x))){ const r=b.getBoundingClientRect(); if(r.width>0&&r.height>0) return true; } }
          return false;
        })()`,
        returnByValue: true,
      }, sessionId);
      if (check.result?.value) { ready = true; break; }
      await sleep(2000);
    }
    if (!ready) throw new Error(`Image not generated within ${TIMEOUT/1000}s`);
    log('image generated; downloading...');

    // helper: get center coords for an element matching predicate (JS selector logic)
    const getCenter = async (jsExpr) => {
      const r = await cdp.send('Runtime.evaluate', { expression: jsExpr, returnByValue: true }, sessionId);
      return r.result?.value || null;
    };
    const cdpClickAt = async (x, y) => {
      await cdp.send('Input.dispatchMouseEvent', { type:'mouseMoved', x, y, button:'none', buttons:0 }, sessionId);
      await sleep(50);
      await cdp.send('Input.dispatchMouseEvent', { type:'mousePressed', x, y, button:'left', buttons:1, clickCount:1 }, sessionId);
      await sleep(50);
      await cdp.send('Input.dispatchMouseEvent', { type:'mouseReleased', x, y, button:'left', buttons:1, clickCount:1 }, sessionId);
    };
    const clickByText = async (texts, roleSelector) => {
      const expr = `(function(){
        const texts = ${JSON.stringify(null)};
      })()`;
      // use a simpler approach: find in JS then click via CDP coords
      const pos = await cdp.send('Runtime.evaluate', {
        expression: `(() => {
          const needle = ${JSON.stringify([])};
        })()`,
        returnByValue:true
      }, sessionId);
      return null;
    };

    // click download: open more options then Descargar
    const findAndClick = async (labels, roles='button,[role="button"],[role="menuitem"]') => {
      const pos = await cdp.send('Runtime.evaluate', {
        expression: `(() => {
          const needle = ${JSON.stringify(labels)}.map(t=>t.toLowerCase());
          const els = [...document.querySelectorAll('${roles}')];
          for (const el of els) {
            const l=(el.getAttribute('aria-label')||el.innerText||'').trim().toLowerCase();
            if (!l) continue;
            if (needle.some(t => l===t || l.includes(t))) {
              const r=el.getBoundingClientRect(); const s=getComputedStyle(el);
              if (r.width>0 && r.height>0 && s.visibility!=='hidden') return {x:r.x+r.width/2, y:r.y+r.height/2, label:l};
            }
          }
          return null;
        })()`,
        returnByValue: true,
      }, sessionId);
      const v = pos.result?.value;
      if (!v) return null;
      await cdpClickAt(v.x, v.y);
      return v.label;
    };

    let downloadClicked = false;
    try { await cdp.send('Target.activateTarget', { targetId }); } catch {}
    await sleep(500);

    const tryDownload = async () => {
      // find "Más opciones" (image menu) - prefer exact match, avoid "Mostrar más opciones"
      const pos = await cdp.send('Runtime.evaluate', {
        expression: `(() => {
          const btns = [...document.querySelectorAll('button,[role="button"]')];
          // prefer exact "Más opciones" / "More options"
          const scored = btns.map(el => {
            const l=(el.getAttribute('aria-label')||el.innerText||'').trim().toLowerCase();
            const r=el.getBoundingClientRect(); const s=getComputedStyle(el);
            const visible = r.width>0&&r.height>0&&s.visibility!=='hidden';
            let score = -1;
            if (l==='más opciones' || l==='more options') score = 10;
            else if (l.includes('más opciones') || l.includes('more options')) score = 5;
            return {el,l,r,visible,score};
          }).filter(x=>x.visible && x.score>0).sort((a,b)=>b.score-a.score);
          const pick = scored[0];
          if (!pick) return null;
          return {x:pick.r.x+pick.r.width/2, y:pick.r.y+pick.r.height/2, label:pick.l, count:scored.length};
        })()`,
        returnByValue: true,
      }, sessionId);
      const btn = pos.result?.value;
      if (!btn) { log('no more-options button found'); return false; }
      log('clicking more-options:', btn.label, `(${btn.count} candidates)`);
      await cdpClickAt(btn.x, btn.y);
      await sleep(1200);

      // click Descargar menuitem
      const dl = await cdp.send('Runtime.evaluate', {
        expression: `(() => {
          const items=[...document.querySelectorAll('[role="menuitem"], [role="menu"] button, button, li')];
          for(const el of items){
            const l=(el.getAttribute('aria-label')||el.innerText||'').trim().toLowerCase();
            const r=el.getBoundingClientRect(); const s=getComputedStyle(el);
            if(r.width>0&&r.height>0&&s.visibility!=='hidden' && (l==='descargar' || l==='download' || l==='descargar imagen' || l==='download image')){
              return {x:r.x+r.width/2, y:r.y+r.height/2, label:l};
            }
          }
          return null;
        })()`,
        returnByValue: true,
      }, sessionId);
      const item = dl.result?.value;
      if (!item) {
        log('download menuitem not found after opening menu');
        // close menu
        await cdp.send('Input.dispatchKeyEvent', { type:'keyDown', key:'Escape', code:'Escape', windowsVirtualKeyCode:27, nativeVirtualKeyCode:27 }, sessionId);
        await cdp.send('Input.dispatchKeyEvent', { type:'keyUp', key:'Escape', code:'Escape', windowsVirtualKeyCode:27, nativeVirtualKeyCode:27 }, sessionId);
        return false;
      }
      log('clicking download:', item.label);
      await cdpClickAt(item.x, item.y);
      return true;
    };

    downloadClicked = await tryDownload();
    if (!downloadClicked) {
      log('retrying download in 10s...');
      await sleep(10000);
      try { await cdp.send('Target.activateTarget', { targetId }); } catch {}
      await sleep(500);
      downloadClicked = await tryDownload();
    }
    if (!downloadClicked) throw new Error('Could not find download control');

    // wait for download
    const result = await Promise.race([
      downloadDone,
      sleep(60000).then(() => null),
    ]);

    let finalPath = result;
    if (!finalPath) {
      // fallback: look for newest file in download dir (any recent image-like file)
      const started = Date.now() - 180000;
      const files = fs.readdirSync(DOWNLOAD_DIR).map(n => path.join(DOWNLOAD_DIR, n))
        .filter(p => { try { return fs.statSync(p).isFile(); } catch { return false; } })
        .filter(p => /\.(png|jpe?g|webp)$/i.test(p) || /Gemini_Generated_Image/i.test(path.basename(p)) || /^[0-9a-f-]{20,}$/i.test(path.basename(p)))
        .map(p => ({p, t: fs.statSync(p).mtimeMs, sz: fs.statSync(p).size}))
        .filter(x => x.t >= started && x.sz > 1000)
        .sort((a,b)=>b.t-a.t);
      if (files[0]) finalPath = files[0].p;
    }

    // Wait until file exists and size is stable (don't close before download finishes)
    if (finalPath) {
      for (let i=0;i<30;i++) {
        if (fs.existsSync(finalPath)) {
          const s1 = fs.statSync(finalPath).size;
          await sleep(1000);
          const s2 = fs.existsSync(finalPath) ? fs.statSync(finalPath).size : 0;
          if (s1 > 1000 && s1 === s2) break;
        } else {
          await sleep(1000);
        }
      }
    }

    if (!finalPath || !fs.existsSync(finalPath)) throw new Error('Download not found in ' + DOWNLOAD_DIR);
    log('downloaded:', finalPath);

    let outPath = finalPath;
    if (OUT) {
      outPath = path.resolve(OUT);
      fs.mkdirSync(path.dirname(outPath), { recursive: true });
      fs.copyFileSync(finalPath, outPath);
      log('copied to:', outPath);
    }

    console.log(outPath);
  } finally {
    if (!KEEP_TAB) {
      try { await cdp.send('Target.closeTarget', { targetId }); } catch {}
    }
    cdp.close();
  }
}

main().catch((e) => { console.error('ERROR:', e.message || e); process.exit(1); });
