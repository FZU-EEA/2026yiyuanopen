const fs = require("fs");
const path = require("path");
const vm = require("vm");

const kitDir = path.resolve(__dirname, "../..");
const htmlPath = path.join(kitDir, "easy_api_main_builder.html");

function fail(message) { throw new Error(message); }
function assert(ok, message) { if (!ok) fail(message); }

function makeElement(id) {
  return {
    id,
    value: "",
    textContent: "",
    innerHTML: "",
    dataset: {},
    classList: { add() {}, remove() {}, contains() { return false; } },
    appendChild() {},
    remove() {},
    click() {},
    closest() { return null; },
  };
}

function loadBuilder() {
  const html = fs.readFileSync(htmlPath, "utf8");
  const script = (html.match(/<script>([\s\S]*?)<\/script>/) || [])[1];
  assert(script, "Cannot find <script> in easy_api_main_builder.html");

  const elements = {};
  [
    "displayCycles", "buttonPollMs", "sensorRefreshMs", "defaultDigits", "uartId",
    "uartBaudrate", "uartTimeout", "apiSearch", "modulePalette", "apiPalette",
    "workspace", "codePreview", "status",
  ].forEach((id) => { elements[id] = makeElement(id); });

  Object.assign(elements.displayCycles, { value: "None" });
  Object.assign(elements.buttonPollMs, { value: "20" });
  Object.assign(elements.sensorRefreshMs, { value: "1000" });
  Object.assign(elements.defaultDigits, { value: "2" });
  Object.assign(elements.uartId, { value: "2" });
  Object.assign(elements.uartBaudrate, { value: "115200" });
  Object.assign(elements.uartTimeout, { value: "1000" });

  const context = {
    console,
    elements,
    Blob: function Blob(parts, options) { this.parts = parts; this.options = options; },
    URL: { createObjectURL() { return "blob:test"; }, revokeObjectURL() {} },
    navigator: { clipboard: { writeText: async () => {} } },
    document: {
      getElementById(id) { return elements[id] || (elements[id] = makeElement(id)); },
      createElement(tag) { return makeElement(tag); },
      querySelectorAll() { return []; },
      body: { appendChild() {} },
      addEventListener() {},
    },
  };
  context.globalThis = context;

  const exportScript = `
globalThis.__builder = {
  elements: globalThis.elements,
  reset(spec) {
    nextId = 1;
    function make(specBlock) {
      const copy = Object.assign({}, specBlock);
      const childSpecs = copy.children || [];
      delete copy.children;
      const block = defaultBlock(copy.type, copy);
      if (block.children) block.children = childSpecs.map(make);
      return block;
    }
    blocks = (spec.blocks || []).map(make);
    renderWorkspace();
    generateAndRender();
  },
  setInputs(values) {
    Object.keys(values || {}).forEach((key) => {
      if (globalThis.elements[key]) globalThis.elements[key].value = String(values[key]);
    });
  },
  generateMainCode,
  getBlocks: () => blocks,
};`;
  vm.runInNewContext(script + exportScript, context, { filename: htmlPath });
  return context.__builder;
}

function main() {
  const specPath = process.argv[2];
  if (!specPath) fail("Usage: node build_one_from_builder.js <question.json>");
  const absSpec = path.resolve(specPath);
  const rawSpec = fs.readFileSync(absSpec, "utf8").replace(/^\uFEFF/, "");
  const spec = JSON.parse(rawSpec);
  assert(spec.id && spec.blocks, "question spec must include id and blocks");

  const builder = loadBuilder();
  builder.setInputs(Object.assign({
    displayCycles: "None",
    buttonPollMs: "20",
    sensorRefreshMs: "1000",
    defaultDigits: "2",
    uartId: "2",
    uartBaudrate: "115200",
    uartTimeout: "1000",
  }, spec.inputs || {}));
  builder.reset(spec);
  const code = builder.generateMainCode();

  assert(code.includes("UART_ID = 2"), "generated main.py must use UART2 / USART_B");
  assert(!code.includes("UART_ID = 1"), "generated main.py must not use USART_A");
  assert(code.includes("import easy_api as api"), "generated main.py missing easy_api import");

  const outFile = path.join(path.dirname(absSpec), "main.py");
  fs.writeFileSync(outFile, code, "utf8");
  fs.writeFileSync(
    path.join(path.dirname(absSpec), "builder_snapshot.json"),
    JSON.stringify({ id: spec.id, title: spec.title, blocks: builder.getBlocks() }, null, 2) + "\n",
    "utf8",
  );
  console.log(`BUILD_ONE_PASS id=${spec.id} file=${outFile}`);
}

main();

