
// Appended to the checksum-pinned KasmVNC module. `o` is its UI controller.
;(() => {
  if (!matchMedia('(pointer: coarse)').matches && !/Android|iPhone|iPad/.test(navigator.userAgent)) return;

  // Auto anti-aliasing also multiplies small screen resolutions by a DPR
  // factor. Request CSS pixels, even on high density Android displays.
  const setting = o.getSetting.bind(o);
  const phone = new Map([['resize', 'remote'], ['view_clip', false], ['enable_hidpi', false],
    ['anti_aliasing', 1], ['video_quality', 2],
    ['clipboard_up', false], ['clipboard_down', false], ['clipboard_seamless', false],
    ['virtual_keyboard_visible', false]]);
  o.getSetting = (key, ...args) => phone.has(key) ? phone.get(key) : setting(key, ...args);
  document.getElementById('noVNC_notification_overlay').style.setProperty('display', 'none', 'important');

  const keyboard = document.createElement('button');
  keyboard.id = 'workbench-phone';
  keyboard.setAttribute('aria-label', 'Show keyboard');
  keyboard.innerHTML = '<svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="1" y="5" width="22" height="14" rx="3"/><path stroke-dasharray="2 2" d="M5 9h14M5 12h14"/><path d="M8 15h8"/></svg>';
  keyboard.style.cssText = 'position:fixed;z-index:10000;width:44px;height:44px;padding:0;display:grid;place-items:center;background:#302843cc;color:white;border:1px solid #ffffff88;border-radius:50%;touch-action:manipulation;margin:calc(-1 * env(safe-area-inset-bottom, 0px)) 0 0';
  document.body.append(keyboard);
  const input = document.createElement('input');
  input.type = 'password';
  input.autocomplete = 'off';
  input.setAttribute('aria-label', 'Remote keyboard input');
  input.style.cssText = 'position:absolute;opacity:0;width:1px;height:1px;font-size:16px;pointer-events:none';
  document.body.append(input);
  function key(sym) { o.rfb?.sendKey(sym, null); }
  function reset() { input.value = ' '; input.setSelectionRange(1, 1); }
  // RFB exposes pixels, not editable targets. Never guess from page content.
  // Back can dismiss Android's IME without blur. Always create a fresh focus
  // transition synchronously within this activation, never toggle on focus.
  keyboard.onmousedown = e => e.preventDefault();
  keyboard.onclick = () => {
    input.blur();
    reset();
    input.focus({preventScroll:true});
    navigator.virtualKeyboard?.show?.();
  };
  input.onblur = () => { input.value = ''; };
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
  let width, height, lastTap = 0, gesture, pending, settle;
  function layout() {
    const w = Math.round(viewport.width || innerWidth), h = Math.round(viewport.height || innerHeight);
    const left = viewport.offsetLeft || 0, top = viewport.offsetTop || 0;
    if (!w || !h || document.hidden) return;
    // Only compensate for substantial, same-width keyboard occlusion. Moving
    // the display instead of resizing X here keeps extension panels open.
    if (width !== w) lastTap = 0;
    // Retain the pre-animation height across intermediate IME frames.
    // Settle smaller changes (such as browser chrome) after motion stops.
    clearTimeout(settle);
    if (width !== w || document.activeElement !== input || h >= height) height = h;
    else if (height - h < 120) {
      settle = setTimeout(() => { height = h; layout(); }, 180);
    }
    width = w;
    const shift = Math.min(height - h, Math.max(0, lastTap - h / 2));
    Object.assign(keyboard.style, {left:left+w-52+'px', top:top+h-52+'px'});
    Object.assign(input.style, {position:'fixed', left:left+8+'px', top:top+8+'px'});
    const rfb = o.rfb, screen = rfb?._screen;
    if (!screen) return;
    // The pinned client measures the canvas parent, not the canvas. Its
    // window resize handler alone misses visual-viewport-only changes.
    Object.assign(screen.style, {position:'fixed', left:left+'px', top:top-shift+'px',
      width:w+'px', height:height+'px', touchAction:'none'});
    clearTimeout(pending);
    pending = setTimeout(() => {
      if (o.rfb === rfb && rfb._rfbConnectionState === 'connected' &&
          (rfb._fbWidth !== (w & ~1) || rfb._fbHeight !== (height & ~1))) rfb._requestRemoteResize();
    }, 250);
  }
  const resized = () => requestAnimationFrame(layout);
  document.addEventListener('visibilitychange', resized);
  window.addEventListener('resize', resized);
  viewport.addEventListener('resize', resized);
  viewport.addEventListener('scroll', resized);
  new MutationObserver(resized).observe(document.getElementById('noVNC_container'), {childList:true});
  layout();

  // Swipe to scroll. Hold then move for a left-button canvas drag.
  function touch(e) {
    const rfb = o.rfb, canvas = rfb?._canvas;
    if (!canvas || e.target !== canvas) return;
    e.preventDefault(); e.stopImmediatePropagation();
    const rect = canvas.getBoundingClientRect();
    const [a,b] = e.touches;
    const g = gesture;
    if (b || e.type === 'touchcancel' || !a) {
      gesture = null;
      if (!g || g.rfb !== rfb) return;
      if (g.drag) rfb._fakeMouseButton(g.x,g.y,false,1);
      else if (!g.moved && !b && e.type === 'touchend') {
        lastTap = g.y;
        rfb._fakeMouseButton(g.x,g.y,true,1);
        rfb._fakeMouseButton(g.x,g.y,false,1);
        resized();
      }
      return;
    }
    const x = (a.clientX-rect.left)/rect.width * canvas.width * rfb._display.scale;
    const y = (a.clientY-rect.top)/rect.height * canvas.height * rfb._display.scale;
    if (e.type === 'touchstart') {
      gesture = {rfb,x,y,start:e.timeStamp};
      return;
    }
    if (!g || g.rfb !== rfb) return;
    if (!g.moved) {
      if (Math.hypot(x-g.x,y-g.y) < 7) return;
      g.moved = true;
      g.drag = e.timeStamp-g.start >= 300;
      if (g.drag) rfb._fakeMouseButton(g.x,g.y,true,1);
    }
    if (g.drag) rfb._handleMouseMove(x,y,false,true);
    else rfb._sendScroll(g.x,g.y,g.x-x,g.y-y);
    g.x = x; g.y = y;
  }
  for (const name of ['touchstart','touchmove','touchend','touchcancel'])
    window.addEventListener(name, touch, {capture:true, passive:false});
})();