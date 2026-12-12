// Consumes the ordered frame assembled in renderer/canvas/frame.cpp. The
// application and the input host remain alive if the device becomes unusable.
const format = "rgba8unorm";
const itemBytes = 144;
const batchWords = 4;
const textureWords = 6;

export async function createWebGpu() {
  const adapter = await navigator.gpu.requestAdapter();
  if (!adapter) return null;
  const device = await adapter.requestDevice();
  const renderer = new WebGpu(device);
  try {
    const response = await fetch(new URL("./scene.wgsl", import.meta.url));
    if (!response.ok) throw new Error("WebGPU shader HTTP " + response.status);
    const module = device.createShaderModule({label: "RynUI scene", code: await response.text()});
    const blend = {srcFactor: "one", dstFactor: "one-minus-src-alpha"};
    renderer.pipeline = await device.createRenderPipelineAsync({
      label: "RynUI ordered primitives",
      layout: "auto",
      vertex: {module, entryPoint: "vertex"},
      fragment: {module, entryPoint: "fragment", targets: [{format, blend: {color: blend, alpha: blend}}]}
    });
    if (renderer.failure) throw renderer.failure;
    return renderer;
  } catch (error) {
    renderer.destroy();
    throw error;
  }
}

class WebGpu {
  constructor(device) {
    this.device = device;
    this.images = new Map();
    this.layers = new Map();
    this.sampler = device.createSampler({magFilter: "linear", minFilter: "linear"});
    const fail = reason => {
      if (this.closed || this.failure) return;
      this.failure = reason;
      this.onFailure?.(reason);
    };
    device.lost.then(fail);
    device.addEventListener("uncapturederror", event => {
      event.preventDefault();
      fail(event.error);
    });
  }

  attach(canvas, onFailure) {
    if (this.failure) throw this.failure;
    this.context = canvas.getContext("webgpu");
    if (!this.context) throw new Error("WebGPU surface unavailable");
    this.context.configure({
      device: this.device, format, alphaMode: "opaque",
      usage: GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.COPY_DST
    });
    this.onFailure = onFailure;
    this.empty = this.surface(1, 1, format, false);
  }

  destroy() {
    this.closed = true;
    this.context?.unconfigure();
    this.device.destroy();
  }

  surface(width, height, type, layer) {
    const usage = GPUTextureUsage.TEXTURE_BINDING |
      (layer ? GPUTextureUsage.RENDER_ATTACHMENT : GPUTextureUsage.COPY_DST);
    const texture = this.device.createTexture({size: [width, height], format: type, usage});
    const view = texture.createView();
    const bindings = this.device.createBindGroup({
      layout: this.pipeline.getBindGroupLayout(1),
      entries: [{binding: 0, resource: this.sampler}, {binding: 1, resource: view}]
    });
    return {texture, view, bindings};
  }

  upload(memory, descriptors, count) {
    const queue = this.device.queue;
    const bindings = [this.empty.bindings];
    const live = new Map();
    for (let i = 0; i < count; ++i) {
      const base = i * textureWords;
      const low = descriptors[base], high = descriptors[base + 1];
      const key = high + "/" + low;
      let surface = this.images.get(key);
      if (!surface) {
        const width = descriptors[base + 2], height = descriptors[base + 3];
        const channels = descriptors[base + 4];
        const stride = width * channels;
        const bytes = new Uint8Array(memory, descriptors[base + 5], stride * height);
        surface = this.surface(width, height, channels === 1 ? "r8unorm" : format, false);
        queue.writeTexture({texture: surface.texture}, bytes, {bytesPerRow: stride}, [width, height]);
      }
      live.set(key, surface);
      bindings.push(surface.bindings);
    }
    for (const [key, old] of this.images) {
      if (!live.has(key)) old.texture.destroy();
    }
    this.images = live;
    return bindings;
  }

  // Reference-only effects such as backdrop filters can use the same output
  // surface for a software frame without replacing the canvas or the model.
  pixels(bytes, width, height) {
    this.device.queue.writeTexture({texture: this.context.getCurrentTexture()}, bytes,
      {bytesPerRow: width * 4}, [width, height]);
  }

  draw(memory, width, height, color, ownerLow, ownerHigh,
       items, count, batches, batchCount, textures, textureCount) {
    const device = this.device;
    const size = count * itemBytes;
    if (width > device.limits.maxTextureDimension2D || height > device.limits.maxTextureDimension2D ||
        size > device.limits.maxStorageBufferBindingSize || size > device.limits.maxBufferSize) {
      throw new Error("WebGPU scene exceeds device limits");
    }
    // A remount owns a new texture namespace, even if Wasm reused the addresses.
    if (this.ownerLow !== ownerLow || this.ownerHigh !== ownerHigh) {
      for (const old of this.images.values()) old.texture.destroy();
      this.images.clear();
      this.ownerLow = ownerLow;
      this.ownerHigh = ownerHigh;
    }
    if (!this.buffer || this.buffer.size < size) {
      this.buffer?.destroy();
      const capacity = Math.min(device.limits.maxStorageBufferBindingSize,
        device.limits.maxBufferSize, 2 ** Math.ceil(Math.log2(Math.max(itemBytes, size))));
      this.buffer = device.createBuffer({size: capacity, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST});
      this.scene = device.createBindGroup({
        layout: this.pipeline.getBindGroupLayout(0), entries: [{binding: 0, resource: {buffer: this.buffer}}]
      });
    }
    if (size) device.queue.writeBuffer(this.buffer, 0, new Uint8Array(memory, items, size));
    const images = this.upload(memory, new Uint32Array(memory, textures, textureCount * textureWords), textureCount);
    const commands = new Uint32Array(memory, batches, batchCount * batchWords);
    const encoder = device.createCommandEncoder();
    const start = (view, clearValue) => {
      const pass = encoder.beginRenderPass({colorAttachments: [{
        view, loadOp: clearValue ? "clear" : "load", storeOp: "store", clearValue
      }]});
      pass.setPipeline(this.pipeline);
      pass.setBindGroup(0, this.scene);
      return pass;
    };
    let view = this.context.getCurrentTexture().createView();
    let pass = start(view, [(color & 255) / 255, ((color >>> 8) & 255) / 255, ((color >>> 16) & 255) / 255, 1]);
    const parents = [];
    const layers = new Map();
    for (let i = 0; i < commands.length; i += batchWords) {
      const op = commands[i], first = commands[i + 1], length = commands[i + 2], slot = commands[i + 3];
      if (op === 1) {
        pass.end();
        parents.push(view);
        // A later, non-nested group may reuse this target in the same frame.
        let layer = layers.get(slot) || this.layers.get(slot);
        if (!layer || layer.texture.width !== first || layer.texture.height !== length) {
          layer = this.surface(first, length, format, true);
        }
        layers.set(slot, layer);
        view = layer.view;
        pass = start(view, [0, 0, 0, 0]);
      } else {
        if (op === 2) {
          pass.end();
          view = parents.pop();
          pass = start(view);
          pass.setBindGroup(1, layers.get(slot).bindings);
        } else {
          pass.setBindGroup(1, images[slot]);
        }
        pass.draw(6, length, 0, first);
      }
    }
    pass.end();
    device.queue.submit([encoder.finish()]);
    for (const [slot, old] of this.layers) {
      if (layers.get(slot) !== old) old.texture.destroy();
    }
    this.layers = layers;
  }
}
