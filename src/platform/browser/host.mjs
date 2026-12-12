// One host per Emscripten module. Everything above the canvas (navigation,
// source viewer, etc.) remains outside the framework's input and frame loop.
const keys = [
  "", "Tab", "Enter", " ", "ArrowLeft", "ArrowRight", "Home", "End", "Backspace",
  "Delete", "Escape", "a", "c", "x", "v", "z", "y", "ArrowUp", "ArrowDown",
  "PageUp", "PageDown", "k"
];

function modifiers(event) {
  return Number(event.shiftKey) | (event.ctrlKey << 1) | (event.altKey << 2) | (event.metaKey << 3);
}

// Font installation and UTF-8 ownership are shared with the build-time first frame.
export class ModuleHost {
  constructor(module) {
    this.module = module;
    this.module.rynHost = this;
  }

  installFonts(fonts) {
    if (fonts.length > 4) throw new Error("Expected at most two primary/fallback pairs");
    this.uploadFonts(0, fonts);
  }

  addFallbacks(fonts) {
    if (fonts.length !== 2) throw new Error("Expected regular and semibold fallback faces");
    this.uploadFonts(4, fonts);
    if (!this.module._ryn_enable_fallbacks()) throw new Error("Could not enable fallback faces");
  }

  uploadFonts(first, fonts) {
    for (const [slot, bytes] of fonts.entries()) {
      const ptr = this.module._ryn_font(first + slot, bytes.byteLength);
      if (!ptr) throw new Error("Invalid font resource");
      this.module.HEAPU8.set(new Uint8Array(bytes), ptr);
    }
  }

  withString(text, operation) {
    if (text.includes("\0") || text.length > 1024 * 1024) return;
    const ptr = this.module.stringToNewUTF8(text);
    try {
      operation(ptr);
    } finally {
      this.module._free(ptr);
    }
  }
}

export class BrowserHost extends ModuleHost {
  static async prepareRenderer() {
    if (!navigator.gpu) return null;
    try {
      const {createWebGpu} = await import("./webgpu.js");
      return await createWebGpu();
    } catch (error) {
      console.warn("WebGPU unavailable, using Canvas 2D", error);
      return null;
    }
  }

  constructor(module, canvas, editor, onError, gpu = null) {
    super(module);
    this.canvas = canvas;
    this.editor = editor;
    this.failed = false;
    this.onError = onError;
    this.events = new AbortController();
    this.listeners = new AbortController();
    this.editing = false;
    this.generation = 0;
    this.raf = 0;
    this.timer = 0;
    this.composing = false;
    this.gpu = gpu;
    if (gpu) {
      try {
        gpu.attach(canvas, reason => this.fallback(reason));
      } catch (error) {
        this.fallback(error);
        return;
      }
    } else {
      this.softwareContext();
    }
    this.bindEvents();
  }

  softwareContext() {
    this.context = this.canvas.getContext("2d", {alpha: false});
    if (!this.context) throw new Error("Canvas 2D unavailable");
  }

  fallback(reason) {
    if (!this.gpu || this.events.signal.aborted) return;
    console.warn("Switching to Canvas 2D", reason);
    this.gpu.destroy();
    this.gpu = null;
    // Canvas context types are immutable. Replace only the drawing surface.
    // Keep the Wasm window, text session, editor and outstanding font fetches.
    const old = this.canvas;
    const focused = document.activeElement === old;
    this.listeners.abort();
    this.listeners = new AbortController();
    this.canvas = old.cloneNode(false);
    this.canvas.setAttribute("aria-busy", "true");
    old.replaceWith(this.canvas);
    this.softwareContext();
    this.bindEvents();
    this.onSurface?.(this.canvas);
    queueMicrotask(() => {
      if (this.events.signal.aborted || this.failed) return;
      if (focused) this.focusTarget();
      this.module._ryn_redraw();
    });
  }

  fail(error) {
    if (this.failed) return;
    this.failed = true;
    this.cancel();
    queueMicrotask(() => this.onError(error));
  }

  cancel() {
    ++this.generation;
    clearTimeout(this.timer);
    cancelAnimationFrame(this.raf);
  }

  schedule(when) {
    this.cancel();
    if (this.failed) return;
    const generation = this.generation;
    const request = () => {
      if (generation !== this.generation) return;
      this.raf = requestAnimationFrame(() => {
        if (generation !== this.generation) return;
        try {
          this.module._ryn_frame();
        } catch (error) {
          this.fail(error);
        }
      });
    };
    const delay = when - performance.now();
    if (delay > 16) {
      this.timer = setTimeout(request, delay);
    } else {
      request();
    }
  }

  extent(width, height) {
    if (this.canvas.width !== width) this.canvas.width = width;
    if (this.canvas.height !== height) this.canvas.height = height;
  }

  submitGpu(memory, width, height, ...scene) {
    this.extent(width, height);
    try {
      this.gpu.draw(memory, width, height, ...scene);
    } catch (error) {
      this.fallback(error);
      return false;
    }
    this.onPresent?.("WebGPU");
    return true;
  }

  present(memory, ptr, width, height, x, y, w, h) {
    this.extent(width, height);
    const pixels = new Uint8ClampedArray(memory, ptr, width * height * 4);
    if (this.gpu) {
      try {
        this.gpu.pixels(pixels, width, height);
      } catch (error) {
        this.fallback(error);
      }
    }
    if (!this.gpu) this.context.putImageData(new ImageData(pixels, width, height), 0, 0, x, y, w, h);
    this.onPresent?.(this.gpu ? "WebGPU + CPU" : "Canvas 2D");
  }

  viewport(width, height, scale) {
    this.width = width;
    this.height = height;
    this.canvas.style.width = width + "px";
    this.canvas.style.height = height + "px";
    this.module._ryn_resize(width, height, scale);
  }

  destroy() {
    this.events.abort();
    this.listeners.abort();
    this.cancel();
    this.module._ryn_unmount();
    this.module.rynHost = null;
    this.gpu?.destroy();
  }

  cursor(x, y, height) {
    this.editor.style.left = Math.max(0, Math.min(x, this.width - 1)) + "px";
    this.editor.style.top = Math.max(0, Math.min(y, this.height - height)) + "px";
    this.editor.style.height = height + "px";
  }

  input(mode) {
    this.composing = false;
    this.editor.value = "";
    if (mode === -2) return;
    this.editing = mode >= 0;
    this.editor.inputMode = mode === 4 ? "decimal" : mode === 2 ? "email" : "text";
    // Do not synchronously reenter an active C++ focus transaction.
    queueMicrotask(() => {
      if (!this.events.signal.aborted && this.hasFocus()) this.focusTarget();
    });
  }

  hasFocus() {
    return document.activeElement === this.editor || document.activeElement === this.canvas;
  }

  focusTarget() {
    (this.editing ? this.editor : this.canvas).focus({preventScroll: true});
  }

  point(event) {
    const rect = this.canvas.getBoundingClientRect();
    return [(event.clientX - rect.left) * this.width / rect.width,
            (event.clientY - rect.top) * this.height / rect.height];
  }

  bindEvents() {
    const {module, canvas, editor} = this;
    const listen = (target, type, handler, options = {}) => target.addEventListener(type, event => {
      if (this.failed || !this.width) return;
      try {
        handler(event);
      } catch (error) {
        this.fail(error);
      }
    }, {signal: this.listeners.signal, ...options});

    const activate = () => module._ryn_active(this.hasFocus() && document.hasFocus());
    for (const target of [canvas, editor]) {
      listen(target, "focus", activate);
      listen(target, "blur", event => {
        if (event.relatedTarget !== editor && event.relatedTarget !== canvas) module._ryn_active(false);
      });
      listen(target, "keydown", event => this.key(event, true));
      listen(target, "keyup", event => this.key(event, false));
      for (const type of ["copy", "cut"]) {
        listen(target, type, event => {
          this.clipboard = null;
          const key = keys.indexOf(type === "copy" ? "c" : "x");
          module._ryn_key(key, true, 2, false, false);
          module._ryn_key(key, false, 2, false, false);
          if (this.clipboard !== null) {
            event.clipboardData.setData("text/plain", this.clipboard);
            event.preventDefault();
            this.clipboard = null;
          }
        });
      }
    }
    listen(window, "blur", () => module._ryn_active(false));
    listen(window, "focus", activate);
    listen(editor, "paste", event => {
      event.preventDefault();
      const text = event.clipboardData.getData("text/plain");
      if (text) this.withString(text, ptr => module._ryn_paste(ptr));
    });
    listen(editor, "compositionstart", () => { this.composing = this.editing; });
    listen(editor, "compositionupdate", event => {
      if (this.composing) this.withString(event.data, ptr => module._ryn_text(ptr, true));
    });
    listen(editor, "compositionend", event => {
      if (!this.composing) return;
      this.composing = false;
      this.withString(event.data, ptr => module._ryn_text(ptr, !event.data));
      editor.value = "";
    });
    listen(editor, "input", event => {
      if (this.composing || event.isComposing) return;
      if (event.inputType !== "insertCompositionText" && event.inputType !== "insertFromComposition") {
        const text = editor.value || event.data;
        if (text) this.withString(text, ptr => module._ryn_text(ptr, false));
      }
      editor.value = "";
    });
    listen(editor, "beforeinput", event => {
      if (this.composing || event.isComposing) return;
      const key = {deleteContentBackward: "Backspace", deleteContentForward: "Delete",
                   insertLineBreak: "Enter"}[event.inputType];
      if (!key) return;
      event.preventDefault();
      module._ryn_key(keys.indexOf(key), true, 0, false, false);
      module._ryn_key(keys.indexOf(key), false, 0, false, false);
    });

    const pointer = (event, action) => {
      if (!event.isPrimary || (action === 2 && event.button !== 0 && event.button !== 2)) return;
      if (action === 2) {
        canvas.setPointerCapture(event.pointerId);
        event.preventDefault();
        this.leave = false;
        this.focusTarget();
        const previous = this.press;
        const repeated = previous && event.timeStamp - previous.time < 450 &&
          Math.hypot(event.clientX - previous.x, event.clientY - previous.y) < 5;
        this.press = {time: event.timeStamp, x: event.clientX, y: event.clientY,
                      clicks: repeated ? Math.min(previous.clicks + 1, 3) : 1};
      }
      const button = action === 2 || action === 3 ? (event.button === 2 ? 2 : 1) : 0;
      const text = module._ryn_pointer(action, button, ...this.point(event), button ? this.press?.clicks || 1 : 0,
        modifiers(event), event.pointerType === "touch" ? event.pointerId : 0);
      canvas.style.cursor = text ? "text" : "";
      if (action === 2 || action === 3) this.focusTarget();
    };
    listen(canvas, "pointermove", event => pointer(event, 1));
    listen(canvas, "pointerdown", event => pointer(event, 2));
    listen(canvas, "pointerup", event => pointer(event, 3));
    listen(canvas, "pointercancel", event => pointer(event, 4));
    listen(canvas, "pointerleave", event => {
      if (!canvas.hasPointerCapture(event.pointerId) && event.pointerType !== "touch") pointer(event, 1);
    });
    listen(canvas, "wheel", event => {
      if (event.ctrlKey || event.metaKey) return;
      const scale = [1/100, 1/3, 8][event.deltaMode] || 1;
      if (module._ryn_scroll(event.deltaX * scale, -event.deltaY * scale, ...this.point(event))) {
        event.preventDefault();
      }
    }, {passive: false});
  }

  key(event, down) {
    if (this.composing || event.isComposing || event.keyCode === 229) return;
    const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    const shortcut = event.ctrlKey || event.metaKey;
    if (key === "Tab" && (this.leave || shortcut || event.altKey)) return;
    if (down) this.leave = key === "Escape";
    if (shortcut && ["c", "x", "v"].includes(key)) return; // Native clipboard events carry the data.
    if (key.length === 1 && !shortcut && (key !== " " || this.editing)) return;
    const index = keys.indexOf(key);
    if (index < 1 || event.altKey || (shortcut && key === "k")) return;
    event.preventDefault();
    this.module._ryn_key(index, down, modifiers(event), event.repeat, event.metaKey);
    if (this.hasFocus()) this.focusTarget();
  }
}
