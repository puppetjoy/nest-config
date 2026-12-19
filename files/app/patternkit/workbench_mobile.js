
// Appended to the checksum-pinned KasmVNC module. `o` is its UI controller.
;(() => {
  if (!matchMedia('(pointer: coarse)').matches && !/Android|iPhone|iPad/.test(navigator.userAgent)) return;

  // Keep the remote window stable, including extension popups. Don't persist
  // phone preferences into a desktop visit or sync the system clipboard.
  const setting = o.getSetting.bind(o);
  const phone = new Map([['resize', 'scale'], ['view_clip', false], ['enable_hidpi', false],
    ['clipboard_up', false], ['clipboard_down', false], ['clipboard_seamless', false],
    ['virtual_keyboard_visible', false]]);
  o.getSetting = (key, ...args) => phone.has(key) ? phone.get(key) : setting(key, ...args);

  const bar = document.createElement('div');
  bar.id = 'workbench-phone';
  bar.style.cssText = 'position:fixed;display:flex;justify-content:center;gap:5px;background:#211f2b;padding:4px 0;z-index:10000;touch-action:manipulation';
  document.body.append(bar);
  const input = document.createElement('input');
  input.type = 'password';
  input.autocomplete = 'off';
  input.setAttribute('aria-label', 'Remote keyboard input');
  input.style.cssText = 'position:absolute;opacity:0;width:1px;height:1px;font-size:16px;pointer-events:none';
  bar.append(input);
  function button(label, action) {
    const el = document.createElement('button');
    el.textContent = label;
    el.style.cssText = 'min-width:44px;height:44px;font:bold 16px system-ui;background:#423955;color:white;border:1px solid #a79cc4;border-radius:10px';
    el.onmousedown = e => e.preventDefault();
    el.onclick = action;
    bar.append(el);
    return el;
  }
  function key(sym) { o.rfb?.sendKey(sym, null); }
  function reset() { input.value = ' '; input.setSelectionRange(1, 1); }
  let typing = false;
  const keyboard = button('Keyboard', () => {
    if (typing) input.blur();
    else { reset(); input.focus({preventScroll:true}); }
  });
  input.onfocus = () => { typing = true; keyboard.textContent = 'Hide keys'; };
  input.onblur = () => { typing = false; keyboard.textContent = 'Keyboard'; input.value = ''; };
  // Consume text once, not both keydown and input. A sentinel lets Android
  // remove a character even when there is no local text to delete.
  input.oninput = e => {
    if (e.isComposing) return;
    if (e.inputType === 'deleteContentBackward') key(0xff08);
    else if (e.inputType === 'insertText' || e.inputType === 'insertCompositionText') {
      for (const ch of e.data || '') {
        const cp = ch.codePointAt(0);
        key(cp < 256 ? cp : 0x01000000 + cp);
      }
    }
    reset();
  };
  input.onkeydown = e => {
    e.stopPropagation();
    if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); key(0xff0d); }
  };
  input.onkeyup = e => e.stopPropagation();
  input.onpaste = e => e.preventDefault();

  const viewport = window.visualViewport || window;
  let zoom = 1, x = .5, y = .5, gesture;
  const clamp = (v, max) => Math.min(Math.max(v, 0), Math.max(0, max));
  function layout() {
    const viewport = window.visualViewport || window;
    const w = viewport.width || innerWidth, h = viewport.height || innerHeight;
    const left = viewport.offsetLeft || 0, top = viewport.offsetTop || 0;
    const available = h - bar.offsetHeight;
    Object.assign(bar.style, {left:left+'px', top:(top+available)+'px', width:w+'px'});
    const canvas = o.rfb?._canvas;
    if (!canvas?.width || !canvas.height) return;
    const scale = zoom * Math.min(w / canvas.width, available / canvas.height);
    const width = scale * canvas.width, height = scale * canvas.height;
    const offset = (size, view, pos) => size <= view ? (view-size)/2 : -clamp(size*pos-view/2, size-view);
    Object.assign(canvas.style, {position:'fixed', margin:'0', touchAction:'none',
      left:left+offset(width,w,x)+'px', top:top+offset(height,available,y)+'px',
      width:width+'px', height:height+'px'});
  }
  button('−', () => { zoom = Math.max(1, zoom / 1.5); layout(); });
  button('+', () => { zoom = Math.min(6, zoom * 1.5); layout(); });
  button('Fit', () => { zoom = 1; x = y = .5; layout(); });
  const resized = () => requestAnimationFrame(layout);
  document.addEventListener('visibilitychange', resized);
  window.addEventListener('resize', resized, true);
  viewport.addEventListener('resize', resized);
  viewport.addEventListener('scroll', layout);
  new MutationObserver(layout).observe(document.documentElement, {attributes:true, attributeFilter:['class']});
  new ResizeObserver(resized).observe(document.documentElement);
  layout();

  // One finger taps or wheels; two fingers move and scale the local view.
  function touch(e) {
    const rfb = o.rfb, canvas = rfb?._canvas;
    if (!canvas || e.target !== canvas) return;
    e.preventDefault(); e.stopImmediatePropagation();
    const rect = canvas.getBoundingClientRect();
    const [a,b] = e.touches;
    if (e.type === 'touchcancel') { gesture = null; return; }
    if (e.type === 'touchstart') {
      gesture = {start:a.clientY, last:a.clientY, cx:a.clientX, cy:a.clientY,
        px:(a.clientX-rect.left)/rect.width, py:(a.clientY-rect.top)/rect.height};
      if (b) Object.assign(gesture, {multi:true, x, y, zoom,
        distance:Math.max(1,Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY))});
      return;
    }
    const g = gesture;
    if (!g) return;
    if (g.multi) {
      if (!b) { gesture = null; return; }
      zoom = Math.max(1,Math.min(6,g.zoom*Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY)/g.distance));
      x = clamp(g.x-(a.clientX-g.cx)/rect.width,1);
      y = clamp(g.y-(a.clientY-g.cy)/rect.height,1);
      layout(); return;
    }
    // Kasm translates from its own display scale to framebuffer pixels.
    const px = g.px * canvas.width * rfb._display.scale;
    const py = g.py * canvas.height * rfb._display.scale;
    if (a) {
      if (Math.hypot(a.clientY-g.start,a.clientX-g.cx)>7) g.moved = true;
      if (g.moved && Math.abs(g.last-a.clientY)>12) {
        rfb._sendScroll(px,py,0,g.last-a.clientY);
        g.last = a.clientY;
      }
    } else {
      if (!g.moved) {
        x = g.px; y = g.py;
        rfb._fakeMouseButton(px,py,true,1);
        rfb._fakeMouseButton(px,py,false,1);
      }
      gesture = null;
    }
  }
  for (const name of ['touchstart','touchmove','touchend','touchcancel'])
    window.addEventListener(name, touch, {capture:true, passive:false});
})();
