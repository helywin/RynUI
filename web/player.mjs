import { BrowserHost } from "./host.js";

const get = id => document.getElementById(id);
const asset = file => new URL(file, import.meta.url);

async function bytes(url, signal) {
  const response = await fetch(asset(url), {signal});
  if (!response.ok) throw new Error(`${response.status}: ${url}`);
  return response.arrayBuffer();
}

async function prioritizePreview(image) {
  // Browsers can start Wasm and font requests ahead of a high-priority image.
  // Give the preview a bounded head start, never a dependency on its success.
  let timer;
  try {
    await Promise.race([
      image.decode(),
      new Promise(resolve => { timer = setTimeout(resolve, 1500); })
    ]);
  } catch {
    // A route change, missing image or decode error also releases the downloads.
  } finally {
    clearTimeout(timer);
  }
}

async function download(size, signal) {
  const response = await fetch(asset("app.wasm.gz"), {signal});
  if (!response.ok) throw new Error(`WebAssembly HTTP ${response.status}`);
  const reader = response.body.getReader();
  const chunks = [];
  let total = 0;
  while (true) {
    const {value, done} = await reader.read();
    if (done) break;
    total += value.byteLength;
    chunks.push(value);
    get("download").value = Math.min(95, total / size * 95);
  }
  const file = new Blob(chunks);
  // A proxy may already have decoded the content.
  const head = new Uint8Array(await file.slice(0, 2).arrayBuffer());
  if (head[0] !== 31 || head[1] !== 139) return file.arrayBuffer();
  const stream = file.stream().pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).arrayBuffer();
}

export class Player {
  constructor(catalog, translate, dark) {
    this.catalog = catalog;
    this.t = translate;
    this.dark = dark;
    this.visible = false;
    this.scroller = get("scroller");
    this.canvas = get("canvas");
    this.image = new Image();
    this.image.id = "preview";
    this.image.alt = "";
    this.image.fetchPriority = "high";
    this.image.draggable = false;
    this.image.onload = () => { this.image.hidden = false; };
    this.reduced = matchMedia("(prefers-reduced-motion: reduce)");
    this.observe = new ResizeObserver(() => this.resize());
    this.observe.observe(this.scroller);
    // A window can change screens while idle. Some browsers delay media
    // query notifications until the next viewport resize. Check on entry
    // too, so the first interaction gets the current raster scale.
    const syncScale = () => {
      if (this.density !== (devicePixelRatio || 1)) this.resize();
    };
    window.addEventListener("focus", syncScale);
    this.scroller.addEventListener("pointerdown", syncScale, {capture: true});
    this.scroller.addEventListener("keydown", syncScale, {capture: true});
    get("retry").onclick = () => this.load();
    get("retry-fonts").onclick = () => this.loadInputFonts(this.host);
    document.addEventListener("visibilitychange", () => this.sync());
    window.addEventListener("pagehide", () => this.suspend());
    window.addEventListener("pageshow", () => this.sync());
    this.reduced.addEventListener("change", () => this.sync());
    this.watchScale();
  }

  watchScale() {
    const query = matchMedia(`(resolution: ${devicePixelRatio}dppx)`);
    query.addEventListener("change", () => {
      this.watchScale();
      this.resize();
    }, {once: true});
  }

  preview() {
    if (!this.visible || !this.example || get("loading").hidden) return;
    const image = this.image;
    const layout = this.scroller.clientWidth < 600 ? "compact" : "wide";
    const theme = this.dark() ? "dark" : "light";
    const url = asset(`preview/${this.example.id}-${layout}-${theme}.png`).href;
    if (image.src === url) return;
    // A missing or late preview must never block the application or replace a live frame.
    image.hidden = true;
    image.src = url;
    if (!image.isConnected) get("loading").append(image);
  }

  async load() {
    if (this.pending) return;
    this.pending = true;
    const controller = new AbortController();
    get("loading").hidden = false;
    this.canvas.setAttribute("aria-busy", "true");
    this.preview();
    get("progress").textContent = this.t("界面预览 · 加载完成后可操作", "Preview · Loading interactive app…");
    get("download").hidden = false;
    get("download").removeAttribute("value");
    get("retry").hidden = true;
    const start = prioritizePreview(this.image);
    const renderer = start.then(() => controller.signal.aborted ? null : BrowserHost.prepareRenderer());
    try {
      const [factory, wasmBinary, fonts, gpu] = await Promise.all([
        import(this.retried ? "./app.js?retry=" + Date.now() : "./app.js"),
        start.then(() => download(this.catalog.moduleBytes, controller.signal)),
        start.then(() => Promise.all(this.catalog.fonts.map(name => bytes("fonts/" + name, controller.signal)))),
        renderer
      ]);
      get("progress").textContent = this.t("正在启动 RynUI…", "Starting RynUI…");
      const module = await factory.default({wasmBinary});
      this.host = new BrowserHost(module, this.canvas, get("editor"), error => this.error(error), gpu);
      this.canvas = this.host.canvas;
      this.host.onSurface = canvas => { this.canvas = canvas; };
      this.host.installFonts(fonts);
      let first = true;
      this.host.onPresent = mode => {
        if (this.canvas.dataset.renderer !== mode) {
          this.canvas.dataset.renderer = mode;
          get("renderer").textContent = "· " + mode;
        }
        if (first) {
          first = false;
          get("loading").hidden = true;
          this.image.removeAttribute("src");
          this.image.remove();
          this.loadInputFonts(this.host);
        }
        if (this.canvas.getAttribute("aria-busy") === "true") {
          this.canvas.style.visibility = "";
          this.canvas.dataset.example = this.active;
          this.canvas.setAttribute("aria-busy", "false");
        }
      };
      this.sync();
    } catch (error) {
      // Release the network for the inspector and retry when one asset fails.
      controller.abort();
      if (!this.host) renderer.then(gpu => gpu?.destroy());
      this.error(error);
    } finally {
      this.pending = false;
    }
  }

  async loadInputFonts(host) {
    if (!host || !this.catalog.inputFonts?.length) return;
    get("retry-fonts").hidden = true;
    get("font-progress").hidden = false;
    try {
      const fonts = await Promise.all(this.catalog.inputFonts.map(name =>
        bytes("fonts/" + name, host.events.signal)));
      if (host !== this.host) return;
      host.addFallbacks(fonts);
    } catch (error) {
      if (host !== this.host) return;
      console.error("RynUI input fonts", error);
      get("retry-fonts").hidden = false;
    } finally {
      if (host === this.host) get("font-progress").hidden = true;
    }
  }

  error(error) {
    console.error("RynUI", error);
    get("renderer").textContent = "";
    get("font-progress").hidden = true;
    get("retry-fonts").hidden = true;
    try {
      this.host?.module._showcase_select(0);
      this.host?.destroy();
    } catch { /* A trapped instance cannot be resumed. */ }
    // A retry may select another context type. Only a fresh canvas can do so.
    if (this.host) {
      const next = this.canvas.cloneNode(false);
      delete next.dataset.renderer;
      delete next.dataset.example;
      this.canvas.replaceWith(next);
      this.canvas = next;
    }
    this.host = null;
    this.active = null;
    this.mounted = false;
    this.retried = true;
    get("loading").hidden = false;
    this.canvas.setAttribute("aria-busy", "true");
    this.preview();
    get("retry").hidden = false;
    get("download").hidden = true;
    get("progress").textContent = this.t("示例未能启动。仍可查看源码和文档。", "Couldn’t start the example. Source and docs are still available.");
  }

  show(example, reset = false) {
    this.example = example;
    this.visible = true;
    this.canvas.setAttribute("aria-label", this.t(example.title, example.english));
    if (reset) this.active = null;
    if (!this.host) {
      this.preview();
      if (!this.retried || reset) this.load();
      return;
    }
    this.sync();
  }

  hide() {
    this.visible = false;
    this.suspend();
  }

  suspend() {
    if (!this.mounted) return;
    this.host.module._showcase_visible(false);
    this.host.module._ryn_unmount();
    this.mounted = false;
  }

  sync() {
    if (!this.host) return this.preview();
    if (document.hidden || !this.visible) {
      this.suspend();
      return;
    }
    try {
      const module = this.host.module;
      const changed = this.active !== this.example.id;
      const reduced = this.reduced.matches;
      const dark = this.dark();
      if (this.mounted && !changed && this.darkMode === dark && this.reduceMotion === reduced) return;
      if (changed) {
        this.canvas.setAttribute("aria-busy", "true");
        this.canvas.style.visibility = "hidden";
        this.scroller.scrollLeft = 0;
        this.host.withString(this.example.id, ptr => module._showcase_select(ptr));
        this.active = this.example.id;
        this.fit = true;
      }
      this.darkMode = dark;
      this.reduceMotion = reduced;
      module._showcase_visible(true);
      this.mount(...this.size());
    } catch (error) {
      this.error(error);
    }
  }

  mount(width, height, scale, layout) {
    const module = this.host.module;
    if (this.mounted) module._ryn_unmount();
    this.host.viewport(width, height, scale);
    module._showcase_mount(width, height, scale, this.darkMode, this.reduceMotion);
    this.layout = layout;
    this.mounted = true;
  }

  size() {
    const module = this.host.module;
    const available = this.scroller.clientWidth;
    const layout = module._showcase_width(available);
    const width = Math.max(available, layout);
    const height = module._showcase_height(width);
    const narrow = available < width;
    const ratio = this.fit && narrow ? available / width : 1;
    this.canvas.parentElement.style.zoom = String(ratio);
    const monitor = this.active === "monitor";
    const info = get("stage-info");
    info.hidden = !monitor && !narrow;
    info.replaceChildren();
    if (monitor) {
      const tag = document.createElement("strong");
      tag.textContent = this.t("模拟数据 · 不读取本机传感器", "Simulated readings · No device access");
      info.append(tag);
    }
    if (narrow) {
      const scale = document.createElement("button");
      scale.textContent = this.fit ? this.t("原始大小", "Actual size") : this.t("横向滑动 · 适应宽度", "Swipe or fit to width");
      scale.onclick = () => { this.fit = !this.fit; this.resize(); };
      info.append(scale);
    }
    this.density = devicePixelRatio || 1;
    const scale = Math.min(this.density, 3, Math.sqrt(8_000_000 / width / height));
    return [width, height, scale, layout];
  }

  resize() {
    if (!this.mounted || !this.visible) return this.preview();
    try {
      const [width, height, scale, layout] = this.size();
      if (layout !== this.layout) {
        this.mount(width, height, scale, layout);
      } else {
        this.host.viewport(width, height, scale);
      }
    } catch (error) {
      this.error(error);
    }
  }
}
