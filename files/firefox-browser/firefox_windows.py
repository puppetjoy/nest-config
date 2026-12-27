"""Resident same-session Firefox windows. Native identities never outlive a session.

No URL/title ownership inference, replacement native sessions, global focus or XTest.
The durable journal is written before creation/input/close. A broken controller
preserves existing windows; observer reconnects retain the exact native session.
"""
from __future__ import annotations

import base64
import hashlib
import contextlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time
from urllib.parse import urlsplit

SCOPE = re.compile(r"kanban:[A-Za-z0-9_.-]+:t_[A-Za-z0-9_-]+\Z")
TERMINAL = {"completed", "cancelled", "denied", "superseded"}


class ControlError(RuntimeError):
    """Fixed public errors; never include native exceptions or page data."""
    def __init__(self, code, message, outcome="not_started"):
        super().__init__(message)
        self.code = code
        self.outcome = outcome

NATIVE_LIMIT = 4 * 1024 * 1024
# BiDi has no asynchronous initiator field. Supplement (never replace) the
# isolated trusted-input witness with a short-lived, document-local trace.
# Never pass the observed download URL, file data or bridge state to the page.
TRACE = """(node, key) => {
 const el=node.closest('button,a[href],[role=button],input[type=button],input[type=submit]');
 if(!el || !window.navigation || key in window)return false;
 const stop=new AbortController(), options={capture:true,signal:stop.signal};
 const responses=new WeakSet(), blobs=new WeakSet(), urls=new Set(), undo=[];
 let event=null, timer=false, destination='', ambiguous=false;
 const active=()=>!stop.signal.aborted && (timer || !!event?.eventPhase);
 const wrap=(obj,name,make)=>{
   const orig=obj[name], replacement=make(orig);
   obj[name]=replacement;
   undo.push(()=>{if(obj[name]===replacement)obj[name]=orig});
   if(obj[name]!==replacement)throw Error();
 };
 const later=window.setTimeout.bind(window);
 const finish=()=>{stop.abort();for(const restore of undo.splice(0))restore()};
 later(finish,6500);
 later(()=>{delete window[key]},65000);
 window.addEventListener('click',e=>{
   if(e.isTrusted && e.composedPath().includes(el))event=e;
 },options);
 navigation.addEventListener('navigate',e=>{
   if(!e.isTrusted)return;
   const url=e.destination.url;
   if(!(active() || urls.has(url)))return;
   if(destination && destination!==url)ambiguous=true;
   if(url.length<=16384)destination=url;
 },options);
 // Preserve the original promise and body. Track object identity only.
 const track=(promise,set)=>{promise.then(value=>set.add(value),()=>{});return promise};
 try {
   wrap(window,'fetch',orig=>function(...args){
     const own=active(), result=Reflect.apply(orig,this,args);
     return own ? track(result,responses) : result;
   });
   wrap(Response.prototype,'blob',orig=>function(...args){
     const result=Reflect.apply(orig,this,args);
     return responses.has(this) ? track(result,blobs) : result;
   });
   wrap(URL,'createObjectURL',orig=>function(...args){
     const url=Reflect.apply(orig,this,args);
     if(!stop.signal.aborted && (active() || blobs.has(args[0]))) {
       if(urls.size>=32)ambiguous=true; else urls.add(url);
     }
     return url;
   });
   wrap(window,'setTimeout',orig=>function(fn,...args){
     if(!active() || typeof fn!=='function')return Reflect.apply(orig,this,[fn,...args]);
     return Reflect.apply(orig,this,[function(...values){
       timer=true;try{return Reflect.apply(fn,this,values)}finally{timer=false}
     },...args]);
   });
   Object.defineProperty(window,key,{configurable:true,value:()=>{finish();return ambiguous?'':destination}});
   return true;
 } catch {finish();return false}
}"""


# An isolated realm witnesses the actual trusted click, not just a successful
# performActions reply. A document change destroys the witness.
ARM = """(node, token) => {
 const el=node.closest('button,a[href],[role=button],input[type=button],input[type=submit]');
 if(!el || el.matches(':disabled,[aria-disabled=true]') || el.closest('[inert]') ||
    !el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) return false;
 const previous=globalThis.capture;
 if(previous) previous.stop.abort();
 const stop=new AbortController(), state={token,stop,click:null,bad:false};
 globalThis.capture=state;
 for(const name of ['click','keydown','pointerdown']) window.addEventListener(name,e=>{
   if(!e.isTrusted)return;
   if(state.click!==null || name==='keydown' || !e.composedPath().includes(el))state.bad=true;
   if(name==='click')state.click=Math.floor(performance.timeOrigin+e.timeStamp);
 },{capture:true,signal:stop.signal});
 setTimeout(()=>stop.abort(),65000);
 return true;
}"""
WITNESS = """token => {
 const s=globalThis.capture;
 return s && s.token===token && !s.bad && s.click!==null ? s.click : -1;
}"""


def interrupted():
    return ControlError("FIREFOX_DOWNLOAD_INTERRUPTED", "native download interrupted, expired or unbound; no bytes returned; do not re-click", "uncertain")


def completed_bytes(filepath):
    # Only a Firefox completion event supplies this path. Open one direct child
    # of the fixed downloads directory, never enumerate it or follow symlinks.
    root = Path.home() / "Downloads"
    path = Path(filepath)
    if path.parent != root or path.name.endswith(".part"):
        raise interrupted()
    directory = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_uid != os.geteuid():
            raise interrupted()
        if before.st_size > NATIVE_LIMIT:
            raise ControlError("FIREFOX_DOWNLOAD_OVERSIZE", "Firefox file exceeds the 4 MiB collection limit", "uncertain")
        raw = stream.read(NATIVE_LIMIT + 1)
        after = os.fstat(fd)
        if len(raw) != before.st_size or before.st_ctime_ns != after.st_ctime_ns:
            raise interrupted()
        return raw


class Transfer:
    def __init__(self, scope, record, observer):
        self.binding = (scope, record["epoch"], record["window"], record["context"])
        self.observer = observer
        self.token = secrets.token_hex(16)
        self.trace = secrets.token_hex(16)
        self.destination = None
        self.armed = time.monotonic()
        self.expires = self.armed + 60
        self.started = self.identity = self.error = self.raw = None
        self.ready = False

    def event(self, method, params):
        if self.error or self.ready or time.monotonic() >= self.expires or params.get("context") != self.binding[-1]:
            return
        try:
            identity = params.get("download")
            if not identity:
                raise interrupted()
            if method == "browsingContext.downloadWillBegin":
                if self.identity or urlsplit(params["url"]).scheme not in {"blob", "https", "http"}:
                    raise ControlError("FIREFOX_DOWNLOAD_AMBIGUOUS", "multiple or unsupported native transfers; no file selected", "uncertain")
                self.identity, self.started = identity, params["timestamp"]
                self.destination = hashlib.sha256(params["url"].encode()).digest()
            elif method == "browsingContext.downloadEnd":
                if identity != self.identity or params.get("status") != "complete" or self.raw is not None:
                    raise interrupted()
                self.raw = completed_bytes(params["filepath"])
                self.finished = time.monotonic()
                # Never echo a signed path, query, page-provided name or URL.
                suffix = Path(params["filepath"]).suffix.lower()
                self.filename = "download" + (suffix if suffix in {".gz", ".zip", ".json", ".gpx", ".pdf", ".csv", ".txt"} else ".bin")
        except ControlError as exc:
            self.error = exc
        except Exception:
            self.error = interrupted()


# Fixed source only. Selectors and text are JSON arguments, never source.
ELEMENT = """(selector, inputX, inputY) => {
 const rendered=e=>{if(!e)return false;const r=e.getBoundingClientRect(),s=getComputedStyle(e);
 return !!(r.width&&r.height)&&s.visibility!=='hidden'&&s.visibility!=='collapse'&&s.display!=='none'};
 const found=selector ? [...document.querySelectorAll(selector)].filter(rendered) : [document.elementFromPoint(inputX,inputY)];
 if(found.length!==1 || !found[0])throw Error('target is not unique');
 const e=found[0], r=e.getBoundingClientRect(), s=getComputedStyle(e);
 if(!r.width||!r.height||s.visibility==='hidden'||s.display==='none'||e.disabled)throw Error('target unavailable');
 const x=selector ? Math.max(0,r.left)+Math.min(r.width,innerWidth-Math.max(0,r.left))/2 : inputX;
 const y=selector ? Math.max(0,r.top)+Math.min(r.height,innerHeight-Math.max(0,r.top))/2 : inputY;
 const hit=document.elementFromPoint(x,y);
 if(x<0||y<0||x>=innerWidth||y>=innerHeight||!hit||!(hit===e||e.contains(hit)))throw Error('target outside viewport or intercepted');
 const hint=[e.name,e.id,e.getAttribute('aria-label'),e.getAttribute('autocomplete'),
 e.getAttribute('placeholder'),...(e.labels?[...e.labels].map(l=>l.innerText):[])].join(' ');
 const protectedField=e.matches('input[type=password],input[type=hidden],input[type=file]')||
 /password|passcode|verification|one.time|security.code|cvv|cvc|card.number|account.number|routing.number|secret|token|recovery.code/i.test(hint);
 return {node:e, protected:protectedField, editable:(e.matches('input,textarea')||e.isContentEditable)&&!e.readOnly,
 multiline:e.matches('textarea')||e.isContentEditable,
 x,y};
}"""
DOWNLOAD = """async (selector) => {
 const links=[...document.querySelectorAll(selector)].filter(e=>e.matches('a[href]')&&e.getClientRects().length);
 if(links.length!==1)throw Error('one rendered download link required');
 const link=links[0], url=new URL(link.href,location.href);
 if(!['https:','http:','blob:'].includes(url.protocol)||url.username||url.password)throw Error('unsupported link');
 const abort=new AbortController(), timer=setTimeout(()=>abort.abort(),7000);
 try {
  const response=await fetch(url.href,{method:'GET',credentials:'include',signal:abort.signal});
  if(!response.ok||!response.body)throw Error('download unavailable');
  const reader=response.body.getReader(), chunks=[]; let size=0;
  while(true){const {done,value}=await reader.read();if(done)break;size+=value.length;
   if(size>1048576){await reader.cancel();throw Error('download exceeds 1 MiB');}chunks.push(value);}
  let binary='';for(const chunk of chunks)for(let i=0;i<chunk.length;i+=8192)binary+=String.fromCharCode(...chunk.subarray(i,i+8192));
  return {data:btoa(binary),filename:link.download||url.pathname.split('/').pop()||'download',
   content_type:response.headers.get('content-type')||'application/octet-stream'};
 } finally {clearTimeout(timer);}
}"""


FIELD = """(e) => ({active:document.activeElement===e,value:e.isContentEditable?e.innerText:e.value,
 start:e.selectionStart,end:e.selectionEnd,visible:!!(e.getBoundingClientRect().width&&e.getBoundingClientRect().height)})"""


def valid_scope(scope):
    if not isinstance(scope, str) or (scope != "owner" and not SCOPE.fullmatch(scope)):
        raise ValueError("invalid immutable window scope")
    return scope


def process_generation(pid):
    if type(pid) is not int or pid <= 0:
        raise ValueError("invalid native browser process")
    started = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[19]
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    namespace = os.stat(f"/proc/{pid}/ns/pid").st_ino
    return hashlib.sha256(f"{boot}:{namespace}:{pid}:{started}".encode()).hexdigest()


def driver_request(method, path, data=None):
    connection = http.client.HTTPConnection("127.0.0.1", 4444, timeout=15)
    try:
        connection.request(method, path, body=json.dumps(data) if data is not None else None,
                           headers={"Content-Type": "application/json"})
        reply = connection.getresponse()
        raw = reply.read(1_000_001)
        if len(raw) > 1_000_000 or reply.status >= 400:
            raise RuntimeError("private resident driver request failed")
        return json.loads(raw)["value"]
    finally:
        connection.close()


def validate_session_endpoint(session, endpoint):
    if not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session) or not isinstance(endpoint, str):
        raise ValueError("invalid resident session identity")
    parsed = urlsplit(endpoint)
    if (parsed.scheme != "ws" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.port != 9222 or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path != "/session/" + session):
        raise RuntimeError("invalid private resident session endpoint")


class Windows:
    def __init__(self, path, connect=None):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.connect = connect or self._connect
        self.browser = None
        self.downloads = {}
        self.broken = False
        self.epoch = secrets.token_hex(24)
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {"windows": {}, "actions": {}}
        # Old uncertain keys remain non-replayable across the architecture
        # transition. Keep the original journal intact; import no draft data.
        legacy = self.path.parent / "state.json"
        self.legacy_keys = set(json.loads(legacy.read_text()).get("action_keys", {})) if legacy.exists() else set()
        self.legacy_keys.update(self.state.get("retired_action_keys", []))
        # A fresh native session changes identities even for existing windows.
        # Do not reconnect to old IDs, guess by URL, or spawn replacements.
        self.orphaned = any(r.get("state") not in {"closed", "retired"} for r in self.state["windows"].values())
        if self._resumable():
            self.epoch = self.state["controller"]["epoch"]
            self.orphaned = False
        elif not self.state.get("controller") and self.state.get("reconciliation", {}).get("epoch"):
            self.epoch = self.state["reconciliation"]["epoch"]
            self.orphaned = False  # Explicit grant committed before native session creation.

    def _resumable(self):
        controller = self.state.get("controller", {})
        try:
            return (controller.get("state") == "ready"
                    and process_generation(controller["pid"]) == controller["generation"])
        except (OSError, ValueError, KeyError, IndexError):
            return False

    def reconcile_generation(self, grant):
        """Local administrator-only transition, under the exclusive server lease.

        The grant is supplied by the operator after exact owner authorization,
        never accepted from the public bridge or inferred from recovery prose.
        Crash before the final journal commit leaves the old generation fenced.
        """
        with self.operation():
            if set(grant) not in ({"approval", "scope", "journal_sha256"},
                                  {"approval", "scope", "journal_sha256", "retire_unresolved"}):
                raise ValueError("exact scoped reconciliation grant required")
            exemptions = grant.get("retire_unresolved", [])
            if not isinstance(exemptions, list) or any(
                    not isinstance(e, dict) or set(e) != {"journal", "key_sha256", "record_sha256"}
                    or e["journal"] != "state.json"
                    or any(not isinstance(e[k], str) or not re.fullmatch(r"[a-f0-9]{64}", e[k])
                           for k in ("key_sha256", "record_sha256")) for e in exemptions):
                raise ValueError("exact historical legacy record fingerprints required")
            allowed = {(e["journal"], e["key_sha256"], e["record_sha256"]) for e in exemptions}
            if len(allowed) != len(exemptions):
                raise ValueError("duplicate historical retirement fingerprint")
            scope = valid_scope(grant["scope"])
            approval = grant["approval"]
            if (scope == "owner" or not isinstance(approval, str)
                    or not re.fullmatch(r"(?:apr-[A-Za-z0-9_-]+|owner-instruction:[1-9][0-9]*:[a-f0-9]{64})", approval)):
                raise ValueError("exact request and owner approval reference required")
            previous = self.state.get("reconciliation")
            if previous and previous.get("approval") == approval:
                if (previous.get("scope") != scope or previous.get("journal_sha256") != grant["journal_sha256"]
                        or previous.get("retire_unresolved", []) != exemptions):
                    raise RuntimeError("conflicting reconciliation receipt")
                return  # Never retire the newly established generation twice.
            if not self.orphaned or self._resumable() or self.browser is not None:
                raise RuntimeError("only an unconnected lost generation may be retired")
            scoped = self.state["windows"].get(scope, {})
            # Generation authority does not authorize reopening a closed task.
            # Preserve its exact tombstone below, including late terminal identity.
            if scoped.get("terminal") and scoped.get("state") != "closed":
                raise RuntimeError("terminal acceptance scope cannot be reopened")
            journals = {p.name: p.read_bytes() for p in sorted(self.path.parent.glob("*.json"))}
            digest = hashlib.sha256(json.dumps({name: hashlib.sha256(raw).hexdigest()
                                               for name, raw in journals.items()}, sort_keys=True).encode()).hexdigest()
            if digest != grant["journal_sha256"] or json.loads(journals[self.path.name]) != self.state:
                raise RuntimeError("journal changed since the authorized safety read")
            retired_keys = set(self.legacy_keys) | set(self.state.get("retired_action_keys", []))
            matched = set()
            for name, raw in journals.items():
                journal = json.loads(raw)
                retired_keys.update(journal.get("actions", {}))
                retired_keys.update(journal.get("action_keys", {}))
                for field in ("actions", "action_keys"):
                    for key, record in journal.get(field, {}).items():
                        if isinstance(record, dict) and record.get("state", record.get("delivery_state")) == "delivered":
                            continue
                        fingerprint = (name, hashlib.sha256(key.encode()).hexdigest(),
                                       hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest())
                        if (field != "action_keys" or not isinstance(record, dict)
                                or record.get("delivery_state") not in {"delivery_started", "delivery_uncertain"}
                                or fingerprint not in allowed):
                            raise RuntimeError("pending or uncertain input prevents reconciliation")
                        matched.add(fingerprint)
            if matched != allowed:
                raise RuntimeError("historical retirement records missing or changed")
            # Never end an existing native session just to make a new one fit.
            deadline = time.monotonic() + 5
            while True:
                try:
                    driver_ready = driver_request("GET", "/status").get("ready")
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.1)
            if driver_ready is not True:
                raise RuntimeError("native driver already occupied; preserve without session replacement")
            history = self.path.parent / "generation-history"
            history.mkdir(mode=0o700, exist_ok=True)
            archive = history / (digest + ".json")
            bundle = json.dumps({"grant": grant, "journals": {name: raw.decode("utf-8")
                                for name, raw in journals.items()}}, sort_keys=True).encode()
            try:
                fd = os.open(archive.with_suffix(".new"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(bundle)
                    stream.flush()
                    os.fsync(stream.fileno())
                    os.fchmod(stream.fileno(), 0o400)
                os.link(archive.with_suffix(".new"), archive)
            except FileExistsError:
                if archive.read_bytes() != bundle:
                    raise RuntimeError("immutable generation archive conflicts") from None
            finally:
                archive.with_suffix(".new").unlink(missing_ok=True)
            for directory_path in (history, self.path.parent):
                directory = os.open(directory_path, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            retired = {key: record if record.get("state") in {"closed", "retired"} else {"state": "retired", "archive": archive.name}
                       for key, record in self.state["windows"].items()
                       if key != "owner" and (key != scope or record.get("state") == "closed")}
            # Keep every action key non-replayable; full original bindings and
            # all journals are immutable history, not claimed as closed windows.
            replacement = {**self.state, "windows": retired, "retired_action_keys": sorted(retired_keys),
                           "reconciliation": {**grant, "epoch": self.epoch}}
            replacement.pop("controller", None)
            original = self.state
            self.state = replacement
            try:
                self._save()
            except BaseException:
                self.state = original
                self.broken = True
                raise
            self.orphaned = False
            self.broken = False
            self.legacy_keys.update(retired_keys)

    @contextlib.contextmanager
    def operation(self):
        # Covers owner-viewer and API clients alike; nested dispatch is reentrant.
        if not self.lock.acquire(timeout=5):
            raise ControlError("FIREFOX_BUSY", "resident controller busy; no operation started")
        try:
            yield
        finally:
            self.lock.release()

    def _connect(self):
        from secure_browser_local_bidi import CdpSession
        controller = self.state.get("controller")
        if controller:
            if not self._resumable():
                raise RuntimeError("resident native session identity lost; no replacement session")
        else:
            self.state["controller"] = {"state": "creating", "epoch": self.epoch}
            self._save()
            # Readiness reads may wait; session creation itself is sent ONCE.
            deadline = time.monotonic() + 5
            while True:
                try:
                    driver_request("GET", "/status")
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.1)
            created = driver_request("POST", "/session", {"capabilities": {"alwaysMatch": {"browserName": "firefox", "webSocketUrl": True, "unhandledPromptBehavior": "ignore"}}})
            endpoint = created["capabilities"]["webSocketUrl"]
            validate_session_endpoint(created["sessionId"], endpoint)
            pid = created["capabilities"]["moz:processID"]
            controller = {"state": "ready", "epoch": self.epoch, "pid": pid, "generation": process_generation(pid),
                          "session": created["sessionId"], "endpoint": endpoint}
            self.state["controller"] = controller
            self._save()
        # Classic session owns identity. Closing this observer socket does not
        # call session.end or change native window/context IDs.
        validate_session_endpoint(controller["session"], controller["endpoint"])
        driver_request("GET", "/session/" + controller["session"] + "/window/handles")
        return CdpSession(websocket_url=controller["endpoint"])

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".new")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(self.state, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, self.path)
        directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def _call(self, method, params=None, *, on_reply=None):
        if self.broken and self._resumable():
            self.browser = None
            self.broken = False  # Reconnect identity, never replay the failed call.
        if self.broken or self.orphaned:
            raise ControlError("FIREFOX_IDENTITY_LOST", "window controller identity lost; preserved windows require explicit recovery; no replacement created")
        try:
            if self.browser is None:
                self.browser = self.connect()
            if on_reply is not None:
                return self.browser._bidi(method, params or {}, on_reply=on_reply)
            return self.browser._bidi(method, params or {})
        except BaseException as exc:
            if getattr(exc, "native_outcome", None) == "reply_pending":
                # Retain the sole observer and correlated callback for bounded
                # reconciliation. No command is replayed and no thread is added.
                raise ControlError("FIREFOX_NATIVE_OUTCOME_UNCERTAIN", "native creation reply pending; recover the retained observer; do not resend", "uncertain") from exc
            if on_reply is not None and getattr(exc, "native_outcome", None) == "not_started":
                raise ControlError("FIREFOX_CREATE_REJECTED", "creation was not sent; route to existing browser repair") from exc
            if on_reply is not None and getattr(exc, "native_code", None) in {
                    "invalid argument", "unsupported operation", "no such frame", "no such user context"}:
                raise ControlError("FIREFOX_CREATE_REJECTED", "native creation rejected without effect; route to existing browser repair") from exc
            # Never reconnect/retry a possibly delivered native operation.
            self.broken = True
            if self.browser is not None:
                try:
                    self.browser.close()
                except Exception:
                    pass
            if not isinstance(exc, Exception):
                raise
            raise ControlError("FIREFOX_NATIVE_OUTCOME_UNCERTAIN", "native window operation failed; preserve action key and window; read back before further input; no automatic retry", "uncertain") from exc

    def _tree(self):
        return self._call("browsingContext.getTree")["contexts"]

    def _visible_context(self, contexts):
        if len(contexts) == 1:
            return contexts[0]
        selected = []
        for context in contexts:
            result = self._call("script.evaluate", {
                "expression": 'document.visibilityState === "visible"',
                "target": {"context": context["context"], "sandbox": "nest-window-observation"},
                "awaitPromise": False, "resultOwnership": "none"})
            value = result.get("result") or {}
            if result.get("type") == "exception" or value.get("type") != "boolean":
                raise RuntimeError("bound-window tab visibility unavailable")
            if value.get("value") is True:
                selected.append(context)
        if len(selected) != 1:
            raise RuntimeError("selected context in bound window is ambiguous")
        return selected[0]

    def _resolve(self, record):
        if record.get("state") != "open" or record.get("epoch") != self.epoch:
            raise RuntimeError("window binding is closed or uncertain; refusing replacement")
        tree = self._tree()
        if record.get("owner"):
            selected = self._visible_context([c for c in tree if c.get("clientWindow") == record["window"]])
            if record["context"] != selected["context"]:
                record["context"] = selected["context"]
                self._save()
            return selected
        matches = [c for c in tree if c.get("context") == record["context"] and c.get("clientWindow") == record["window"]]
        if len(matches) != 1:
            raise RuntimeError("bound window identity changed; preserve without replacement")
        # Tabs moved into the window by an unrelated actor are not ours to close
        # or automatically select. Never infer a new selected context from URL.
        if [c["context"] for c in tree if c.get("clientWindow") == record["window"]] != [record["context"]]:
            raise RuntimeError("bound window contains unproven contexts; preserve and refuse input")
        return matches[0]

    def authorize_binding(self, grant):
        """Local operator only: admit one new binding, never replay an old create.

        Like reconcile_generation, this is not a public API. The administrator
        must independently verify the exact canonical nonterminal request and
        trusted proposal approval before supplying this short-lived grant.
        """
        with self.operation():
            if not isinstance(grant, dict) or set(grant) != {"approval", "scope", "archive", "epoch", "expires_at"}:
                raise ValueError("exact local binding recovery grant required")
            scope = valid_scope(grant["scope"])
            if (scope == "owner" or not isinstance(grant["approval"], str)
                    or not re.fullmatch(r"apr-[A-Za-z0-9_-]+", grant["approval"])
                    or type(grant["expires_at"]) is not int or grant["expires_at"] <= time.time()
                    or grant["epoch"] != self.epoch):
                raise ValueError("invalid or expired scoped binding recovery grant")
            record = self.state["windows"].get(scope, {})
            if record.get("terminal") or record.get("state") == "closed":
                raise RuntimeError("terminal scope cannot be reopened")
            previous = self.state.get("binding_recoveries", {}).get(scope)
            if previous:
                if previous != grant:
                    raise RuntimeError("conflicting binding recovery grant")
                return  # Includes an uncertain new creation: never send it twice.
            if (record.get("state") != "retired" or record.get("archive") != grant["archive"]
                    or not re.fullmatch(r"[a-f0-9]{64}\.json", str(grant["archive"]))):
                raise RuntimeError("grant does not identify the exact retired binding")
            if (self.orphaned or self.broken
                    or (self.state.get("controller") and not self._resumable())
                    or self.state.get("reconciliation", {}).get("epoch") != self.epoch):
                raise RuntimeError("current resident generation required for binding recovery")
            if any(r.get("state") != "delivered" for r in self.state["actions"].values()):
                raise RuntimeError("pending or uncertain input prevents binding recovery")
            archive = self.path.parent / "generation-history" / grant["archive"]
            bundle = json.loads(archive.read_bytes())
            original = json.loads(bundle["journals"][self.path.name])["windows"].get(scope)
            if not original or original.get("state") == "closed":
                raise RuntimeError("immutable history does not contain a recoverable binding")
            # Preserve both the tombstone provenance and the operator receipt.
            # Atomic commit precedes any later allocation by the normal caller.
            original_state = self.state
            self.state = {**self.state,
                          "binding_recoveries": {**self.state.get("binding_recoveries", {}), scope: dict(grant)},
                          "windows": {**self.state["windows"], scope: {**record, "state": "recovery_ready"}}}
            try:
                self._save()
            except BaseException:
                self.state = original_state
                raise

    def authorize_creation_recovery(self, grant):
        """Local administrator only, under a NEW exclusive controller lease.

        The operator must already have authority to abandon this exact missing
        receipt and allocate once. This is not a public bridge command, and the
        authorization label is provenance, not an approval-shaped capability.
        Unknown native windows remain untouched. Input keys remain fenced.
        """
        with self.operation():
            if not isinstance(grant, dict) or set(grant) != {
                    "scope", "authorization", "epoch", "creation_id", "journal_sha256", "expires_at"}:
                raise ValueError("exact local creation recovery grant required")
            scope = valid_scope(grant["scope"])
            if (scope == "owner" or not isinstance(grant["authorization"], str)
                    or not re.fullmatch(r"ar-[A-Za-z0-9_-]+", grant["authorization"])
                    or grant["epoch"] != self.epoch or type(grant["expires_at"]) is not int
                    or not time.time() < grant["expires_at"] <= time.time() + 600):
                raise ValueError("invalid scoped local creation recovery grant")
            previous = self.state.get("creation_recoveries", {}).get(scope)
            if previous:
                if previous["grant"] != grant:
                    raise RuntimeError("one bounded creation recovery per scope; no replacement loop")
                return  # Even if the new creation failed: never create twice.
            if self.browser is not None or not self._resumable() or self.orphaned:
                raise RuntimeError("new exclusive controller in the same native generation required")
            raw = self.path.read_bytes()
            if (hashlib.sha256(raw).hexdigest() != grant["journal_sha256"]
                    or json.loads(raw) != self.state):
                raise RuntimeError("journal changed since scoped recovery safety read")
            record = self.state["windows"].get(scope, {})
            if (record.get("state") != "creating" or record.get("context") or record.get("terminal")
                    or record.get("epoch") != self.epoch or record.get("creation_id") != grant["creation_id"]):
                raise RuntimeError("exact nonterminal creation without native receipt required")
            if any(r.get("state") != "delivered" for r in self.state["actions"].values()):
                raise RuntimeError("pending or uncertain input prevents creation recovery")
            # Preserve full old provenance in the same atomic transaction as
            # the new admission. No old native identity is adopted or closed.
            original = self.state
            self.state = {**original,
                          "creation_recoveries": {**original.get("creation_recoveries", {}),
                                                 scope: {"grant": dict(grant), "original": dict(record)}},
                          "binding_recoveries": {**original.get("binding_recoveries", {}), scope: dict(grant)},
                          "windows": {**original["windows"], scope: {"state": "recovery_ready", "epoch": self.epoch,
                                                                    "abandoned_creation_id": record["creation_id"]}}}
            try:
                self._save()
            except BaseException:
                self.state = original
                raise

    def _continue_after_browser_exit(self):
        """A dead browser cannot own live contexts; do not replay its actions.

        Reconnect to an available driver only after proving the recorded process
        generation is gone. Never stop Firefox, evict an occupied session, infer
        old identities or erase uncertainty. The persistent profile is untouched.
        """
        controller = self.state.get("controller", {})
        if controller.get("state") != "ready":
            return
        try:
            if process_generation(controller["pid"]) == controller["generation"]:
                return
        except (FileNotFoundError, ProcessLookupError):
            pass  # Proven absent; permission/read failures are not disappearance.
        if driver_request("GET", "/status").get("ready") is not True:
            return  # Another native session is occupied; never replace it.
        raw = self.path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        history = self.path.parent / "generation-history"
        history.mkdir(mode=0o700, exist_ok=True)
        archive = history / (digest + ".json")
        # Preserve exact old bindings and unknown actions before selecting a new
        # generation. This is history, not an action-retirement grant.
        try:
            fd = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            if archive.read_bytes() != raw:
                raise RuntimeError("conflicting browser generation history") from None
        directory = os.open(history, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        original, epoch = self.state, self.epoch
        self.state = {**original, "windows": {
            scope: record if record.get("state") == "closed" else
            {**record, "state": "closed" if record.get("terminal") else "retired", "archive": archive.name}
            for scope, record in original["windows"].items() if scope != "owner"}}
        self.state.pop("controller", None)
        self.epoch = secrets.token_hex(24)
        try:
            self._save()
        except BaseException:
            self.state, self.epoch = original, epoch
            self.broken = True
            raise
        self.browser = None
        self.orphaned = self.broken = False

    def acquire(self, scope):
        valid_scope(scope)
        with self.lock:
            self._continue_after_browser_exit()
            old = self.state["windows"].get(scope)
            # A disposed WINDOW is not a terminated REQUEST. Allocate normally
            # after verified closure, including old release/expiry records. The
            # independent action journal still fences every uncertain input key.
            if old and old.get("state") in {"closed", "retired", "recovery_ready"} and not old.get("terminal"):
                old = None
            if old:
                if old.get("terminal"):
                    raise ControlError("FIREFOX_SCOPE_TERMINAL", "request terminated; no browser operation started")
                if old.get("close_reason"):
                    raise RuntimeError("window cleanup pending; verify closure before reuse")
                if old.get("state") == "creating":
                    return self._finish_creation(old)
                if old.get("state") == "create_failed":
                    raise ControlError("FIREFOX_CREATE_REJECTED", "native creation was rejected without effect; inspect lifecycle status and route to browser repair")
                self._resolve(old)
                return old
            if self.broken or self.orphaned:
                self._tree()  # Fail before reserving another creation.
            tree = self._tree()
            if scope == "owner":
                # Reserve the pre-existing active owner window once, before
                # creating any background AR windows. Never map URLs/titles.
                if len(tree) == 1 and tree[0].get("clientWindow"):
                    context = tree[0]
                else:
                    active = [w["clientWindow"] for w in self._call("browser.getClientWindows").get("clientWindows", []) if w.get("active") is True]
                    if len(active) != 1 or any(r.get("window") == active[0] for r in self.state["windows"].values()):
                        raise RuntimeError("root owner identity is ambiguous; no window selected")
                    context = self._visible_context([c for c in tree if c.get("clientWindow") == active[0]])
            else:
                if "owner" not in self.state["windows"]:
                    self.acquire("owner")
                if (sum(r.get("state") not in {"closed", "retired"} for r in self.state["windows"].values()) >= 12
                        or len({c["clientWindow"] for c in tree if c.get("clientWindow")}) >= 12):
                    raise ControlError("FIREFOX_WINDOW_BUDGET", "native window budget reached; preserve existing windows; no operation started")
                record = {"state": "creating", "epoch": self.epoch, "creation_id": secrets.token_hex(24),
                          "lease_expires_at": time.time() + 1800,
                          "prior_windows": sorted({c["clientWindow"] for c in tree if c.get("clientWindow")})}
                self.state["windows"][scope] = record
                self._save()
                def receipt(reply):
                    # Only a transport-correlated native response can supply
                    # ownership, never URL/title or tree differences.
                    before = dict(record)
                    if reply.get("type") == "error" or "error" in reply:
                        code = reply.get("error")
                        record["native_error"] = code if code in {
                            "invalid argument", "unsupported operation", "no such frame", "no such user context", "unknown error"} else "other_native_error"
                        if code in {"invalid argument", "unsupported operation", "no such frame", "no such user context"}:
                            record.update(state="create_failed", native_error=code)
                    else:
                        context = (reply.get("result") or {}).get("context")
                        if isinstance(context, str) and context:
                            record["context"] = context
                    record["native_receipt_id"] = reply.get("id")
                    try:
                        self._save()
                    except BaseException:
                        record.clear()
                        record.update(before)
                        raise
                try:
                    self._call("browsingContext.create", {"type": "window", "background": True}, on_reply=receipt)
                except ControlError as exc:
                    cause = exc.__cause__
                    # Privacy-safe phase evidence, never native messages.
                    phase = getattr(cause, "native_outcome", None)
                    record["creation_outcome"] = phase or "transport_or_native_failure"
                    if phase == "not_started":
                        record.update(state="create_failed", native_error="transport_not_sent")
                    if phase == "reply_pending":
                        record["command_id"] = getattr(cause, "command_id", None)
                    with contextlib.suppress(OSError):
                        self._save()  # Diagnostics do not replace the original failure.
                    raise
                return self._finish_creation(record)
            record = {"state": "open", "epoch": self.epoch, "context": context["context"],
                      "window": context["clientWindow"], "viewer": secrets.token_urlsafe(32), "owner": scope == "owner"}
            self.state["windows"][scope] = record
            self._save()
            return record

    def _finish_creation(self, record):
        if not record.get("context") or record.get("epoch") != self.epoch or "prior_windows" not in record:
            raise ControlError("FIREFOX_CREATION_UNCERTAIN", "window creation has no retained native identity; preserve windows; explicit recovery required", "uncertain")
        deadline = time.monotonic() + 2
        while True:
            candidates = [c for c in self._tree() if c["context"] == record["context"]]
            if len(candidates) == 1 and candidates[0].get("clientWindow"):
                window = candidates[0]["clientWindow"]
                if window in record["prior_windows"]:
                    break
                record.update(state="open", window=window, viewer=secrets.token_urlsafe(32), owner=False)
                record.pop("prior_windows")
                self._save()
                return record
            if time.monotonic() >= deadline:
                break
            time.sleep(.05)
        raise ControlError("FIREFOX_CREATION_UNCERTAIN", "retained window creation is not yet proven; no replacement or replay permitted", "uncertain")

    def recovery(self, scope, *, reconcile=False):
        """Finite reconciliation; never allocate, infer ownership or replay."""
        valid_scope(scope)
        record = self.state["windows"].get(scope)
        state = record.get("state") if record else "unallocated"
        result = {"scope_state": state, "retry_allowed": False, "input_replay_allowed": False}
        if record and record.get("terminal") and state in {"retired", "recovery_ready"}:
            return {**result, "recovery_state": "terminal_binding_preserved", "next_action": "none",
                    "reason": "terminal_scope_fenced", "new_binding_allowed": False}
        if state in {"retired", "recovery_ready"}:
            return {**result, "recovery_state": "not_needed", "next_action": "acquire",
                    "new_binding_allowed": True}
        if not record or state == "closed":
            return {**result, "recovery_state": "not_needed",
                    "next_action": "none" if record and record.get("terminal") else "acquire",
                    "new_binding_allowed": not bool(record and record.get("terminal"))}
        if (record.get("epoch") != self.epoch or self.orphaned
                or (self.state.get("controller") and not self._resumable())):
            return {**result, "recovery_state": "owner_reconciliation_required", "next_action": "preserve_windows_and_request_scoped_owner_decision",
                    "reason": "native_generation_lost", "automatic_recovery_exhausted": True}
        if state == "create_failed":
            return {**result, "recovery_state": "engineering_repair_required", "next_action": "route_to_existing_browser_repair",
                    "reason": "native_create_rejected_without_effect", "outcome": "not_started", "automatic_recovery_exhausted": True}
        if state == "creating":
            if (reconcile and not record.get("context") and self.browser is not None
                    and getattr(self.browser, "pending", None) is not None):
                try:
                    if record.get("receipt_wait_exhausted"):
                        self.browser.drain_pending(timeout=0)
                    else:
                        self.browser.drain_pending()
                except TimeoutError:
                    # Stop waiting, not custody: this socket owns the only
                    # correlated receipt. Later explicit recovery may inspect
                    # already-queued frames but never restart the wait or create.
                    record["receipt_wait_exhausted"] = True
                    self._save()
                    return {**result, "recovery_state": "engineering_repair_required", "next_action": "route_to_existing_browser_repair",
                            "reason": "correlated_reply_wait_exhausted", "outcome": "uncertain", "automatic_recovery_exhausted": True}
                except Exception:
                    return {**result, "recovery_state": "engineering_repair_required", "next_action": "route_to_existing_browser_repair",
                            "reason": "creation_receipt_unavailable", "outcome": "uncertain", "automatic_recovery_exhausted": True}
            if not record.get("context"):
                return {**result, "recovery_state": "engineering_repair_required", "next_action": "route_to_existing_browser_repair",
                        "reason": "creation_reply_not_retained", "outcome": "uncertain", "automatic_recovery_exhausted": True}
            if not reconcile:
                return {**result, "recovery_state": "reconcile_available", "next_action": "recover"}
            try:
                self._finish_creation(record)
            except ControlError:
                return {**result, "recovery_state": "engineering_repair_required", "next_action": "route_to_existing_browser_repair",
                        "reason": "retained_creation_not_verified", "outcome": "uncertain", "automatic_recovery_exhausted": True}
            result["scope_state"] = record["state"]
        if record["state"] == "open":
            if reconcile:
                self._resolve(record)
            return {**result, "recovery_state": "verified" if reconcile else "not_needed", "next_action": "read_back_before_input"}
        return {**result, "recovery_state": "engineering_repair_required", "next_action": "route_to_existing_browser_repair",
                "reason": "terminal_close_pending", "automatic_recovery_exhausted": True}

    def lifecycle(self, payload):
        scope = valid_scope(payload.get("scope"))
        event = payload.get("terminal_event_id")
        status = payload.get("terminal_status")
        if scope == "owner" or payload.get("action") != "close" or type(event) is not int or event <= 0 or status not in TERMINAL:
            raise ValueError("exact terminal window close required; owner window cannot close")
        with self.lock:
            record = self.state["windows"].get(scope)
            receipt = {"status": "ok", "action": "close", "scope": scope,
                       "terminal_event_id": event, "terminal_status": status}
            terminal = {"event": event, "status": status}
            if record and record.get("terminal") and record["terminal"] != terminal:
                raise RuntimeError("terminal event conflicts with retained exact scope receipt")
            if record is None:
                # No browser operation has ever reserved this exact scope.
                self.state["windows"][scope] = {"state": "closed", "terminal": terminal}
                self._save()
                return {**receipt, "already_closed": True}
            if record["state"] == "closed":
                if not record.get("terminal") and record.get("close_reason") in {"release", "lease_expired"}:
                    record["terminal"] = terminal
                    self._save()
                if record.get("terminal") != terminal:
                    raise RuntimeError("closed scope lacks the exact terminal receipt")
                return {**receipt, "already_closed": True}
            if record.get("state") in {"retired", "recovery_ready"}:
                # Retain terminal fencing without claiming the unknown old
                # native window was closed. The outbox stays unacknowledged.
                record.update(state="retired", terminal=terminal)
                self._save()
                raise RuntimeError("retired native window preserved; terminal scope fenced")
            record["terminal"] = terminal
            self._save()
            return {**receipt, **self._close_owned(record)}

    def _close_owned(self, record):
        """Close is idempotent, unlike UI input. Re-prove identity before retry.

        No retries of creation, navigation or input are admitted here. A native
        generation change, moved context or foreign tab still fences cleanup.
        """
        if record.get("owner") or record.get("epoch") != self.epoch or self.orphaned:
            raise RuntimeError("exact current task generation required for cleanup")
        if record.get("state") == "create_failed":
            record["state"] = "closed"
            self._save()
            return {"already_closed": True}
        if record.get("state") == "creating":
            self._finish_creation(record)
        if record.get("state") not in {"open", "closing"}:
            raise RuntimeError("exact task binding required for cleanup")
        tree = self._tree()
        owned = self._owned_contexts(record, tree)
        present = [c for c in tree if c.get("context") in owned]
        if not present:
            record["state"] = "closed"
            self._save()
            return {"already_closed": True}
        attempts = record.setdefault("close_attempts_by_context", {})
        record["state"] = "closing"
        self._save()
        # Children first. Re-read before each exact idempotent close; never
        # replay input. A raced new popup prevents the final acknowledgement.
        for context in reversed(present):
            current = self._tree()
            owned = self._owned_contexts(record, current)
            cid = context["context"]
            if not any(c.get("context") == cid for c in current):
                continue
            if attempts.get(cid, 0) >= 3:
                raise RuntimeError("bounded exact close attempts exhausted; operator recovery required")
            attempts[cid] = attempts.get(cid, 0) + 1
            self._save()
            self._call("browsingContext.close", {"context": cid, "promptUnload": False})
        remaining = self._tree()
        owned = self._owned_contexts(record, remaining)
        if any(c.get("context") in owned for c in remaining):
            raise RuntimeError("owned contexts remain; no closure acknowledgement")
        record["state"] = "closed"
        self._save()
        return {"closed": True}

    def _owned_contexts(self, record, tree):
        """Native originalOpener lineage only, never window/tree subtraction.

        getTree carries immutable originalOpener even after navigation or an
        observer restart. Persist observed descendants before closing ancestors.
        Foreign tabs and moved known contexts still refuse the entire close.
        """
        owned = dict(record.get("owned_contexts", {record["context"]: record["window"]}))
        other = {cid for r in self.state["windows"].values() if r is not record
                 for cid in ({r.get("context")} | set(r.get("owned_contexts", {}))) if cid}
        other_windows = {window for r in self.state["windows"].values() if r is not record
                         for window in ({r.get("window")} | set(r.get("owned_contexts", {}).values())) if window}
        changed = True
        while changed:
            changed = False
            for context in tree:
                cid, window = context.get("context"), context.get("clientWindow")
                if cid not in owned and context.get("originalOpener") in owned:
                    if not isinstance(cid, str) or not window or cid in other or window in other_windows or len(owned) >= 24:
                        raise RuntimeError("ambiguous or excessive native descendant ownership")
                    owned[cid] = window
                    changed = True
        windows = set(owned.values())
        for context in tree:
            cid, window = context.get("context"), context.get("clientWindow")
            if ((cid in owned and owned[cid] != window)
                    or (window in windows and cid not in owned) or cid in other and cid in owned):
                raise RuntimeError("unproven or moved contexts preserved during cleanup")
        if record.get("owned_contexts") != owned:
            record["owned_contexts"] = owned
            self._save()
        return owned

    @staticmethod
    def _lease_seconds(value):
        if type(value) is not int or not 60 <= value <= 86400:
            raise ValueError("explicit lease must be an integer between 60 and 86400 seconds")
        return value

    def cleanup_pending(self):
        with self.operation():
            self._expire_downloads()
            now = time.time()
            return any(scope != "owner" and r.get("state") not in {"closed", "retired", "recovery_ready"}
                       and r.get("cleanup_failures", 0) < 3 and r.get("cleanup_next_at", 0) <= now
                       and (r.get("terminal") or r.get("close_reason")
                            or type(r.get("lease_expires_at")) in {int, float} and r["lease_expires_at"] <= now)
                       for scope, r in self.state["windows"].items())

    def sweep(self):
        """Existing controller owns periodic cleanup, independently of workers.

        Only explicit ephemeral leases and retained close intents are eligible.
        Legacy active bindings have no inferred deadline. Owner never expires.
        The journal preserves exhausted/unknown failures for operator recovery.
        """
        with self.operation():
            now = time.time()
            results = []
            for scope, record in self.state["windows"].items():
                if scope == "owner" or record.get("state") in {"closed", "retired", "recovery_ready"}:
                    continue
                expiry = record.get("lease_expires_at")
                if not (record.get("terminal") or record.get("close_reason")
                        or type(expiry) in {int, float} and expiry <= now):
                    continue
                if record.get("cleanup_next_at", 0) > now or record.get("cleanup_failures", 0) >= 3:
                    continue
                record.setdefault("close_reason", "terminal" if record.get("terminal") else "lease_expired")
                record["cleanup_next_at"] = now + 10
                self._save()
                try:
                    self._close_owned(record)
                    results.append({"scope": scope, "closed": True})
                except Exception:
                    # No page data/native exception strings in diagnostics.
                    record["cleanup_error"] = "exact_cleanup_unverified"
                    record["cleanup_failures"] = record.get("cleanup_failures", 0) + 1
                    self._save()
                    results.append({"scope": scope, "closed": False})
                if len(results) >= 4:
                    break
            return results

    def _evaluate(self, context, expression, *, read_only=False):
        import secure_browser_bidi as observation
        reply = self._call("script.evaluate", {"expression": expression, "target": {"context": context}, "awaitPromise": True})
        if reply.get("type") == "exception":
            if read_only:
                raise ControlError("FIREFOX_OBSERVATION_UNAVAILABLE", "bounded page observation unavailable; no input started")
            raise RuntimeError("bounded page observation unavailable")
        return observation.legacy.CdpSession._bidi_value(reply.get("result") or {})

    def _function(self, context, declaration, arguments, *, preflight=False):
        reply = self._call("script.callFunction", {"functionDeclaration": declaration, "target": {"context": context},
                           "awaitPromise": True, "arguments": arguments, "resultOwnership": "none"})
        if reply.get("type") == "exception":
            if preflight:
                raise ControlError("FIREFOX_TARGET_UNAVAILABLE", "target must be uniquely rendered, available and unobstructed; no input started")
            raise RuntimeError("window target unavailable or protected")
        return reply.get("result") or {}

    def _shot(self, context):
        return self._call("browsingContext.captureScreenshot", {"context": context, "origin": "viewport"})["data"]

    def _pointer(self, context, x, y):
        if not all(type(n) in {int, float} and 0 <= n <= 16384 for n in (x, y)):
            raise ValueError("invalid viewport coordinate")
        self._call("input.performActions", {"context": context, "actions": [{"type": "pointer", "id": "window-pointer", "parameters": {"pointerType": "mouse"},
                    "actions": [{"type": "pointerMove", "x": int(x), "y": int(y), "origin": "viewport"},
                                {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]}]})

    def _keys(self, context, text):
        self._call("input.performActions", {"context": context, "actions": [{"type": "key", "id": "window-keyboard",
                    "actions": [action for character in text for action in ({"type": "keyDown", "value": character}, {"type": "keyUp", "value": character})]}]})

    def _text_character(self, context, character):
        if character == "\n":
            # Public multiline text is not a Send action. Use the ordinary
            # multiline gesture, never an unmodified Enter or a Tab focus move.
            self._call("input.performActions", {"context": context, "actions": [{"type": "key", "id": "window-keyboard", "actions": [
                {"type": "keyDown", "value": "\ue008"}, {"type": "keyDown", "value": "\ue007"},
                {"type": "keyUp", "value": "\ue007"}, {"type": "keyUp", "value": "\ue008"}]}]})
        else:
            self._keys(context, character)

    def _expire_downloads(self):
        self.downloads = {k: t for k, t in self.downloads.items() if t.expires > time.monotonic()}

    def _download_event(self, event):
        if event.get("method") in {"browsingContext.downloadWillBegin", "browsingContext.downloadEnd"}:
            for transfer in self.downloads.values():
                transfer.event(event["method"], event["params"])

    def _witness(self, transfer, element=None):
        args = [{"type": "string", "value": transfer.token}]
        if element:
            args.insert(0, element)
        reply = self._call("script.callFunction", {"functionDeclaration": ARM if element else WITNESS,
                           "target": {"context": transfer.binding[-1], "sandbox": "nest-native-download"},
                           "awaitPromise": False, "arguments": args})
        return reply.get("result", {}).get("value")

    def _trace(self, transfer, element=None):
        args = [{"type": "string", "value": transfer.trace}]
        if element:
            args.insert(0, element)
        reply = self._call("script.callFunction", {
            "functionDeclaration": TRACE if element else "key => window[key]?.()",
            "target": {"context": transfer.binding[-1]}, "awaitPromise": False, "arguments": args})
        return reply.get("result", {}).get("value")

    def _arm_download(self, payload, record, element):
        if len(self.downloads) >= 8 or any(t.binding[-1] == record["context"] and not t.ready for t in self.downloads.values()):
            raise ControlError("FIREFOX_BUSY", "download observation occupied; collect the existing key or wait for expiry")
        if self.browser is None:
            raise interrupted()
        if not getattr(self.browser, "download_event", None):
            self._call("session.subscribe", {"events": ["browsingContext.downloadWillBegin", "browsingContext.downloadEnd"]})
            self.browser.download_event = self._download_event
        transfer = Transfer(payload["scope"], record, self.browser)
        if self._witness(transfer, element) is not True:
            raise ControlError("FIREFOX_DOWNLOAD_UNSUPPORTED", "select a visible enabled button or link; no click sent")
        if self._trace(transfer, element) is not True:
            raise ControlError("FIREFOX_DOWNLOAD_UNSUPPORTED", "cannot trace this control; no click sent")
        return transfer

    def _native_download(self, payload, record):
        key = payload.get("action_key")
        if not isinstance(key, str) or not key.strip() or len(key) > 200:
            raise ControlError("FIREFOX_TARGET_UNAVAILABLE", "native and collect require a stable action_key")
        self._expire_downloads()
        if payload["mode"] == "native":
            if not payload.get("selector"):
                raise ControlError("FIREFOX_TARGET_UNAVAILABLE", "native requires one visible control selector")
            self._input("click", payload, record, {}, download=True)
        elif payload["mode"] != "collect" or set(payload) - {"action_key", "scope", "mode"}:
            raise ControlError("FIREFOX_DOWNLOAD_UNSUPPORTED", "use link, native with selector, or collect with action_key only")
        t = self.downloads.get(key)
        if (not t or t.binding != (payload["scope"], self.epoch, record["window"], record["context"]) or
                t.observer is not self.browser or self.state["actions"].get(key, {}).get("state") != "delivered"):
            raise interrupted()
        if not t.ready:
            click = self._witness(t)
            if t.error:
                raise t.error
            if (type(click) is not int or click < 0 or time.monotonic() >= t.expires or
                    (t.identity and (type(t.started) is not int or not click <= t.started <= click + 5000))):
                t.error = interrupted()
                raise t.error
            # Drain the entire start interval, not just the first completion.
            if not t.identity and time.monotonic() - t.armed >= 6:
                t.error = ControlError("FIREFOX_DOWNLOAD_UNSUPPORTED", "click delivered but no native download started within 5 seconds; do not re-click", "uncertain")
                raise t.error
            if t.raw is None or time.monotonic() - t.armed < 6 or time.monotonic() - t.finished < .5:
                return {"status": "pending", "message": "collect with the same action_key within 60 seconds; do not click again"}
            url = self._trace(t)
            if t.error:
                raise t.error
            if not isinstance(url, str) or not url or hashlib.sha256(url.encode()).digest() != t.destination:
                t.error = ControlError("FIREFOX_DOWNLOAD_AMBIGUOUS", "cannot attribute transfer to click; no file returned; do not re-click", "uncertain")
                raise t.error
            t.ready = True
        return {"status": "ok", "filename": t.filename, "data": base64.b64encode(t.raw).decode(),
                "size_bytes": len(t.raw), "sha256": hashlib.sha256(t.raw).hexdigest()}

    def dispatch(self, command, payload):
        scope = valid_scope(payload.get("scope"))
        with self.lock:
            self._continue_after_browser_exit()
            if command == "tabs" and payload.get("action") == "release":
                if scope == "owner":
                    raise ValueError("owner window cannot be released by a task")
                record = self.state["windows"].get(scope)
                if not record or record.get("state") == "closed":
                    return {"status": "ok", "action": "release", "scope": scope, "already_closed": True}
                record["close_reason"] = "release"
                self._save()
                return {"status": "ok", "action": "release", "scope": scope, **self._close_owned(record)}
            if command in {"status", "diagnostics"} or (command == "tabs" and payload.get("action", "status") in {"status", "recover"}):
                # Observation must not create a window (or orphan a scope).
                recovery = self.recovery(scope, reconcile=command == "tabs" and payload.get("action") == "recover")
                available = recovery.get("reason") not in {
                    "native_generation_lost", "creation_reply_not_retained", "creation_receipt_unavailable", "correlated_reply_wait_exhausted"}
                if available:
                    self._tree()
                return {"status": "ok", "scope": scope, "protocol": "firefox-windows-v3",
                        "launch_protocol": "firefox-windows-v3", "bidi_available": available,
                        "native_element_available": available,
                        "browser_generation": self.epoch,
                        "window_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                        "scope_state": self.state["windows"].get(scope, {}).get("state", "unallocated"),
                        "session_contract": "one bridge-owned classic session; serialized commands; reconnect observer only",
                        "recovery": recovery}
            action = payload.get("action", "status") if command == "tabs" else None
            if command == "tabs" and action not in {"status", "acquire", "keep_open", "release", "recover"}:
                raise ValueError("unsupported task window lifecycle action")
            lease = payload.get("lease_seconds")
            if lease is not None:
                self._lease_seconds(lease)
            if command == "download" and payload.get("mode", "link") != "link":
                record = self.state["windows"].get(scope)
                if not record or record.get("terminal") or record.get("close_reason") or record.get("state") != "open":
                    raise interrupted()
                self._resolve(record)
                if record.get("lease_expires_at", float("inf")) <= time.time():
                    raise interrupted()
                return self._native_download(payload, record)
            record = self.acquire(scope)
            context = self._resolve(record)
            if scope != "owner":
                deadline = time.time() + (lease if lease is not None else 1800)
                record["lease_expires_at"] = deadline if lease is not None else max(deadline, record.get("lease_expires_at", 0))
                self._save()
            cid = context["context"]
            common = {"status": "ok", "scope": scope, "protocol": "firefox-windows-v3", "browser_generation": self.epoch,
                      "window_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                      "owner_window_url": "/_nest/bridge/window/#" + record["viewer"], "tab_count": 1,
                      "observation_boundary": "bound native Firefox window viewport; no global desktop capture or focus"}
            if command == "tabs":
                return {**common, "retained": True, "lease_expires_at": record.get("lease_expires_at"),
                        "lifecycle": "bounded ephemeral task lease; exact terminal cleanup"}
            if command == "download":
                selector = payload.get("selector")
                if not isinstance(selector, str) or not 1 <= len(selector) <= 512:
                    raise ValueError("bounded download link selector required")
                from secure_browser_local_bidi import CdpSession
                result = CdpSession._bidi_value(self._function(cid, DOWNLOAD, [{"type": "string", "value": selector}], preflight=True))
                raw = base64.b64decode(result["data"], validate=True)
                if len(raw) > 1048576:
                    raise ValueError("download exceeds 1 MiB")
                return {**common, **result, "size_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            if command == "navigate":
                url = payload.get("url", "")
                parsed = urlsplit(url)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                    raise ValueError("navigation requires a credential-free HTTP(S) URL")
                self._call("browsingContext.navigate", {"context": cid, "url": url, "wait": "complete"})
                self._resolve(record)
                return {**common, "readback": self._summary(cid)}
            if command == "screenshot":
                data = self._shot(cid)
                self._resolve(record)
                return {**common, "png_base64": data, "capture_mode": "bound native window viewport", "full_page": False}
            if command in {"snapshot", "wait", "query"}:
                if command == "query":
                    try:
                        result = self._query(cid, payload.get("expression", ""), payload.get("cursor"))
                    except ValueError:
                        raise ControlError("FIREFOX_OBSERVATION_UNAVAILABLE", "invalid or unavailable bounded read; no input started") from None
                    self._resolve(record)
                    return {**common, **result}
                snapshot = self._snapshot(cid)
                if command == "wait":
                    budget = payload.get("max_wait_seconds", 6)
                    if type(budget) not in {int, float} or not 0 <= budget <= 15:
                        raise ValueError("wait budget must be between zero and fifteen seconds")
                    deadline = time.monotonic() + budget
                    stable = False
                    while time.monotonic() < deadline:
                        time.sleep(min(.25, max(0, deadline - time.monotonic())))
                        current = self._snapshot(cid)
                        if current == snapshot:
                            stable = True
                            break
                        snapshot = current
                    snapshot.update(stable=stable, stability_boundary="unchanged bounded DOM observation, not application completion")
                self._resolve(record)
                return {**common, **snapshot, "tabs": [{"selected": True, "name": snapshot["title"], "locator": "window:" + self.epoch}]}
            if command == "checkout_readback":
                # Reuse the existing pure sanitized readback parser. Never use
                # its global OS observation/input functions in window mode.
                spec = importlib.util.spec_from_file_location("window_readback", Path(__file__).with_name("firefox-ui-bridge.py"))
                ui = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(ui)
                snapshot = self._snapshot(cid)
                result = ui._commerce_readback(snapshot, payload)
                self._resolve(record)
                return {**result, **common, "source": "filtered native DOM viewport readback"}
            if command == "scroll":
                amount = payload.get("amount", 1)
                if type(amount) not in {int, float} or not 0 < amount <= 10 or payload.get("direction", "down") not in {"up", "down"}:
                    raise ValueError("bounded vertical scroll required")
                return {**common, "scroll": self._scroll(cid, payload.get("direction", "down"), amount, record)}
            if command in {"click", "type", "selector_action"}:
                return self._input(command, payload, record, common)
            raise ValueError("unsupported window operation; no legacy global-input fallback")

    def _scroll(self, cid, direction, amount, record):
        from secure_browser_local_bidi import CdpSession
        # Observe hit-testing in the actual viewport. Each sample belongs to its
        # innermost scroll container; never send a blind wheel to fixed chrome,
        # and never mutate scrollTop through script or retry native input.
        selected = self._function(cid, """() => {
          const root=document.scrollingElement, candidates=[];
          for(const fy of [.5,.8,.2,.95,.05])for(const fx of [.5,.8,.2,.95,.05]){
            const x=Math.floor(innerWidth*fx), y=Math.floor(innerHeight*fy);
            let e=document.elementFromPoint(x,y);
            for(;e;e=e.parentElement){
              const s=getComputedStyle(e), r=e.getBoundingClientRect();
              const allowed=e===root ? !['hidden','clip'].includes(s.overflowY) : ['auto','scroll'].includes(s.overflowY);
              if(allowed&&e.scrollHeight>e.clientHeight+1&&e.clientHeight>0){
                const area=e===root ? innerWidth*innerHeight : Math.max(0,Math.min(innerWidth,r.right)-Math.max(0,r.left))*Math.max(0,Math.min(innerHeight,r.bottom)-Math.max(0,r.top));
                candidates.push({node:e,x,y,top:e.scrollTop,max:e.scrollHeight-e.clientHeight,area,kind:e===root?'root':'nested'});break;
              }
            }
          }
          candidates.sort((a,b)=>b.area-a.area);return candidates[0]||null;
        }""", [], preflight=True)
        details = CdpSession._bidi_value(selected)
        if not isinstance(details, dict):
            return {"outcome": "no_movement", "reason": "no_visible_scroll_container", "input_sent": False}
        values = dict(selected.get("value", []))
        node = values.get("node", {})
        if not node.get("sharedId"):
            raise ControlError("FIREFOX_OBSERVATION_UNAVAILABLE", "scroll target identity unavailable; no input started")
        before = details["top"]
        boundary = before <= 0 if direction == "up" else before >= details["max"] - 1
        common = {"target": details["kind"], "before": before, "maximum": details["max"]}
        if boundary:
            return {**common, "outcome": "at_boundary", "after": before, "input_sent": False}
        self._resolve(record)
        self._call("input.performActions", {"context": cid, "actions": [{"type": "wheel", "id": "window-wheel", "actions": [{
            "type": "scroll", "x": details["x"], "y": details["y"], "deltaX": 0,
            "deltaY": max(1, int(min(500, details.get("max", 500)) * amount)) * (-1 if direction == "up" else 1), "duration": 100}]}]})
        deadline = time.monotonic() + 1
        while True:
            current = CdpSession._bidi_value(self._function(cid,
                "(e)=>({connected:e.isConnected,top:e.scrollTop,max:e.scrollHeight-e.clientHeight})", [{"sharedId": node["sharedId"]}]))
            if not current.get("connected"):
                raise ControlError("FIREFOX_OBSERVATION_UNAVAILABLE", "scroll target changed after wheel input; observe before further input", "uncertain")
            if current["top"] != before or time.monotonic() >= deadline:
                break
            time.sleep(.05)
        self._resolve(record)
        return {**common, "outcome": "moved" if current["top"] != before else "no_movement", "after": current["top"], "input_sent": True,
                "confirmation_boundary": "same-container native geometry; not application completion"}

    def _query(self, cid, expression, cursor=None):
        import secure_browser_bidi as observation
        if not isinstance(expression, str) or not 0 < len(expression) <= observation.MAX_EXPRESSION_CHARS:
            raise ValueError("bounded direct read expression required")
        script = observation._read_script(expression)
        text_read = bool(observation.TEXT_EXPRESSION.fullmatch(expression))
        if cursor is not None and not text_read:
            raise ValueError("cursor requires document.readText")
        raw = self._evaluate(cid, script, read_only=True)
        if text_read:
            if not isinstance(raw, dict) or not isinstance(raw.get("text"), str) or len(raw["text"]) > observation.MAX_TEXT_CHARS:
                raise ValueError("bounded text observation unavailable")
            # Redact before paging so a value cannot escape across boundaries.
            text = observation.PRIVATE_VALUE.sub("<redacted>", raw["text"])
            text = observation.POTENTIAL_CODE.sub("<redacted>", observation.VERIFICATION_VALUE.sub(r"\1<redacted>", text))
            revision = hashlib.sha256(json.dumps([self.epoch, cid, expression, raw.get("epoch"), raw.get("url"), text], sort_keys=True).encode()).hexdigest()
            offset = 0
            if cursor is not None:
                if (not isinstance(cursor, dict) or set(cursor) != {"revision", "offset"} or cursor.get("revision") != revision
                        or type(cursor.get("offset")) is not int or not 0 < cursor["offset"] < len(text)):
                    raise ControlError("FIREFOX_TEXT_CURSOR_STALE", "text changed or cursor invalid; restart document.readText from its first page without a cursor; no input started")
                offset = cursor["offset"]
            end = min(len(text), offset + observation.TEXT_PAGE_CHARS)
            return {"value": {"text": text[offset:end], "total": raw.get("total"), "offset": offset, "totalChars": len(text)},
                    "revision": revision, "complete": end == len(text), "truncated": end < len(text),
                    "redacted": bool(raw.get("redacted")) or text != raw["text"],
                    "nextCursor": None if end == len(text) else {"revision": revision, "offset": end}}
        value = observation._safe_result(raw)
        return {"value": value, "truncated": bool(isinstance(raw, dict) and (
                raw.get("nextOffset") is not None if "nextOffset" in raw else
                isinstance(raw.get("total"), int) and raw["total"] > len(raw.get("values", []))))}

    def _snapshot(self, cid):
        result = self._query(cid, "document.domSnapshot")
        value = result["value"]
        nodes = []
        for row in value.get("nodes", []) if isinstance(value, dict) else []:
            if not row.get("visible"):
                continue
            control = row.get("control") or {}
            nodes.append({**row, "name": row.get("label") or row.get("text") or "",
                          "role": row.get("role") or ("entry" if control else row.get("tag")),
                          "value": control.get("value"), "states": ["showing"] + (["checked"] if control.get("checked") else [])})
        return {**self._summary(cid), "nodes": nodes, "value": value, "truncated": result["truncated"]}

    def _summary(self, cid):
        import secure_browser_bidi as observation
        # Export only origin/path, never URL query, fragment or credentials.
        raw = self._evaluate(cid, "({title:document.title,url:location.origin+location.pathname})")
        return observation._safe_result(raw)

    def _input(self, command, payload, record, common, *, download=False):
        operation = payload.get("operation") if command == "selector_action" else command
        key = payload.get("action_key")
        if operation not in {"click", "type"} or not isinstance(key, str) or not 1 <= len(key) <= 200:
            raise ValueError("window input requires a stable action key")
        if key in self.legacy_keys:
            raise RuntimeError("action key belongs to preserved legacy journal; no replay in a new window")
        if payload.get("expected_generation") not in {None, self.epoch}:
            raise RuntimeError("stale window generation")
        cid = record["context"]
        if payload.get("expected_url") not in {None, self._summary(cid)["url"]}:
            raise RuntimeError("window URL changed before input")
        digest = hashlib.sha256(json.dumps({"operation": operation, "payload": {
            k: v for k, v in payload.items() if k not in {"expected_tab", "expected_url", "expected_generation"}}}, sort_keys=True).encode()).hexdigest()
        prior = self.state["actions"].get(key)
        if prior:
            if prior.get("digest") != digest or prior.get("scope") != payload["scope"]:
                raise ValueError("action key already bound to a different input")
            verified = prior["state"] == "delivered"
            return {**common, "status": "already_readback_confirmed" if verified and operation == "type" else "already_delivered" if verified else "delivery_uncertain",
                    "action_key": key, "delivery": {"input_sent": False, "state": prior["state"], "replay_blocked": True,
                    "dom_value_confirmed": verified if operation == "type" else None, "visible_value_confirmed": None}}
        selector = payload.get("selector")
        coordinate = payload.get("coordinate")
        # Public schemas publish [x, y]. Keep the original payload/digest and
        # historical object form for existing callers; normalize only locally.
        if isinstance(coordinate, list) and len(coordinate) == 2:
            coordinate = dict(zip(("x", "y"), coordinate))
        if payload.get("locator") or (not selector and not isinstance(coordinate, dict)):
            raise ControlError("FIREFOX_TARGET_UNAVAILABLE", "use a CSS selector or viewport coordinate in the bound window; no input started")
        if coordinate is not None and (not isinstance(coordinate, dict) or set(coordinate) != {"x", "y"} or any(
                type(coordinate[k]) not in {int, float} or not 0 <= coordinate[k] <= 16384 for k in ("x", "y"))):
            raise ControlError("FIREFOX_TARGET_UNAVAILABLE", "invalid viewport coordinate; no input started")
        if selector and (not isinstance(selector, str) or len(selector) > 512):
            raise ValueError("bounded CSS selector required")
        from secure_browser_local_bidi import CdpSession
        coord = coordinate or {}
        args = [{"type": "string", "value": selector} if selector else {"type": "null"},
                {"type": "number", "value": coord.get("x", 0)}, {"type": "number", "value": coord.get("y", 0)}]
        target = self._function(cid, ELEMENT, args, preflight=True)
        values = {k: v for k, v in target.get("value", [])}
        node = values.get("node", {})
        if not node.get("sharedId"):
            raise ControlError("FIREFOX_TARGET_UNAVAILABLE", "native element identity unavailable; no input started")
        element = {"sharedId": node["sharedId"]}
        details = CdpSession._bidi_value(target)
        if details.get("protected"):
            raise ValueError("protected field requires owner interaction through the window URL")
        text = payload.get("text", "")
        mode = "insert" if download else payload.get("mode", "insert")
        if mode not in {"insert", "replace"} or (operation == "type" and (not isinstance(text, str) or not 1 <= len(text) <= 4096 or not details.get("editable"))):
            raise ValueError("bounded public editable text and valid mode required")
        if operation == "type" and any((ord(c) < 32 and c != "\n") or 0xe000 <= ord(c) <= 0xf8ff for c in text):
            raise ValueError("control characters and native special keys cannot be passed as public text")
        if operation == "type" and "\n" in text and not details.get("multiline"):
            raise ValueError("multiline public text requires a multiline editable target")
        focused = CdpSession._bidi_value(self._function(cid, FIELD, [element], preflight=True)) if operation == "type" else {}
        self._resolve(record)
        if download:
            transfer = self._arm_download(payload, record, element)
            # Subscription and witness installation can take time. Recheck the
            # exact node, visibility, hit point and binding before journaling.
            again = self._function(cid, ELEMENT, args, preflight=True)
            repeated = CdpSession._bidi_value(again)
            if (dict(again.get("value", [])).get("node", {}).get("sharedId") != element["sharedId"] or
                    repeated.get("protected") or any(repeated.get(k) != details[k] for k in ("x", "y"))):
                raise ControlError("FIREFOX_TARGET_UNAVAILABLE", "download target changed; no click sent")
            if self._resolve(record)["context"] != cid:
                raise interrupted()
            self.downloads[key] = transfer
        self.state["actions"][key] = {"scope": payload["scope"], "digest": digest, "state": "started"}
        self._save()
        # A click in an already active textarea moves its caret/selection.
        # Ordinary continued entry must preserve it, not insert at the center.
        if not focused.get("active"):
            self._pointer(cid, details["x"], details["y"])
        confirmed = operation == "click"
        if operation == "type":
            before = CdpSession._bidi_value(self._function(cid, FIELD, [element]))
            expected = None
            if before.get("active") and isinstance(before.get("value"), str):
                start, end = before.get("start"), before.get("end")
                if mode == "replace":
                    expected = text
                elif type(start) is int and type(end) is int and all(ord(c) <= 0xffff for c in before["value"]):
                    expected = before["value"][:start] + text + before["value"][end:]
            if not before.get("active"):
                raise RuntimeError("target did not become active inside its own window; no typing delivered")
            if mode == "replace":
                self._call("input.performActions", {"context": cid, "actions": [{"type": "key", "id": "window-keyboard", "actions": [
                    {"type": "keyDown", "value": "\ue009"}, {"type": "keyDown", "value": "a"},
                    {"type": "keyUp", "value": "a"}, {"type": "keyUp", "value": "\ue009"}]}]})
            for character in text:
                self._text_character(cid, character)
                self._evaluate(cid, "new Promise(resolve=>setTimeout(()=>resolve(true),100))")
            after = CdpSession._bidi_value(self._function(cid, FIELD, [element]))
            confirmed = expected is not None and after.get("value") == expected and after.get("active") and after.get("visible")
        self._resolve(record)
        self.state["actions"][key]["state"] = "delivered" if confirmed else "uncertain"
        self._save()
        if download:
            return
        return {**common, "status": "input_readback_confirmed" if confirmed and operation == "type" else "delivered" if confirmed else "delivery_uncertain",
                "action_key": key, "delivery": {"input_sent": True, "state": "delivered" if confirmed else "uncertain",
                "dom_value_confirmed": bool(confirmed) if operation == "type" else None, "visible_value_confirmed": None,
                "confirmation_boundary": "native element value, active state and geometry; screenshot text not independently matched"},
                "readback": self._summary(cid)}

    def viewer_scope(self, capability):
        # Capabilities are not scope selectors and are never exported in logs.
        with self.lock:
            matches = [scope for scope, record in self.state["windows"].items()
                       if record.get("state") == "open" and secrets.compare_digest(record.get("viewer", ""), capability)]
            if len(matches) != 1:
                raise ValueError("window viewer unavailable")
            self._resolve(self.state["windows"][matches[0]])
            return matches[0]

    def owner_input(self, capability, payload):
        # Separate owner-facing UI path, not an agent secret typing/export API.
        with self.lock:
            scope = self.viewer_scope(capability)
            record = self.state["windows"][scope]
            context = record["context"]
            if payload.get("kind") == "pointer" and set(payload) == {"kind", "x", "y"}:
                self._pointer(context, payload["x"], payload["y"])
            elif payload.get("kind") == "scroll" and set(payload) == {"kind", "x", "y", "deltaX", "deltaY"}:
                if any(type(payload[k]) is not int or not 0 <= payload[k] <= 8192 for k in ["x", "y"]):
                    raise ValueError("bounded owner viewport coordinates required")
                if any(type(payload[k]) is not int or not -2000 <= payload[k] <= 2000 for k in ["deltaX", "deltaY"]):
                    raise ValueError("bounded owner scroll required")
                self._call("input.performActions", {"context": context, "actions": [{"type": "wheel", "id": "window-wheel", "actions": [{
                    "type": "scroll", "x": payload["x"], "y": payload["y"], "deltaX": payload["deltaX"], "deltaY": payload["deltaY"], "duration": 100}]}]})
            elif payload.get("kind") == "key" and set(payload) == {"kind", "key"}:
                key = payload["key"]
                special = {"Enter": "\ue007", "Backspace": "\ue003", "Tab": "\ue004", "Escape": "\ue00c", "ArrowLeft": "\ue012", "ArrowRight": "\ue014", "ArrowUp": "\ue013", "ArrowDown": "\ue015", "Delete": "\ue017"}
                if not isinstance(key, str) or (len(key) != 1 and key not in special):
                    raise ValueError("unsupported owner key")
                self._keys(context, special.get(key, key))
            else:
                raise ValueError("unsupported owner window input")
            self._resolve(record)
            return {"status": "ok"}
