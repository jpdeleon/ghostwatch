const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const app = JSON.parse(fs.readFileSync(path.join(__dirname, "../public/manifest.webmanifest"), "utf8"));

for (const base of ["", "/ghostwatch"]) {
  test(`install manifest and PNG icons work at ${base || "the domain root"}`, () => {
    const manifestURL = new URL(`${base}/manifest.webmanifest`, "https://example.test");
    assert.equal(app.display, "standalone");
    assert.ok(app.name);
    const startURL = new URL(app.start_url, manifestURL);
    assert.equal(startURL.pathname, `${base}/`);
    assert.equal(new URL(app.scope, manifestURL).pathname, `${base}/`);
    assert.equal(new URL(app.id, startURL).pathname, `${base}/`);
    for (const size of [192, 512]) {
      assert.ok(app.icons.some((item) => item.sizes === `${size}x${size}` && !item.purpose),
        `Missing ${size}px install icon`);
    }
    assert.ok(app.icons.some((item) => item.purpose === "maskable"), "Missing maskable icon");
    for (const icon of app.icons) {
      const size = Number(icon.sizes.split("x")[0]);
      assert.equal(icon.type, "image/png");
      assert.equal(new URL(icon.src, manifestURL).pathname, `${base}/${icon.src}`);
      const file = fs.readFileSync(path.join(__dirname, "../public", icon.src));
      assert.equal(file.subarray(1, 4).toString(), "PNG");
      assert.equal(file.readUInt32BE(16), size);
      assert.equal(file.readUInt32BE(20), size);
    }
  });
}
