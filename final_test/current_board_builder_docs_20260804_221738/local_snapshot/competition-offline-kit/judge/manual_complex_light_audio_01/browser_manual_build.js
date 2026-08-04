const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");

const port = Number(process.argv[2] || 9222);
const outputDir = path.resolve(process.argv[3] || __dirname);
const actions = [];
let sequence = 1;

function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
function record(action, detail) { actions.push({ sequence: sequence++, action, detail }); }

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
        if (!message.id || !this.pending.has(message.id)) return;
        const pending = this.pending.get(message.id);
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
  for (let attempt = 0; attempt < 40; attempt += 1) {
    try {
      pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      if (pages.length) break;
    } catch (_) {}
    await sleep(250);
  }
  const page = pages.find(item => item.type === "page");
  if (!page) throw new Error("Chrome CDP page not found");
  const cdp = new Cdp(page.webSocketDebuggerUrl);
  await cdp.open();
  await cdp.send("Runtime.enable");
  await cdp.send("Page.enable");
  await cdp.send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: outputDir });
  return cdp;
}

async function value(cdp, expression) {
  const result = await cdp.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text || "browser evaluation failed");
  return result.result.value;
}

async function center(cdp, selector) {
  const expression = `(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) throw new Error("Missing element: " + ${JSON.stringify(selector)});
    el.scrollIntoView({block: "center", inline: "center"});
    const r = el.getBoundingClientRect();
    return {x: r.left + r.width / 2, y: r.top + Math.min(r.height / 2, 18)};
  })()`;
  return value(cdp, expression);
}

async function click(cdp, selector) {
  const point = await center(cdp, selector);
  await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: point.x, y: point.y, button: "left", clickCount: 1 });
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: point.x, y: point.y, button: "left", clickCount: 1 });
  await sleep(35);
}

async function key(cdp, keyName, code, virtualKeyCode, modifiers = 0) {
  await cdp.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: keyName, code, windowsVirtualKeyCode: virtualKeyCode, modifiers });
  await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key: keyName, code, windowsVirtualKeyCode: virtualKeyCode, modifiers });
}

async function typeInput(cdp, selector, text) {
  await click(cdp, selector);
  await cdp.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "Control", code: "ControlLeft", windowsVirtualKeyCode: 17, modifiers: 2 });
  await key(cdp, "a", "KeyA", 65, 2);
  await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Control", code: "ControlLeft", windowsVirtualKeyCode: 17 });
  await cdp.send("Input.insertText", { text: String(text) });
  await sleep(30);
}

async function selectValue(cdp, selector, wanted) {
  const optionIndex = await value(cdp, `(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) throw new Error("Missing select");
    return Array.from(el.options).findIndex(option => option.value === ${JSON.stringify(String(wanted))});
  })()`);
  if (optionIndex < 0) throw new Error(`Option ${wanted} missing for ${selector}`);
  await click(cdp, selector);
  await key(cdp, "Home", "Home", 36);
  for (let index = 0; index < optionIndex; index += 1) await key(cdp, "ArrowDown", "ArrowDown", 40);
  await key(cdp, "Enter", "Enter", 13);
  await sleep(60);
}

async function currentBlockIds(cdp) {
  return value(cdp, `Array.from(document.querySelectorAll('.block[data-id]')).map(el => el.dataset.id)`);
}

async function addFromPalette(cdp, selector, label) {
  const before = new Set(await currentBlockIds(cdp));
  await click(cdp, selector);
  const after = await currentBlockIds(cdp);
  const id = after.find(item => !before.has(item));
  if (!id) throw new Error(`No root block added for ${label}`);
  record("添加积木", `${label} -> ${id}`);
  return id;
}

function blockField(id, field) {
  return `.block[data-id="${id}"] [data-field="${field}"]`;
}

async function configure(cdp, id, fields) {
  for (const [field, setting] of Object.entries(fields)) {
    const selector = blockField(id, field);
    if (setting && setting.select) await selectValue(cdp, selector, setting.select);
    else await typeInput(cdp, selector, setting);
    record("设置字段", `${id}.${field}=${setting && setting.select ? setting.select : setting}`);
  }
}

async function dragInto(cdp, id, parentId) {
  const sourceSelector = `.block[data-id="${id}"]`;
  const targetSelector = `.block[data-id="${parentId}"] > .block-body > .nest-area`;
  const ok = await value(cdp, `(() => {
    const source = document.querySelector(${JSON.stringify(sourceSelector)});
    const target = document.querySelector(${JSON.stringify(targetSelector)});
    if (!source || !target) return false;
    const transfer = new DataTransfer();
    source.dispatchEvent(new DragEvent("dragstart", {bubbles: true, cancelable: true, dataTransfer: transfer}));
    target.dispatchEvent(new DragEvent("dragover", {bubbles: true, cancelable: true, dataTransfer: transfer}));
    target.dispatchEvent(new DragEvent("drop", {bubbles: true, cancelable: true, dataTransfer: transfer}));
    source.dispatchEvent(new DragEvent("dragend", {bubbles: true, cancelable: true, dataTransfer: transfer}));
    return true;
  })()`);
  if (!ok) throw new Error(`Cannot drag ${id} into ${parentId}`);
  await sleep(60);
  record("拖拽嵌套", `${id} -> ${parentId}`);
}

async function addGeneric(cdp, type, fields = {}, parentId = null) {
  const id = await addFromPalette(cdp, `[data-action="add"][data-type="${type}"]`, type);
  await configure(cdp, id, fields);
  if (parentId) await dragInto(cdp, id, parentId);
  return id;
}

async function addEnable(cdp, module) {
  return addFromPalette(cdp, `[data-action="add-enable"][data-module="${module}"]`, `启用 ${module}`);
}

async function selectAction(cdp, id, action, valueName) {
  await selectValue(cdp, `.block[data-id="${id}"] [data-action="${action}"]`, valueName);
  record("选择预设", `${id}.${action}=${valueName}`);
}

async function addRead(cdp, preset, variable, parentId) {
  const id = await addGeneric(cdp, "read");
  await selectAction(cdp, id, "read-preset", preset);
  if (variable) await configure(cdp, id, { varName: variable });
  if (parentId) await dragInto(cdp, id, parentId);
  return id;
}

async function addParam(cdp, preset, fields, parentId) {
  const id = await addGeneric(cdp, "paramapi");
  await selectAction(cdp, id, "param-api-preset", preset);
  await configure(cdp, id, fields || {});
  if (parentId) await dragInto(cdp, id, parentId);
  return id;
}

async function addSerialVariable(cdp, variable, parentId) {
  return addGeneric(cdp, "serial", {
    serialIsVar: { select: "true" },
    serialText: variable,
  }, parentId);
}

async function addLcdVariable(cdp, variable, row, parentId) {
  return addGeneric(cdp, "lcd", {
    row: String(row),
    col: "0",
    lcdIsVar: { select: "true" },
    lcdText: variable,
  }, parentId);
}

async function addJoin(cdp, target, items, parentId) {
  const fields = { joinTarget: target };
  for (let index = 0; index < 6; index += 1) {
    const item = items[index] || { mode: "text", value: "" };
    fields[`joinMode${index + 1}`] = { select: item.mode };
    fields[`joinValue${index + 1}`] = item.value;
  }
  return addGeneric(cdp, "join", fields, parentId);
}

async function addCondition(cdp, mode, fields, parentId = null) {
  const id = await addGeneric(cdp, "if", { conditionMode: { select: mode }, ...fields });
  if (parentId) await dragInto(cdp, id, parentId);
  return id;
}

async function waitForFile(filePath) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (fs.existsSync(filePath) && fs.statSync(filePath).size > 0) return;
    await sleep(100);
  }
  throw new Error(`Download timed out: ${filePath}`);
}

async function build(cdp) {
  await click(cdp, '[data-action="clear"]');
  record("清空模板", "从空白工作区开始");
  await typeInput(cdp, "#buttonPollMs", "20");
  await typeInput(cdp, "#sensorRefreshMs", "500");
  await typeInput(cdp, "#defaultDigits", "2");
  record("设置全局参数", "BUTTON_POLL_MS=20, SENSOR_REFRESH_MS=500, digits=2, UART2=115200");

  for (const module of ["anjian", "guangmin", "wenhumi", "lcd", "uart", "ble", "cunchu", "yinpin"]) {
    await addEnable(cdp, module);
  }

  const initialValues = [
    ["light_percent", "number", "0"], ["light_text", "text", ""],
    ["wendu", "number", "0"], ["wendu_text", "text", ""],
    ["shidu", "number", "0"], ["shidu_text", "text", ""],
    ["key_event", "none", ""], ["light_records", "list", ""],
    ["record_count", "number", "0"], ["dark_announced", "bool", "false"],
    ["sorted_values", "list", ""], ["sorted_text", "text", ""],
    ["saved_text", "text", ""], ["saved_message", "text", ""],
    ["sensor_message", "text", ""], ["light_line", "text", ""],
    ["temp_line", "text", ""], ["humi_line", "text", ""],
  ];
  for (const [name, type, initial] of initialValues) {
    await addGeneric(cdp, "varinit", { initName: name, initType: { select: type }, initValue: initial });
  }

  const fast = await addGeneric(cdp, "fastloop");
  await addRead(cdp, "light_percent", "light_percent", fast);
  await addRead(cdp, "button", "key_event", fast);
  const updateAudio = await addFromPalette(cdp, '[data-action="add-api"][data-api="updateaudio"]', "api.updateaudio");
  await dragInto(cdp, updateAudio, fast);

  await addRead(cdp, "uart_text", "uart_received_text", fast);
  const uartReceiveIf = await addCondition(cdp, "compare", {
    conditionVar: "uart_received_text", conditionValueMode: { select: "none" }, conditionOperator: { select: "!=" },
  });
  await addJoin(cdp, "uart_lcd_message", [
    { mode: "text", value: "UART:" }, { mode: "var", value: "uart_received_text" },
  ], uartReceiveIf);
  await addParam(cdp, "lcd_temp_var", { paramA: "uart_lcd_message", paramB: "10000", paramC: "0" }, uartReceiveIf);
  await dragInto(cdp, uartReceiveIf, fast);

  await addRead(cdp, "ble_data", "ble_received_text", fast);
  const bleReceiveIf = await addCondition(cdp, "compare", {
    conditionVar: "ble_received_text", conditionValueMode: { select: "none" }, conditionOperator: { select: "!=" },
  });
  await addJoin(cdp, "ble_lcd_message", [
    { mode: "text", value: "BLE:" }, { mode: "var", value: "ble_received_text" },
  ], bleReceiveIf);
  await addParam(cdp, "lcd_temp_var", { paramA: "ble_lcd_message", paramB: "10000", paramC: "0" }, bleReceiveIf);
  await dragInto(cdp, bleReceiveIf, fast);

  const userIf = await addCondition(cdp, "keyevent", {
    conditionEventVar: "key_event", conditionKey1: { select: "user" }, conditionEvent: { select: "press" },
  });
  await addGeneric(cdp, "listappend", {
    appendTarget: "light_records", appendValueMode: { select: "var" }, appendValue: "light_percent",
  }, userIf);
  await addGeneric(cdp, "changevar", { changeTarget: "record_count", changeAmount: "1" }, userIf);
  const tenIf = await addCondition(cdp, "compare", {
    conditionVar: "record_count", conditionOperator: { select: ">=" }, conditionValueMode: { select: "number" }, conditionValue: "10",
  });
  await addGeneric(cdp, "sort", {
    sortTarget: "sorted_values", sortSourceMode: { select: "var" }, sortSource: "light_records", sortReverse: { select: "false" },
  }, tenIf);
  await addJoin(cdp, "sorted_text", [
    { mode: "text", value: "" }, { mode: "var", value: "sorted_values" },
  ], tenIf);
  await addParam(cdp, "file_write_var", { paramA: "SD:light_sorted.txt", paramB: "sorted_text" }, tenIf);
  await addGeneric(cdp, "setvar", { setTarget: "record_count", setValueMode: { select: "number" }, setValue: "0" }, tenIf);
  await addGeneric(cdp, "setvar", { setTarget: "light_records", setValueMode: { select: "list" }, setValue: "" }, tenIf);
  await dragInto(cdp, tenIf, userIf);
  await dragInto(cdp, userIf, fast);

  const centerIf = await addCondition(cdp, "keyevent", {
    conditionEventVar: "key_event", conditionKey1: { select: "center" }, conditionEvent: { select: "press" },
  });
  await addParam(cdp, "file_read", { paramOutputVar: "saved_text", paramA: "SD:light_sorted.txt", paramB: "1024" }, centerIf);
  await addJoin(cdp, "saved_message", [
    { mode: "text", value: "SORTED:" }, { mode: "var", value: "saved_text" },
  ], centerIf);
  await addSerialVariable(cdp, "saved_message", centerIf);
  await addGeneric(cdp, "serial", { serialIsVar: { select: "false" }, serialText: "\\r\\n" }, centerIf);
  await addParam(cdp, "ble_send_var", { paramA: "saved_message" }, centerIf);
  await addParam(cdp, "lcd_temp_var", { paramA: "saved_message", paramB: "10000", paramC: "0" }, centerIf);
  await dragInto(cdp, centerIf, fast);

  const recordIf = await addCondition(cdp, "keyeither", {
    conditionEventVar: "key_event", conditionKey1: { select: "left" }, conditionKey2: { select: "right" }, conditionEvent: { select: "press" },
  });
  await addParam(cdp, "record_timed", { paramA: "SD:light_record.wav", paramB: "10000" }, recordIf);
  await dragInto(cdp, recordIf, fast);

  const playIf = await addCondition(cdp, "keyeither", {
    conditionEventVar: "key_event", conditionKey1: { select: "up" }, conditionKey2: { select: "down" }, conditionEvent: { select: "press" },
  });
  await addParam(cdp, "play_audio_nowait", { paramA: "SD:light_record.wav" }, playIf);
  await dragInto(cdp, playIf, fast);

  const slow = await addGeneric(cdp, "slowloop");
  await addRead(cdp, "temperature", "wendu", slow);
  await addRead(cdp, "humidity", "shidu", slow);
  await addGeneric(cdp, "format", { sourceName: "light_percent", targetName: "light_text", blockDigits: "2" }, slow);
  await addGeneric(cdp, "format", { sourceName: "wendu", targetName: "wendu_text", blockDigits: "2" }, slow);
  await addGeneric(cdp, "format", { sourceName: "shidu", targetName: "shidu_text", blockDigits: "2" }, slow);
  await addJoin(cdp, "sensor_message", [
    { mode: "text", value: "Light:" }, { mode: "var", value: "light_text" },
    { mode: "text", value: "% T:" }, { mode: "var", value: "wendu_text" },
    { mode: "text", value: " H:" }, { mode: "var", value: "shidu_text" },
  ], slow);
  await addSerialVariable(cdp, "sensor_message", slow);
  await addGeneric(cdp, "serial", { serialIsVar: { select: "false" }, serialText: "\\r\\n" }, slow);
  await addParam(cdp, "ble_send_var", { paramA: "sensor_message" }, slow);

  const darkIf = await addCondition(cdp, "compare", {
    conditionVar: "light_percent", conditionOperator: { select: ">" }, conditionValueMode: { select: "number" }, conditionValue: "50",
  });
  const firstDarkIf = await addCondition(cdp, "compare", {
    conditionVar: "dark_announced", conditionOperator: { select: "==" }, conditionValueMode: { select: "bool" }, conditionValue: "false",
  });
  await addParam(cdp, "tts_say_nowait", { paramA: "光线暗" }, firstDarkIf);
  await addGeneric(cdp, "setvar", { setTarget: "dark_announced", setValueMode: { select: "bool" }, setValue: "true" }, firstDarkIf);
  await dragInto(cdp, firstDarkIf, darkIf);
  await dragInto(cdp, darkIf, slow);

  const brightIf = await addCondition(cdp, "compare", {
    conditionVar: "light_percent", conditionOperator: { select: "<=" }, conditionValueMode: { select: "number" }, conditionValue: "50",
  });
  await addGeneric(cdp, "setvar", { setTarget: "dark_announced", setValueMode: { select: "bool" }, setValue: "false" }, brightIf);
  await dragInto(cdp, brightIf, slow);

  await addJoin(cdp, "light_line", [
    { mode: "text", value: "Light:" }, { mode: "var", value: "light_text" }, { mode: "text", value: "%" },
  ], slow);
  await addJoin(cdp, "temp_line", [
    { mode: "text", value: "Temp:" }, { mode: "var", value: "wendu_text" }, { mode: "text", value: " C" },
  ], slow);
  await addJoin(cdp, "humi_line", [
    { mode: "text", value: "Humi:" }, { mode: "var", value: "shidu_text" }, { mode: "text", value: "%" },
  ], slow);
  const lcdIf = await addCondition(cdp, "lcdinactive", {});
  await addLcdVariable(cdp, "light_line", 0, lcdIf);
  await addLcdVariable(cdp, "temp_line", 1, lcdIf);
  await addLcdVariable(cdp, "humi_line", 2, lcdIf);
  await dragInto(cdp, lcdIf, slow);
  await dragInto(cdp, slow, fast);

  const code = await value(cdp, "document.querySelector('#codePreview').textContent");
  record("读取预览", `${code.split("\n").length} lines`);
  await click(cdp, '[data-action="download"]');
  record("下载", "main.py");
  await waitForFile(path.join(outputDir, "main.py"));
  await click(cdp, '[data-action="download-html"]');
  record("下载", "easy_api_main_builder_configured.html");
  await waitForFile(path.join(outputDir, "easy_api_main_builder_configured.html"));

  const diskCode = fs.readFileSync(path.join(outputDir, "main.py"), "utf8");
  if (diskCode !== code) throw new Error("Downloaded main.py does not match visible preview");
  const screenshot = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  fs.writeFileSync(path.join(outputDir, "configured_builder.png"), Buffer.from(screenshot.data, "base64"));
  fs.writeFileSync(path.join(outputDir, "browser_action_log.json"), JSON.stringify(actions, null, 2) + "\n", "utf8");
  console.log(`BROWSER_BUILD_PASS blocks=${await value(cdp, "document.querySelectorAll('.block').length")} actions=${actions.length}`);
}

async function verifyConfigured(cdp) {
  const configuredPath = path.join(outputDir, "easy_api_main_builder_configured.html");
  await cdp.send("Page.navigate", { url: pathToFileURL(configuredPath).href });
  for (let attempt = 0; attempt < 100; attempt += 1) {
    const ready = await value(cdp, "document.readyState === 'complete' && !!document.querySelector('#status')");
    if (ready) break;
    await sleep(100);
  }
  const status = await value(cdp, "document.querySelector('#status').textContent");
  const code = await value(cdp, "document.querySelector('#codePreview').textContent");
  const blockCount = await value(cdp, "document.querySelectorAll('.block').length");
  const diskCode = fs.readFileSync(path.join(outputDir, "main.py"), "utf8");
  const result = { status, blockCount, codeMatchesDownloadedMain: code === diskCode };
  fs.writeFileSync(path.join(outputDir, "configured_restore_verification.json"), JSON.stringify(result, null, 2) + "\n", "utf8");
  if (!status.includes("已恢复") || blockCount !== 81 || code !== diskCode) {
    throw new Error(`Configured HTML restore failed: ${JSON.stringify(result)}`);
  }
  console.log(`CONFIGURED_RESTORE_PASS blocks=${blockCount} code_match=true`);
}

(async () => {
  const cdp = await connect();
  try {
    if (process.argv[4] === "verify") await verifyConfigured(cdp);
    else await build(cdp);
  } catch (error) {
    fs.writeFileSync(path.join(outputDir, "browser_action_log.json"), JSON.stringify({ actions, error: error.stack }, null, 2) + "\n", "utf8");
    throw error;
  } finally {
    cdp.close();
  }
})().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
