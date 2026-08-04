const fs = require("fs");
const path = require("path");

const port = Number(process.argv[2] || 9333);
const outputDir = path.resolve(process.argv[3] || path.join(__dirname, "operator_browser_test"));
const actions = [];

function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
function assert(ok, message) { if (!ok) throw new Error(message); }

class Cdp {
  constructor(url) {
    this.nextId = 1;
    this.pending = new Map();
    this.ws = new WebSocket(url);
  }
  async open() {
    await new Promise((resolve, reject) => {
      this.ws.onopen = resolve;
      this.ws.onerror = reject;
      this.ws.onmessage = event => {
        const message = JSON.parse(event.data);
        if (message.method === "Page.javascriptDialogOpening") {
          this.send("Page.handleJavaScriptDialog", { accept: true }).catch(() => {});
          return;
        }
        const pending = this.pending.get(message.id);
        if (!pending) return;
        this.pending.delete(message.id);
        if (message.error) pending.reject(new Error(message.error.message));
        else pending.resolve(message.result || {});
      };
    });
  }
  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  close() { this.ws.close(); }
}

async function connect() {
  let pages = [];
  for (let attempt = 0; attempt < 50; attempt += 1) {
    try {
      pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      if (pages.length) break;
    } catch (_) {}
    await sleep(200);
  }
  const page = pages.find(item => item.type === "page");
  assert(page, "Chrome CDP page not found");
  const cdp = new Cdp(page.webSocketDebuggerUrl);
  await cdp.open();
  await cdp.send("Runtime.enable");
  await cdp.send("Page.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  return cdp;
}

async function evaluate(cdp, expression) {
  const result = await cdp.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text || "browser evaluation failed");
  return result.result.value;
}

async function center(cdp, selector) {
  return evaluate(cdp, `(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) throw new Error("Missing element: " + ${JSON.stringify(selector)});
    el.scrollIntoView({block: "center", inline: "center"});
    const rect = el.getBoundingClientRect();
    return {x: rect.left + rect.width / 2, y: rect.top + Math.min(rect.height / 2, 18)};
  })()`);
}

async function click(cdp, selector) {
  const point = await center(cdp, selector);
  await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: point.x, y: point.y, button: "left", clickCount: 1 });
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: point.x, y: point.y, button: "left", clickCount: 1 });
  await sleep(50);
}

async function key(cdp, keyName, code, keyCode, modifiers = 0) {
  await cdp.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: keyName, code, windowsVirtualKeyCode: keyCode, modifiers });
  await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key: keyName, code, windowsVirtualKeyCode: keyCode, modifiers });
}

async function typeInput(cdp, selector, text) {
  await click(cdp, selector);
  await cdp.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "Control", code: "ControlLeft", windowsVirtualKeyCode: 17, modifiers: 2 });
  await key(cdp, "a", "KeyA", 65, 2);
  await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Control", code: "ControlLeft", windowsVirtualKeyCode: 17 });
  await cdp.send("Input.insertText", { text: String(text) });
  await sleep(40);
}

async function selectValue(cdp, selector, wanted) {
  const index = await evaluate(cdp, `(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return -1;
    return Array.from(el.options).findIndex(option => option.value === ${JSON.stringify(String(wanted))});
  })()`);
  assert(index >= 0, `Missing option ${wanted} for ${selector}`);
  await click(cdp, selector);
  await key(cdp, "Home", "Home", 36);
  for (let offset = 0; offset < index; offset += 1) await key(cdp, "ArrowDown", "ArrowDown", 40);
  await key(cdp, "Enter", "Enter", 13);
  await sleep(70);
}

async function blockIds(cdp) {
  return evaluate(cdp, "Array.from(document.querySelectorAll('.block[data-id]')).map(el => el.dataset.id)");
}

async function addBlock(cdp, type) {
  const before = new Set(await blockIds(cdp));
  await click(cdp, `[data-action="add"][data-type="${type}"]`);
  const id = (await blockIds(cdp)).find(item => !before.has(item));
  assert(id, `Block ${type} was not added`);
  actions.push({ action: "add", type, id });
  return id;
}

function field(id, name) { return `.block[data-id="${id}"] [data-field="${name}"]`; }

async function setFields(cdp, id, values) {
  for (const [name, setting] of Object.entries(values)) {
    if (setting && Object.prototype.hasOwnProperty.call(setting, "select")) await selectValue(cdp, field(id, name), setting.select);
    else await typeInput(cdp, field(id, name), setting);
    actions.push({ action: "field", id, name, value: setting && setting.select ? setting.select : setting });
  }
}

async function dragInto(cdp, id, parentId) {
  const ok = await evaluate(cdp, `(() => {
    const source = document.querySelector('.block[data-id="${id}"]');
    const target = document.querySelector('.block[data-id="${parentId}"] > .block-body > .nest-area');
    if (!source || !target) return false;
    const transfer = new DataTransfer();
    source.dispatchEvent(new DragEvent("dragstart", {bubbles: true, dataTransfer: transfer}));
    target.dispatchEvent(new DragEvent("dragover", {bubbles: true, dataTransfer: transfer}));
    target.dispatchEvent(new DragEvent("drop", {bubbles: true, dataTransfer: transfer}));
    source.dispatchEvent(new DragEvent("dragend", {bubbles: true, dataTransfer: transfer}));
    return true;
  })()`);
  assert(ok, `Cannot drag ${id} into ${parentId}`);
  actions.push({ action: "drag", id, parentId });
  await sleep(80);
}

async function blockIdByTitle(cdp, title) {
  return evaluate(cdp, `(() => {
    const block = Array.from(document.querySelectorAll('.block[data-id]')).find(el => el.querySelector('.block-title strong')?.textContent === ${JSON.stringify(title)});
    return block ? block.dataset.id : null;
  })()`);
}

async function main() {
  fs.mkdirSync(outputDir, { recursive: true });
  const cdp = await connect();
  try {
    const builderPath = path.resolve(__dirname, "..", "easy_api_main_builder.html");
    const builderUrl = "file:///" + builderPath.replace(/\\/g, "/");
    await cdp.send("Page.navigate", { url: builderUrl });
    for (let attempt = 0; attempt < 50; attempt += 1) {
      if (await evaluate(cdp, "document.readyState === 'complete'")) break;
      await sleep(100);
    }
    await click(cdp, '[data-action="clear"]');
    await click(cdp, '[data-action="standard-structure"]');
    const fastId = await blockIdByTitle(cdp, "快速轮询框");
    const slowId = await blockIdByTitle(cdp, "慢速刷新框");
    assert(fastId && slowId, "Standard loop structure missing");

    const enableId = await addBlock(cdp, "enable");
    await setFields(cdp, enableId, { module: {select: "uart"} });

    const readId = await addBlock(cdp, "read");
    await selectValue(cdp, `.block[data-id="${readId}"] [data-action="read-preset"]`, "uart_text");
    actions.push({ action: "preset", id: readId, value: "uart_text" });
    await setFields(cdp, readId, { varName: "received_text" });
    await dragInto(cdp, readId, fastId);

    const numberId = await addBlock(cdp, "numberop");
    await setFields(cdp, numberId, { numberTarget: "product", numberLeftMode: {select: "number"}, numberLeft: "7", numberOperator: {select: "*"}, numberRight: "6" });
    await dragInto(cdp, numberId, slowId);

    const mathId = await addBlock(cdp, "mathop");
    await setFields(cdp, mathId, { mathTarget: "root_value", mathOperator: {select: "sqrt"}, mathValueMode: {select: "number"}, mathValue: "81" });
    await dragInto(cdp, mathId, slowId);

    const logicId = await addBlock(cdp, "logicop");
    await setFields(cdp, logicId, { logicTarget: "large_value", logicOperator: {select: ">"}, logicLeftMode: {select: "var"}, logicLeft: "product", logicRightMode: {select: "number"}, logicRight: "10" });
    await dragInto(cdp, logicId, slowId);

    const textId = await addBlock(cdp, "textop");
    await setFields(cdp, textId, { textTarget: "contains_ok", textOperator: {select: "contains"}, textLeftMode: {select: "text"}, textLeft: "UniKnect", textRightMode: {select: "text"}, textRight: "knect" });
    await dragInto(cdp, textId, slowId);

    const ifId = await addBlock(cdp, "if");
    await setFields(cdp, ifId, { conditionMode: {select: "compare"}, conditionVar: "received_text", conditionValueMode: {select: "none"}, conditionOperator: {select: "!="} });
    await dragInto(cdp, ifId, fastId);

    const code = await evaluate(cdp, "document.getElementById('codePreview').textContent");
    const expected = [
      "api.uart(1)",
      "received_text = api.readuarttext()",
      'product = api.yunsuan(7, "*", 6)',
      'root_value = api.shuxue("sqrt", 81)',
      'large_value = api.bijiao(product, ">", 10)',
      'contains_ok = api.wenbenbaohan("UniKnect", "knect")',
      "if received_text is not None:",
    ];
    expected.forEach(line => assert(code.includes(line), `Generated code missing: ${line}`));
    const optionValues = async selector => evaluate(cdp, `Array.from(document.querySelector(${JSON.stringify(selector)}).options).map(option => option.value)`);
    assert(JSON.stringify(await optionValues(field(numberId, "numberOperator"))) === JSON.stringify(["+","-","*","/","//","%","**","random"]), "Number operator options incomplete");
    assert(JSON.stringify(await optionValues(field(mathId, "mathOperator"))) === JSON.stringify(["round","abs","floor","ceil","sqrt","sin","cos","tan","asin","acos","atan","ln","log10","exp","pow10"]), "Math operator options incomplete");
    assert(JSON.stringify(await optionValues(field(logicId, "logicOperator"))) === JSON.stringify(["==","!=",">",">=","<","<=","and","or","not"]), "Logic operator options incomplete");
    assert(JSON.stringify(await optionValues(field(textId, "textOperator"))) === JSON.stringify(["length","letter","contains","to_number","to_text"]), "Text operator options incomplete");
    const hasLegacyOption = await evaluate(cdp, "Array.from(document.querySelectorAll('option')).some(option => option.value === 'hasdata')");
    assert(!hasLegacyOption, "Legacy hasdata option is still visible");

    await evaluate(cdp, "document.getElementById('workspaceViewport').scrollLeft = 0; document.getElementById('workspaceViewport').scrollTop = 0");
    await click(cdp, '[data-action="view-reset"]');
    for (let move = 0; move < 6; move += 1) await click(cdp, '[data-action="view-left"]');

    const screenshot = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
    fs.writeFileSync(path.join(outputDir, "operator_builder.png"), Buffer.from(screenshot.data, "base64"));
    fs.writeFileSync(path.join(outputDir, "generated_main.py"), code, "utf8");
    fs.writeFileSync(path.join(outputDir, "browser_actions.json"), JSON.stringify(actions, null, 2) + "\n", "utf8");
    console.log(`BROWSER_OPERATOR_PASS actions=${actions.length}`);
  } finally {
    cdp.close();
  }
}

main().catch(error => {
  console.error(error.stack || error);
  process.exit(1);
});
