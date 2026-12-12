// Render from the release module itself. No browser, screen capture, or second
// implementation of the examples is needed to show a preview on slow links.
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { crc32, deflateSync } from "node:zlib";
import { ModuleHost } from "../../src/platform/browser/host.mjs";

function chunk(name, bytes) {
  const data = Buffer.alloc(bytes.length + 12);
  data.writeUInt32BE(bytes.length);
  data.write(name, 4, "ascii");
  bytes.copy(data, 8);
  data.writeUInt32BE(crc32(data.subarray(4, -4)), data.length - 4);
  return data;
}

// The Canvas backend already supplies 8-bit RGBA rows in PNG scan order.
function png(pixels, width, height) {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width);
  header.writeUInt32BE(height, 4);
  header[8] = 8;
  header[9] = 6;
  const stride = width * 4;
  const rows = Buffer.alloc(height * (stride + 1));
  for (let y = 0; y < height; ++y) {
    // Each unfiltered row starts with a zero byte.
    pixels.copy(rows, y * (stride + 1) + 1, y * stride, (y + 1) * stride);
  }
  return Buffer.concat([Buffer.from("89504e470d0a1a0a", "hex"), chunk("IHDR", header),
    chunk("IDAT", deflateSync(rows, {level: 9})), chunk("IEND", Buffer.alloc(0))]);
}

class FirstFrame extends ModuleHost {
  // Drive exactly one tick. There are no input events or follow-up callbacks.
  schedule() {}
  cancel() {}
  input() {}
  cursor() {}
  fail(message) { throw new Error(message); }

  present(memory, ptr, width, height) {
    this.image = png(Buffer.from(memory, ptr, width * height * 4), width, height);
  }

  render(available, scale, dark) {
    const mod = this.module;
    const width = Math.max(available, mod._showcase_width(available));
    this.image = null;
    try {
      mod._showcase_mount(width, mod._showcase_height(width), scale, dark, true);
      mod._ryn_frame();
      if (!this.image) throw new Error("The application did not present its first frame");
      return this.image;
    } finally {
      mod._ryn_unmount();
    }
  }
}

const [release, assets] = process.argv.slice(2);
const {apps, fonts} = JSON.parse(readFileSync(join(assets, "catalog.json"), "utf8"));
const factory = await import(pathToFileURL(join(release, "rynui_showcase.mjs")).href);
const mod = await factory.default({wasmBinary: readFileSync(join(release, "rynui_showcase.wasm"))});
const host = new FirstFrame(mod);
host.installFonts(fonts.map(name => readFileSync(join(assets, "fonts", name))));
const output = join(assets, "preview");
mkdirSync(output);
for (const {id} of apps) {
  host.withString(id, ptr => mod._showcase_select(ptr));
  mod._showcase_visible(false);
  for (const [layout, width, scale] of [["wide", 948, 1], ["compact", 368, 2]]) {
    for (const theme of ["light", "dark"]) {
      const image = host.render(width, scale, theme === "dark");
      writeFileSync(join(output, `${id}-${layout}-${theme}.png`), image);
    }
  }
}
mod._showcase_select(0);
