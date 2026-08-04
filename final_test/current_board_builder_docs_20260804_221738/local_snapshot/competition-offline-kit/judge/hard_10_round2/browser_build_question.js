const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { pathToFileURL } = require("url");

// This driver is deliberately limited to browser UI operations. It never
// accesses the builder's `blocks` variable and never writes main.py itself.
const question = String(process.argv[2] || "q01").toLowerCase();
const port = Number(process.argv[3] || 9333);
const outputDir = path.resolve(__dirname, question);
const builderPath = path.resolve(__dirname, "..", "..", "easy_api_main_builder.html");
const actions = [];
let sequence = 1;

function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
function log(action, detail) { actions.push({ sequence: sequence++, action, detail }); }
function hash(text) { return crypto.createHash("sha256").update(text).digest("hex"); }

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
  for (let attempt = 0; attempt < 80; attempt += 1) {
    try {
      pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      if (pages.length) break;
    } catch (_) {}
    await sleep(250);
  }
  const page = pages.find(item => item.type === "page");
  if (!page) throw new Error(`Chrome CDP page not found on ${port}`);
  const cdp = new Cdp(page.webSocketDebuggerUrl);
  await cdp.open();
  await cdp.send("Runtime.enable");
  await cdp.send("Page.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
  await cdp.send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: outputDir });
  return cdp;
}

async function value(cdp, expression) {
  const result = await cdp.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text || "browser evaluation failed");
  return result.result.value;
}

async function navigate(cdp, filePath) {
  await cdp.send("Page.navigate", { url: pathToFileURL(filePath).href });
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (await value(cdp, "document.readyState === 'complete' && !!document.querySelector('#codePreview')")) return;
    await sleep(100);
  }
  throw new Error(`Page load timed out: ${filePath}`);
}

async function center(cdp, selector) {
  return value(cdp, `(() => { const el=document.querySelector(${JSON.stringify(selector)}); if(!el) throw new Error('Missing '+${JSON.stringify(selector)}); el.scrollIntoView({block:'center',inline:'center'}); const r=el.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+Math.min(r.height/2,18)}; })()`);
}

async function click(cdp, selector) {
  const point = await center(cdp, selector);
  await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: point.x, y: point.y, button: "left", clickCount: 1 });
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: point.x, y: point.y, button: "left", clickCount: 1 });
  await sleep(30);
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
  await sleep(25);
}

async function selectValue(cdp, selector, wanted) {
  const optionIndex = await value(cdp, `(() => { const el=document.querySelector(${JSON.stringify(selector)}); if(!el) throw new Error('Missing select'); return Array.from(el.options).findIndex(o=>o.value===${JSON.stringify(String(wanted))}); })()`);
  if (optionIndex < 0) throw new Error(`Option ${wanted} missing for ${selector}`);
  await click(cdp, selector);
  await key(cdp, "Home", "Home", 36);
  for (let index = 0; index < optionIndex; index += 1) await key(cdp, "ArrowDown", "ArrowDown", 40);
  await key(cdp, "Enter", "Enter", 13);
  await sleep(45);
}

async function ids(cdp) { return value(cdp, "Array.from(document.querySelectorAll('.block[data-id]')).map(el=>el.dataset.id)"); }
function field(id, name) { return `.block[data-id="${id}"] [data-field="${name}"]`; }

async function addFromPalette(cdp, selector, label) {
  const before = new Set(await ids(cdp));
  await click(cdp, selector);
  const id = (await ids(cdp)).find(item => !before.has(item));
  if (!id) throw new Error(`No block added for ${label}`);
  log("添加积木", `${label} -> ${id}`);
  return id;
}

async function configure(cdp, id, fields) {
  for (const [name, setting] of Object.entries(fields || {})) {
    const selector = field(id, name);
    if (setting && Object.prototype.hasOwnProperty.call(setting, "select")) await selectValue(cdp, selector, setting.select);
    else await typeInput(cdp, selector, setting);
    log("填写或选择", `${id}.${name}=${setting && setting.select !== undefined ? setting.select : setting}`);
  }
}

async function dragInto(cdp, id, parentId) {
  const ok = await value(cdp, `(() => { const source=document.querySelector('.block[data-id="${id}"]'); const target=document.querySelector('.block[data-id="${parentId}"] > .block-body > .nest-area'); if(!source||!target) return false; const dt=new DataTransfer(); source.dispatchEvent(new DragEvent('dragstart',{bubbles:true,cancelable:true,dataTransfer:dt})); target.dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:dt})); target.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:dt})); source.dispatchEvent(new DragEvent('dragend',{bubbles:true,cancelable:true,dataTransfer:dt})); return true; })()`);
  if (!ok) throw new Error(`Cannot drag ${id} into ${parentId}`);
  await sleep(45);
  log("拖拽嵌套", `${id} -> ${parentId}`);
}

async function add(cdp, type, fields = {}, parent = null) {
  const id = await addFromPalette(cdp, `[data-action="add"][data-type="${type}"]`, type);
  await configure(cdp, id, fields);
  if (parent) await dragInto(cdp, id, parent);
  return id;
}

async function enable(cdp, module, fields = {}) {
  const id = await addFromPalette(cdp, `[data-action="add-enable"][data-module="${module}"]`, `启用 ${module}`);
  await configure(cdp, id, fields);
  return id;
}

async function choose(cdp, id, action, wanted) {
  await selectValue(cdp, `.block[data-id="${id}"] [data-action="${action}"]`, wanted);
  log("选择预设", `${id}.${action}=${wanted}`);
}

async function read(cdp, preset, variable, parent) {
  const id = await add(cdp, "read");
  await choose(cdp, id, "read-preset", preset);
  if (variable) await configure(cdp, id, { varName: variable });
  if (parent) await dragInto(cdp, id, parent);
  return id;
}

async function param(cdp, preset, fields, parent) {
  const id = await add(cdp, "paramapi");
  await choose(cdp, id, "param-api-preset", preset);
  await configure(cdp, id, fields);
  if (parent) await dragInto(cdp, id, parent);
  return id;
}

async function api(cdp, name, parent) {
  const id = await addFromPalette(cdp, `[data-action="add-api"][data-api="${name}"]`, `api.${name}`);
  if (parent) await dragInto(cdp, id, parent);
  return id;
}

async function condition(cdp, mode, fields, parent = null, type = "if") {
  const id = await add(cdp, type, { conditionMode: { select: mode }, ...fields });
  if (parent) await dragInto(cdp, id, parent);
  return id;
}

async function action(cdp, preset, parent) {
  const id = await add(cdp, "button");
  await choose(cdp, id, "action-preset", preset);
  if (parent) await dragInto(cdp, id, parent);
  return id;
}

async function serial(cdp, value, isVar, parent) { return add(cdp, "serial", { serialIsVar: { select: String(!!isVar) }, serialText: value }, parent); }
async function lcd(cdp, value, row, parent) { return add(cdp, "lcd", { lcdIsVar: { select: "true" }, lcdText: value, row: String(row), col: "0" }, parent); }
async function format(cdp, source, target, digits, parent) { return add(cdp, "format", { sourceName: source, targetName: target, blockDigits: String(digits) }, parent); }
async function setvar(cdp, target, mode, valueText, parent) { return add(cdp, "setvar", { setTarget: target, setValueMode: { select: mode }, setValue: valueText }, parent); }
async function change(cdp, target, amount, parent) { return add(cdp, "changevar", { changeTarget: target, changeAmount: String(amount) }, parent); }
async function append(cdp, target, mode, valueText, parent) { return add(cdp, "listappend", { appendTarget: target, appendValueMode: { select: mode }, appendValue: valueText }, parent); }

async function join(cdp, target, parts, parent) {
  const fields = { joinTarget: target };
  for (let i = 0; i < 6; i += 1) {
    const part = parts[i] || ["text", ""];
    fields[`joinMode${i + 1}`] = { select: part[0] };
    fields[`joinValue${i + 1}`] = part[1];
  }
  return add(cdp, "join", fields, parent);
}

async function numberop(cdp, target, leftMode, left, operator, rightMode, right, parent) {
  return add(cdp, "numberop", { numberTarget: target, numberLeftMode: { select: leftMode }, numberLeft: left, numberOperator: { select: operator }, numberRightMode: { select: rightMode }, numberRight: right }, parent);
}

async function mathop(cdp, target, operator, mode, input, parent) {
  return add(cdp, "mathop", { mathTarget: target, mathOperator: { select: operator }, mathValueMode: { select: mode }, mathValue: input }, parent);
}

async function textop(cdp, target, operator, leftMode, left, rightMode, right, parent) {
  const fields = { textTarget: target, textOperator: { select: operator }, textLeftMode: { select: leftMode }, textLeft: left };
  if (!["length", "to_number", "to_text"].includes(operator)) {
    fields.textRightMode = { select: rightMode };
    fields.textRight = right;
  }
  return add(cdp, "textop", fields, parent);
}

async function sort(cdp, target, source, reverse, parent) { return add(cdp, "sort", { sortTarget: target, sortSourceMode: { select: "var" }, sortSource: source, sortReverse: { select: String(!!reverse) } }, parent); }
async function stat(cdp, target, fn, source, parent) { return add(cdp, "stat", { statTarget: target, statFunc: { select: fn }, statSourceMode: { select: "var" }, statSource: source }, parent); }

async function initialize(cdp, modules, variables, refresh = 500) {
  await click(cdp, '[data-action="clear"]');
  log("清空工作区", "从原始 HTML 空白状态开始");
  await typeInput(cdp, "#displayCycles", "");
  await typeInput(cdp, "#buttonPollMs", "20");
  await typeInput(cdp, "#sensorRefreshMs", String(refresh));
  await typeInput(cdp, "#defaultDigits", "2");
  await typeInput(cdp, "#uartBaudrate", "115200");
  await typeInput(cdp, "#uartTimeout", "1000");
  log("设置参数", `持续运行，快速20ms，慢速${refresh}ms，UART2 115200`);
  for (const module of modules) {
    if (Array.isArray(module)) await enable(cdp, module[0], module[1]);
    else await enable(cdp, module);
  }
  for (const item of variables) await add(cdp, "varinit", { initName: item[0], initType: { select: item[1] }, initValue: item[2] || "" });
}

async function receiveTemp(cdp, fast, prefix) {
  await read(cdp, "uart_text", "uart_rx", fast);
  const u = await condition(cdp, "compare", { conditionVar: "uart_rx", conditionOperator: { select: "!=" }, conditionValueMode: { select: "none" } });
  await join(cdp, "rx_notice", [["text", "UART:"], ["var", "uart_rx"]], u);
  await param(cdp, "lcd_temp_var", { paramA: "rx_notice", paramB: "10000", paramC: "0" }, u);
  await dragInto(cdp, u, fast);
  await read(cdp, "ble_data", "ble_rx", fast);
  const b = await condition(cdp, "compare", { conditionVar: "ble_rx", conditionOperator: { select: "!=" }, conditionValueMode: { select: "none" } });
  await join(cdp, "rx_notice", [["text", "BLE:"], ["var", "ble_rx"]], b);
  await param(cdp, "lcd_temp_var", { paramA: "rx_notice", paramB: "10000", paramC: "0" }, b);
  await dragInto(cdp, b, fast);
  log("接收路径", `${prefix}: UART2/BLE 新消息临时显示`);
}

async function dualSend(cdp, variable, parent) {
  await serial(cdp, variable, true, parent);
  await serial(cdp, "\\r\\n", false, parent);
  await param(cdp, "ble_send_var", { paramA: variable }, parent);
}

async function addLcdWhenIdle(cdp, variables, slow) {
  const idle = await condition(cdp, "lcdinactive", {});
  for (let row = 0; row < variables.length; row += 1) await lcd(cdp, variables[row], row, idle);
  await dragInto(cdp, idle, slow);
}

async function q01(cdp) {
  await initialize(cdp, ["led","anjian","guangmin","wenhumi","jiasudu","fengmingqi","lcd","uart","ble","cunchu","yinpin"], [
    ["key_event","none"],["samples","list"],["sample_count","number","0"],["alarm","bool","false"],["saved","text"],["rx_notice","text"],["uart_rx","none"],["ble_rx","none"]
  ]);
  const fast = await add(cdp, "fastloop");
  await read(cdp, "light_percent", "light", fast); await read(cdp, "button", "key_event", fast); await api(cdp, "updateaudio", fast); await receiveTemp(cdp, fast, "Q01");
  const user = await condition(cdp, "keyevent", { conditionEventVar: "key_event", conditionKey1: { select: "user" }, conditionEvent: { select: "press" } });
  await append(cdp, "samples", "var", "light", user); await change(cdp, "sample_count", 1, user);
  const full = await condition(cdp, "compare", { conditionVar: "sample_count", conditionOperator: { select: ">=" }, conditionValueMode: { select: "number" }, conditionValue: "10" });
  await sort(cdp, "ordered", "samples", false, full); await stat(cdp, "minimum", "zuixiao", "samples", full); await stat(cdp, "maximum", "zuidazhi", "samples", full); await stat(cdp, "average", "pingjunzhi", "samples", full);
  await format(cdp, "minimum", "min_text", 2, full); await format(cdp, "maximum", "max_text", 2, full); await format(cdp, "average", "avg_text", 2, full);
  await join(cdp, "saved", [["text","SORT:"],["var","ordered"],["text"," MIN:"],["var","min_text"],["text"," MAX/AVG:"],["var","max_text"]], full);
  await param(cdp, "file_write_var", { paramA: "SD:q01_env.txt", paramB: "saved" }, full); await dualSend(cdp, "saved", full); await setvar(cdp, "samples", "list", "", full); await setvar(cdp, "sample_count", "number", "0", full);
  await dragInto(cdp, full, user); await dragInto(cdp, user, fast);
  const center = await condition(cdp, "keyevent", { conditionEventVar: "key_event", conditionKey1: { select: "center" }, conditionEvent: { select: "press" } });
  await param(cdp, "file_read", { paramOutputVar: "saved", paramA: "SD:q01_env.txt", paramB: "1024" }, center); await dualSend(cdp, "saved", center); await param(cdp, "lcd_temp_var", { paramA: "saved", paramB: "10000", paramC: "0" }, center); await dragInto(cdp, center, fast);
  const record = await condition(cdp, "keyeither", { conditionEventVar: "key_event", conditionKey1: { select: "left" }, conditionKey2: { select: "right" }, conditionEvent: { select: "press" } }); await param(cdp, "record_timed", { paramA: "SD:q01.wav", paramB: "5000" }, record); await dragInto(cdp, record, fast);
  const play = await condition(cdp, "keyeither", { conditionEventVar: "key_event", conditionKey1: { select: "up" }, conditionKey2: { select: "down" }, conditionEvent: { select: "press" } }); await param(cdp, "play_audio_nowait", { paramA: "SD:q01.wav" }, play); await dragInto(cdp, play, fast);
  const slow = await add(cdp, "slowloop");
  for (const [p,v] of [["temperature","temp"],["humidity","humi"],["axis_x","x"],["axis_y","y"],["axis_z","z"]]) await read(cdp,p,v,slow);
  for (const v of ["light","temp","humi","x","y","z"]) await format(cdp,v,`${v}_text`,2,slow);
  await join(cdp,"line_env",[["text","L:"],["var","light_text"],["text"," T:"],["var","temp_text"],["text"," H:"],["var","humi_text"]],slow);
  await join(cdp,"line_xyz",[["text","X:"],["var","x_text"],["text"," Y:"],["var","y_text"],["text"," Z:"],["var","z_text"]],slow); await dualSend(cdp,"line_env",slow); await dualSend(cdp,"line_xyz",slow);
  const dark = await condition(cdp,"compare",{conditionVar:"light",conditionOperator:{select:">"},conditionValueMode:{select:"number"},conditionValue:"50"}); const first = await condition(cdp,"compare",{conditionVar:"alarm",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"false"}); await action(cdp,"red_on",first); await action(cdp,"beep",first); await param(cdp,"tts_say_nowait",{paramA:"LIGHT ALARM"},first); await setvar(cdp,"alarm","bool","true",first); await dragInto(cdp,first,dark); await dragInto(cdp,dark,slow);
  const clear = await condition(cdp,"compare",{conditionVar:"light",conditionOperator:{select:"<="},conditionValueMode:{select:"number"},conditionValue:"50"}); await action(cdp,"red_off",clear); await setvar(cdp,"alarm","bool","false",clear); await dragInto(cdp,clear,slow);
  await addLcdWhenIdle(cdp,["line_env","line_xyz","saved"],slow); await dragInto(cdp,slow,fast);
}

async function q02(cdp) {
  await initialize(cdp,["led","anjian","jiasudu","gpio","pwm","fengmingqi","lcd","uart","ble","cunchu","yinpin"],[["key_event","none"],["totals","list"],["count","number","0"],["alarm","bool","false"],["uart_rx","none"],["ble_rx","none"],["reset_cmd","bool","false"],["saved","text"]]);
  const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await read(cdp,"uart_text","uart_rx",fast); await read(cdp,"ble_data","ble_rx",fast); await api(cdp,"updateaudio",fast);
  await textop(cdp,"uart_reset","contains","var","uart_rx","text","RESET",fast); await textop(cdp,"ble_reset","contains","var","ble_rx","text","RESET",fast); await add(cdp,"logicop",{logicTarget:"reset_cmd",logicLeftMode:{select:"var"},logicLeft:"uart_reset",logicOperator:{select:"or"},logicRightMode:{select:"var"},logicRight:"ble_reset"},fast);
  const reset=await condition(cdp,"compare",{conditionVar:"reset_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await setvar(cdp,"totals","list","",reset); await setvar(cdp,"count","number","0",reset); await setvar(cdp,"alarm","bool","false",reset); await action(cdp,"led_off",reset); await param(cdp,"pwm_stop",{},reset); await join(cdp,"notice",[["text","Q02 RESET"]],reset); await param(cdp,"lcd_temp_var",{paramA:"notice",paramB:"10000",paramC:"0"},reset); await dragInto(cdp,reset,fast);
  const user=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"user"},conditionEvent:{select:"press"}}); await append(cdp,"totals","var","total",user); await change(cdp,"count",1,user); const eight=await condition(cdp,"compare",{conditionVar:"count",conditionOperator:{select:">="},conditionValueMode:{select:"number"},conditionValue:"8"}); await sort(cdp,"ordered","totals",true,eight); await join(cdp,"saved",[["text","TILT:"],["var","ordered"]],eight); await param(cdp,"file_write_var",{paramA:"SD:q02_tilt.txt",paramB:"saved"},eight); await setvar(cdp,"totals","list","",eight); await setvar(cdp,"count","number","0",eight); await dragInto(cdp,eight,user); await dragInto(cdp,user,fast);
  const center=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"center"},conditionEvent:{select:"press"}}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q02_tilt.txt",paramB:"1024"},center); await dualSend(cdp,"saved",center); await dragInto(cdp,center,fast);
  const slow=await add(cdp,"slowloop"); for(const [p,v] of [["axis_x","x"],["axis_y","y"],["axis_z","z"]]) await read(cdp,p,v,slow); for(const v of ["x","y","z"]) await mathop(cdp,`abs_${v}`,"abs","var",v,slow); await numberop(cdp,"xy","var","abs_x","+","var","abs_y",slow); await numberop(cdp,"total","var","xy","+","var","abs_z",slow); for(const v of ["x","y","z","total"]) await format(cdp,v,`${v}_text`,2,slow); await join(cdp,"line_xyz",[["text","X:"],["var","x_text"],["text"," Y:"],["var","y_text"],["text"," Z:"],["var","z_text"]],slow); await join(cdp,"line_total",[["text","TOTAL:"],["var","total_text"]],slow); await dualSend(cdp,"line_xyz",slow); await dualSend(cdp,"line_total",slow);
  const high=await condition(cdp,"compare",{conditionVar:"total",conditionOperator:{select:">"},conditionValueMode:{select:"number"},conditionValue:"2.5"}); const first=await condition(cdp,"compare",{conditionVar:"alarm",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"false"}); await param(cdp,"pwm_start",{paramA:"D3",paramB:"2000",paramC:"80"},first); await action(cdp,"red_on",first); await action(cdp,"beep",first); await param(cdp,"tts_say_nowait",{paramA:"TILT ALARM"},first); await param(cdp,"file_write",{paramA:"SD:q02_alarm.txt",paramB:"TILT"},first); await setvar(cdp,"alarm","bool","true",first); await dragInto(cdp,first,high); await dragInto(cdp,high,slow);
  const low=await condition(cdp,"compare",{conditionVar:"total",conditionOperator:{select:"<"},conditionValueMode:{select:"number"},conditionValue:"1.2"}); await param(cdp,"pwm_stop",{},low); await action(cdp,"red_off",low); await setvar(cdp,"alarm","bool","false",low); await dragInto(cdp,low,slow); await addLcdWhenIdle(cdp,["line_xyz","line_total","saved"],slow); await dragInto(cdp,slow,fast);
}

async function q03(cdp) {
  await initialize(cdp,["led","anjian","guangmin","wenhumi","i2c","spi","gpio","pwm","fengmingqi","lcd","uart","ble","cunchu","yinpin","lte"],[["key_event","none"],["temps","list"],["count","number","0"],["dry_alarm","bool","false"],["uart_rx","none"],["ble_rx","none"],["status_cmd","bool","false"],["saved","text"]]);
  const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await read(cdp,"uart_text","uart_rx",fast); await read(cdp,"ble_data","ble_rx",fast); await api(cdp,"updateaudio",fast); await textop(cdp,"u_status","contains","var","uart_rx","text","STATUS",fast); await textop(cdp,"b_status","contains","var","ble_rx","text","STATUS",fast); await add(cdp,"logicop",{logicTarget:"status_cmd",logicLeftMode:{select:"var"},logicLeft:"u_status",logicOperator:{select:"or"},logicRightMode:{select:"var"},logicRight:"b_status"},fast); const status=await condition(cdp,"compare",{conditionVar:"status_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"lcd_temp_var",{paramA:"summary",paramB:"10000",paramC:"0"},status); await dualSend(cdp,"summary",status); await dragInto(cdp,status,fast);
  const user=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"user"},conditionEvent:{select:"press"}}); await append(cdp,"temps","var","temp",user); await change(cdp,"count",1,user); const full=await condition(cdp,"compare",{conditionVar:"count",conditionOperator:{select:">="},conditionValueMode:{select:"number"},conditionValue:"10"}); await stat(cdp,"temp_avg","pingjunzhi","temps",full); await format(cdp,"temp_avg","temp_avg_text",2,full); await join(cdp,"saved",[["text","TEMP AVG:"],["var","temp_avg_text"]],full); await param(cdp,"file_write_var",{paramA:"SD:q03_temp.txt",paramB:"saved"},full); await setvar(cdp,"temps","list","",full); await setvar(cdp,"count","number","0",full); await dragInto(cdp,full,user); await dragInto(cdp,user,fast); const center=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"center"},conditionEvent:{select:"press"}}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q03_temp.txt",paramB:"256"},center); await dualSend(cdp,"saved",center); await dragInto(cdp,center,fast);
  const slow=await add(cdp,"slowloop"); await read(cdp,"light_percent","light",slow); await read(cdp,"temperature","temp",slow); await read(cdp,"humidity","humi",slow); await read(cdp,"lte","lte_info",slow); await param(cdp,"i2c_scan",{paramOutputVar:"i2c_addrs"},slow); await param(cdp,"spi_send",{paramOutputVar:"spi_result",paramA:"Q03"},slow); for(const v of ["light","temp","humi"]) await format(cdp,v,`${v}_text`,2,slow); await join(cdp,"summary",[["text","L:"],["var","light_text"],["text"," T:"],["var","temp_text"],["text"," H:"],["var","humi_text"]],slow); await join(cdp,"bus_line",[["text","I2C:"],["var","i2c_addrs"],["text"," SPI:"],["var","spi_result"]],slow); await dualSend(cdp,"summary",slow); await dualSend(cdp,"bus_line",slow);
  const hot=await condition(cdp,"compare",{conditionVar:"temp",conditionOperator:{select:">"},conditionValueMode:{select:"number"},conditionValue:"30"}); await param(cdp,"pwm_start",{paramA:"D3",paramB:"3000",paramC:"70"},hot); await dragInto(cdp,hot,slow); const cool=await condition(cdp,"compare",{conditionVar:"temp",conditionOperator:{select:"<"},conditionValueMode:{select:"number"},conditionValue:"27"}); await param(cdp,"pwm_stop",{},cool); await dragInto(cdp,cool,slow);
  const dry=await condition(cdp,"compare",{conditionVar:"humi",conditionOperator:{select:"<"},conditionValueMode:{select:"number"},conditionValue:"40"}); const first=await condition(cdp,"compare",{conditionVar:"dry_alarm",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"false"}); await action(cdp,"green_on",first); await param(cdp,"tts_say_nowait",{paramA:"LOW HUMIDITY"},first); await setvar(cdp,"dry_alarm","bool","true",first); await dragInto(cdp,first,dry); await dragInto(cdp,dry,slow); const wet=await condition(cdp,"compare",{conditionVar:"humi",conditionOperator:{select:">"},conditionValueMode:{select:"number"},conditionValue:"45"}); await action(cdp,"green_off",wet); await setvar(cdp,"dry_alarm","bool","false",wet); await dragInto(cdp,wet,slow); const bright=await condition(cdp,"compare",{conditionVar:"light",conditionOperator:{select:">"},conditionValueMode:{select:"number"},conditionValue:"70"}); await action(cdp,"beep",bright); await dragInto(cdp,bright,slow); await addLcdWhenIdle(cdp,["summary","bus_line","saved"],slow); await dragInto(cdp,slow,fast);
}

async function q04(cdp) {
  await initialize(cdp,["led","anjian","lcd","uart","ble","cunchu","yinpin","lte"],[["key_event","none"],["uart_rx","none"],["ble_rx","none"],["uart_count","number","0"],["ble_count","number","0"],["last_message","text"],["saved","text"]]);
  const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await api(cdp,"updateaudio",fast); await read(cdp,"uart_text","uart_rx",fast); const urx=await condition(cdp,"compare",{conditionVar:"uart_rx",conditionOperator:{select:"!="},conditionValueMode:{select:"none"}}); await textop(cdp,"uart_len","length","var","uart_rx","number","0",urx); await textop(cdp,"uart_save","contains","var","uart_rx","text","SAVE",urx); await setvar(cdp,"last_message","var","uart_rx",urx); await change(cdp,"uart_count",1,urx); await param(cdp,"ble_send_var",{paramA:"uart_rx"},urx); await join(cdp,"notice",[["text","UART("],["var","uart_len"],["text","):"],["var","uart_rx"]],urx); await param(cdp,"lcd_temp_var",{paramA:"notice",paramB:"10000",paramC:"0"},urx); const save=await condition(cdp,"compare",{conditionVar:"uart_save",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"file_write_var",{paramA:"SD:q04_gateway.txt",paramB:"uart_rx"},save); await action(cdp,"green_on",save); await dragInto(cdp,save,urx); await dragInto(cdp,urx,fast);
  await read(cdp,"ble_data","ble_rx",fast); const brx=await condition(cdp,"compare",{conditionVar:"ble_rx",conditionOperator:{select:"!="},conditionValueMode:{select:"none"}}); await textop(cdp,"ble_len","length","var","ble_rx","number","0",brx); await textop(cdp,"ble_play","contains","var","ble_rx","text","PLAY",brx); await textop(cdp,"ble_tts","contains","var","ble_rx","text","TTS",brx); await setvar(cdp,"last_message","var","ble_rx",brx); await change(cdp,"ble_count",1,brx); await serial(cdp,"ble_rx",true,brx); await serial(cdp,"\\r\\n",false,brx); await join(cdp,"notice",[["text","BLE("],["var","ble_len"],["text","):"],["var","ble_rx"]],brx); await param(cdp,"lcd_temp_var",{paramA:"notice",paramB:"10000",paramC:"0"},brx); const play=await condition(cdp,"compare",{conditionVar:"ble_play",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"play_audio_nowait",{paramA:"SD:q04.wav"},play); await dragInto(cdp,play,brx); const say=await condition(cdp,"compare",{conditionVar:"ble_tts",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"tts_say_nowait",{paramA:"MESSAGE RECEIVED"},say); await dragInto(cdp,say,brx); await dragInto(cdp,brx,fast);
  for(const [key,event,preset] of [["user","press","record_start"],["user","release","record_stop"],["center","press","play_file"]]) { const k=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:key},conditionEvent:{select:event}}); await action(cdp,preset,k); await dragInto(cdp,k,fast); }
  const left=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"left"},conditionEvent:{select:"press"}}); await param(cdp,"file_remove",{paramA:"SD:q04_gateway.txt"},left); await dragInto(cdp,left,fast); const right=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"right"},conditionEvent:{select:"press"}}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q04_gateway.txt",paramB:"1024"},right); await dualSend(cdp,"saved",right); await dragInto(cdp,right,fast);
  const slow=await add(cdp,"slowloop"); await read(cdp,"lte","lte_info",slow); await read(cdp,"ble","ble_info",slow); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q04_gateway.txt",paramB:"256"},slow); await join(cdp,"count_line",[["text","UART:"],["var","uart_count"],["text"," BLE:"],["var","ble_count"]],slow); await join(cdp,"last_line",[["text","LAST:"],["var","last_message"]],slow); await join(cdp,"sd_line",[["text","SD:"],["var","saved"]],slow); await dualSend(cdp,"count_line",slow); await addLcdWhenIdle(cdp,["count_line","last_line","sd_line"],slow); await dragInto(cdp,slow,fast);
}

async function q05(cdp) {
  await initialize(cdp,["led","anjian","guangmin","wenhumi","lcd","uart","ble","cunchu","yinpin","lte","gnss","lbs"],[["key_event","none"],["uart_rx","none"],["ble_rx","none"],["loc_cmd","bool","false"],["low_visibility","bool","false"],["saved","text"],["location_line","text"]],1000);
  const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await read(cdp,"uart_text","uart_rx",fast); await read(cdp,"ble_data","ble_rx",fast); await api(cdp,"updateaudio",fast); await textop(cdp,"u_loc","contains","var","uart_rx","text","LOC",fast); await textop(cdp,"b_loc","contains","var","ble_rx","text","LOC",fast); await add(cdp,"logicop",{logicTarget:"loc_cmd",logicLeftMode:{select:"var"},logicLeft:"u_loc",logicOperator:{select:"or"},logicRightMode:{select:"var"},logicRight:"b_loc"},fast); const cmd=await condition(cdp,"compare",{conditionVar:"loc_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"lcd_temp_var",{paramA:"location_line",paramB:"10000",paramC:"0"},cmd); await dualSend(cdp,"location_line",cmd); await dragInto(cdp,cmd,fast);
  const user=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"user"},conditionEvent:{select:"press"}}); await param(cdp,"file_write_var",{paramA:"SD:q05_location.txt",paramB:"location_line"},user); await dragInto(cdp,user,fast); const center=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"center"},conditionEvent:{select:"press"}}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q05_location.txt",paramB:"1024"},center); await dualSend(cdp,"saved",center); await dragInto(cdp,center,fast); const rec=await condition(cdp,"keyeither",{conditionEventVar:"key_event",conditionKey1:{select:"left"},conditionKey2:{select:"right"},conditionEvent:{select:"press"}}); await param(cdp,"record_timed",{paramA:"SD:q05.wav",paramB:"5000"},rec); await dragInto(cdp,rec,fast); const play=await condition(cdp,"keyeither",{conditionEventVar:"key_event",conditionKey1:{select:"up"},conditionKey2:{select:"down"},conditionEvent:{select:"press"}}); await param(cdp,"play_audio_nowait",{paramA:"SD:q05.wav"},play); await dragInto(cdp,play,fast);
  const slow=await add(cdp,"slowloop"); for(const [p,v] of [["location_data","location_data"],["location_source","source"],["lat_value","lat"],["lon_value","lon"],["lte","lte_info"],["light_percent","light"],["temperature","temp"],["humidity","humi"]]) await read(cdp,p,v,slow); for(const v of ["light","temp","humi"]) await format(cdp,v,`${v}_text`,2,slow); await join(cdp,"location_line",[["text","SRC:"],["var","source"],["text"," LAT:"],["var","lat"],["text"," LON:"],["var","lon"]],slow); await join(cdp,"env_line",[["text","L:"],["var","light_text"],["text"," T:"],["var","temp_text"],["text"," H:"],["var","humi_text"]],slow); await join(cdp,"lte_line",[["text","LTE:"],["var","lte_info"]],slow); await dualSend(cdp,"location_line",slow); await dualSend(cdp,"env_line",slow);
  const dark=await condition(cdp,"compare",{conditionVar:"light",conditionOperator:{select:">"},conditionValueMode:{select:"number"},conditionValue:"60"}); const first=await condition(cdp,"compare",{conditionVar:"low_visibility",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"false"}); await action(cdp,"red_on",first); await param(cdp,"tts_say_nowait",{paramA:"LOW VISIBILITY"},first); await setvar(cdp,"low_visibility","bool","true",first); await dragInto(cdp,first,dark); await dragInto(cdp,dark,slow); const clear=await condition(cdp,"compare",{conditionVar:"light",conditionOperator:{select:"<="},conditionValueMode:{select:"number"},conditionValue:"60"}); await action(cdp,"red_off",clear); await setvar(cdp,"low_visibility","bool","false",clear); await dragInto(cdp,clear,slow); await addLcdWhenIdle(cdp,["location_line","env_line","lte_line","saved"],slow); await dragInto(cdp,slow,fast);
}

async function q06(cdp) {
  await initialize(cdp,["anjian","guangmin","wenhumi","lcd","uart","ble","cunchu","yinpin","lte"],[["key_event","none"],["uart_rx","none"],["ble_rx","none"],["read_cmd","bool","false"],["delete_cmd","bool","false"],["volup_cmd","bool","false"],["voldown_cmd","bool","false"],["saved","text"]]);
  const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await read(cdp,"uart_text","uart_rx",fast); await read(cdp,"ble_data","ble_rx",fast); await api(cdp,"updateaudio",fast); for(const [name,word] of [["u_read","READ"],["b_read","READ"],["u_del","DELETE"],["b_del","DELETE"],["u_up","VOLUP"],["b_up","VOLUP"],["u_down","VOLDOWN"],["b_down","VOLDOWN"]]) await textop(cdp,name,"contains","var",name.startsWith("u_")?"uart_rx":"ble_rx","text",word,fast); for(const [target,left,right] of [["read_cmd","u_read","b_read"],["delete_cmd","u_del","b_del"],["volup_cmd","u_up","b_up"],["voldown_cmd","u_down","b_down"]]) await add(cdp,"logicop",{logicTarget:target,logicLeftMode:{select:"var"},logicLeft:left,logicOperator:{select:"or"},logicRightMode:{select:"var"},logicRight:right},fast);
  const readIf=await condition(cdp,"compare",{conditionVar:"read_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q06_env.txt",paramB:"1024"},readIf); await dualSend(cdp,"saved",readIf); await param(cdp,"lcd_temp_var",{paramA:"saved",paramB:"10000",paramC:"0"},readIf); await dragInto(cdp,readIf,fast); const del=await condition(cdp,"compare",{conditionVar:"delete_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"file_remove",{paramA:"SD:q06_env.txt"},del); await dragInto(cdp,del,fast); for(const [flag,vol] of [["volup_cmd","10"],["voldown_cmd","4"]]) { const c=await condition(cdp,"compare",{conditionVar:flag,conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"set_volume",{paramA:vol},c); await dragInto(cdp,c,fast); }
  for(const [key,preset] of [["left","record_start"],["right","record_stop"],["center","play_file"],["up","stop_play"],["down","tts_default"]]) { const c=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:key},conditionEvent:{select:"press"}}); await action(cdp,preset,c); await dragInto(cdp,c,fast); }
  const user=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"user"},conditionEvent:{select:"press"}}); await param(cdp,"file_write_var",{paramA:"SD:q06_env.txt",paramB:"env_line"},user); await dragInto(cdp,user,fast);
  const slow=await add(cdp,"slowloop"); await read(cdp,"light_percent","light",slow); await read(cdp,"temperature","temp",slow); await read(cdp,"humidity","humi",slow); await read(cdp,"volume","audio_volume",slow); for(const v of ["light","temp","humi","audio_volume"]) await format(cdp,v,`${v}_text`,2,slow); await join(cdp,"env_line",[["text","L:"],["var","light_text"],["text"," T:"],["var","temp_text"],["text"," H:"],["var","humi_text"]],slow); await join(cdp,"volume_line",[["text","VOLUME:"],["var","audio_volume_text"]],slow); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q06_env.txt",paramB:"256"},slow); await dualSend(cdp,"env_line",slow); await dualSend(cdp,"volume_line",slow); await addLcdWhenIdle(cdp,["env_line","volume_line","saved"],slow); await dragInto(cdp,slow,fast);
}

async function q07(cdp) {
  await initialize(cdp,["led","anjian","gpio","pwm","fengmingqi","i2c","spi","lcd","uart","ble","cunchu"],[["key_event","none"],["adc_samples","list"],["count","number","0"],["uart_rx","none"],["ble_rx","none"],["report_cmd","bool","false"],["saved","text"]]);
  const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await read(cdp,"button_adc","key_adc",fast); await read(cdp,"uart_text","uart_rx",fast); await read(cdp,"ble_data","ble_rx",fast); await textop(cdp,"u_report","contains","var","uart_rx","text","REPORT",fast); await textop(cdp,"b_report","contains","var","ble_rx","text","REPORT",fast); await add(cdp,"logicop",{logicTarget:"report_cmd",logicLeftMode:{select:"var"},logicLeft:"u_report",logicOperator:{select:"or"},logicRightMode:{select:"var"},logicRight:"b_report"},fast); const report=await condition(cdp,"compare",{conditionVar:"report_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q07_diag.txt",paramB:"1024"},report); await dualSend(cdp,"saved",report); await param(cdp,"lcd_temp_var",{paramA:"saved",paramB:"10000",paramC:"0"},report); await dragInto(cdp,report,fast);
  for(const item of [["up","pwm_start",{paramA:"D3",paramB:"1000",paramC:"25"}],["down","pwm_start",{paramA:"D3",paramB:"4000",paramC:"75"}],["center","pwm_stop",{}],["left","gpio_write",{paramA:"D3",paramB:"1"}],["right","gpio_write",{paramA:"D3",paramB:"0"}]]) { const c=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:item[0]},conditionEvent:{select:"press"}}); await param(cdp,item[1],item[2],c); await dragInto(cdp,c,fast); }
  const user=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"user"},conditionEvent:{select:"press"}}); await action(cdp,"beep",user); await param(cdp,"file_write_var",{paramA:"SD:q07_diag.txt",paramB:"diag_line"},user); await dragInto(cdp,user,fast); await append(cdp,"adc_samples","var","key_adc",fast); await change(cdp,"count",1,fast); const six=await condition(cdp,"compare",{conditionVar:"count",conditionOperator:{select:">="},conditionValueMode:{select:"number"},conditionValue:"6"}); await sort(cdp,"ordered","adc_samples",false,six); await stat(cdp,"adc_min","zuixiao","adc_samples",six); await stat(cdp,"adc_max","zuidazhi","adc_samples",six); await stat(cdp,"adc_avg","pingjunzhi","adc_samples",six); await join(cdp,"saved",[["text","ADC:"],["var","ordered"],["text"," AVG:"],["var","adc_avg"]],six); await param(cdp,"file_write_var",{paramA:"SD:q07_adc.txt",paramB:"saved"},six); await setvar(cdp,"adc_samples","list","",six); await setvar(cdp,"count","number","0",six); await dragInto(cdp,six,fast);
  const slow=await add(cdp,"slowloop"); await param(cdp,"gpio_read",{paramOutputVar:"gpio_value",paramA:"D3"},slow); await param(cdp,"i2c_scan",{paramOutputVar:"i2c_addrs"},slow); await param(cdp,"spi_send",{paramOutputVar:"spi_result",paramA:"Q07_BUS"},slow); await format(cdp,"key_adc","adc_text",2,slow); await join(cdp,"diag_line",[["text","GPIO:"],["var","gpio_value"],["text"," ADC:"],["var","adc_text"],["text"," I2C:"],["var","i2c_addrs"]],slow); await join(cdp,"spi_line",[["text","SPI:"],["var","spi_result"]],slow); await dualSend(cdp,"diag_line",slow); await dualSend(cdp,"spi_line",slow); await addLcdWhenIdle(cdp,["diag_line","spi_line","saved"],slow); await dragInto(cdp,slow,fast);
}

async function q08(cdp) {
  await initialize(cdp,["anjian","guangmin","wenhumi","gpio","pwm","lcd","uart","ble","cunchu","yinpin"],[["key_event","none"],["lights","list"],["temps","list"],["humis","list"],["count","number","0"],["saved","text"]]); const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await api(cdp,"updateaudio",fast); const center=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"center"},conditionEvent:{select:"press"}}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q08_stats.txt",paramB:"1024"},center); await dualSend(cdp,"saved",center); await dragInto(cdp,center,fast); const user=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"user"},conditionEvent:{select:"press"}}); await join(cdp,"notice",[["text","COUNT:"],["var","count"]],user); await param(cdp,"lcd_temp_var",{paramA:"notice",paramB:"10000",paramC:"0"},user); await dragInto(cdp,user,fast); const left=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"left"},conditionEvent:{select:"press"}}); await param(cdp,"file_remove",{paramA:"SD:q08_stats.txt"},left); await dragInto(cdp,left,fast); const right=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"right"},conditionEvent:{select:"press"}}); await param(cdp,"play_audio_nowait",{paramA:"SD:q08.wav"},right); await dragInto(cdp,right,fast);
  const slow=await add(cdp,"slowloop"); await read(cdp,"light_percent","light",slow); await read(cdp,"temperature","temp",slow); await read(cdp,"humidity","humi",slow); await append(cdp,"lights","var","light",slow); await append(cdp,"temps","var","temp",slow); await append(cdp,"humis","var","humi",slow); await change(cdp,"count",1,slow); const ten=await condition(cdp,"compare",{conditionVar:"count",conditionOperator:{select:">="},conditionValueMode:{select:"number"},conditionValue:"10"}); await sort(cdp,"ordered","lights",false,ten); await stat(cdp,"l_min","zuixiao","lights",ten); await stat(cdp,"l_max","zuidazhi","lights",ten); await stat(cdp,"l_avg","pingjunzhi","lights",ten); await stat(cdp,"t_avg","pingjunzhi","temps",ten); await stat(cdp,"h_avg","pingjunzhi","humis",ten); await numberop(cdp,"light_range","var","l_max","-","var","l_min",ten); for(const v of ["l_avg","t_avg","h_avg","light_range"]) await format(cdp,v,`${v}_text`,2,ten); await join(cdp,"saved",[["text","LAVG:"],["var","l_avg_text"],["text"," TAVG:"],["var","t_avg_text"],["text"," HAVG:"],["var","h_avg_text"]],ten); await param(cdp,"file_write_var",{paramA:"SD:q08_stats.txt",paramB:"saved"},ten); await dualSend(cdp,"saved",ten); await param(cdp,"lcd_temp_var",{paramA:"saved",paramB:"10000",paramC:"0"},ten); const highLight=await condition(cdp,"compare",{conditionVar:"l_avg",conditionOperator:{select:">"},conditionValueMode:{select:"number"},conditionValue:"50"}); await param(cdp,"tts_say_nowait",{paramA:"LIGHT AVERAGE HIGH"},highLight); await dragInto(cdp,highLight,ten); const highTemp=await condition(cdp,"compare",{conditionVar:"t_avg",conditionOperator:{select:">"},conditionValueMode:{select:"number"},conditionValue:"30"}); await param(cdp,"pwm_start",{paramA:"D3",paramB:"2000",paramC:"80"},highTemp); await dragInto(cdp,highTemp,ten); for(const list of ["lights","temps","humis"]) await setvar(cdp,list,"list","",ten); await setvar(cdp,"count","number","0",ten); await dragInto(cdp,ten,slow); for(const v of ["light","temp","humi"]) await format(cdp,v,`${v}_text`,2,slow); await join(cdp,"current",[["text","L:"],["var","light_text"],["text"," T:"],["var","temp_text"],["text"," H:"],["var","humi_text"]],slow); await dualSend(cdp,"current",slow); await addLcdWhenIdle(cdp,["current","saved"],slow); await dragInto(cdp,slow,fast);
}

async function q09(cdp) {
  await initialize(cdp,[["ble",{bleMode:{select:"client"},bleTarget:"Uniknect_BLE_DEMO"}],"anjian","guangmin","wenhumi","lcd","uart","cunchu","lte","gnss","lbs"],[["key_event","none"],["first_cycle","number","0"],["uart_rx","none"],["saved","text"],["summary","text"]],1000); const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await read(cdp,"uart_text","uart_rx",fast); await textop(cdp,"report_cmd","contains","var","uart_rx","text","REPORT",fast); const report=await condition(cdp,"compare",{conditionVar:"report_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q09_ble.txt",paramB:"1024"},report); await serial(cdp,"saved",true,report); await param(cdp,"lcd_temp_var",{paramA:"saved",paramB:"10000",paramC:"0"},report); await dragInto(cdp,report,fast); for(const [key,preset,fields] of [["user","ble_scan",{paramOutputVar:"scan_result",paramA:"5000",paramB:"Uniknect_BLE_DEMO"}],["center","ble_connect",{paramOutputVar:"connect_result",paramA:"Uniknect_BLE_DEMO",paramB:"10000"}],["up","ble_discover",{paramOutputVar:"discover_result",paramA:"5000"}],["down","ble_read_handle",{paramOutputVar:"handle_result",paramA:""}],["left","ble_write_handle",{paramOutputVar:"write_result",paramA:"1",paramB:"Q09_PING"}],["right","ble_send_var",{paramA:"summary"}]]) { const c=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:key},conditionEvent:{select:"press"}}); await param(cdp,preset,fields,c); await param(cdp,"file_write_var",{paramA:"SD:q09_ble.txt",paramB:"summary"},c); await dragInto(cdp,c,fast); }
  const slow=await add(cdp,"slowloop"); const once=await condition(cdp,"compare",{conditionVar:"first_cycle",conditionOperator:{select:"=="},conditionValueMode:{select:"number"},conditionValue:"0"}); await param(cdp,"ble_scan",{paramOutputVar:"scan_result",paramA:"5000",paramB:"Uniknect_BLE_DEMO"},once); await param(cdp,"ble_connect",{paramOutputVar:"connect_result",paramA:"Uniknect_BLE_DEMO",paramB:"10000"},once); await param(cdp,"ble_discover",{paramOutputVar:"discover_result",paramA:"5000"},once); await setvar(cdp,"first_cycle","number","1",once); await dragInto(cdp,once,slow); for(const [p,v] of [["location_data","location_data"],["location_source","source"],["lat_value","lat"],["lon_value","lon"],["lte","lte_info"],["light_percent","light"],["temperature","temp"],["humidity","humi"]]) await read(cdp,p,v,slow); for(const v of ["light","temp","humi"]) await format(cdp,v,`${v}_text`,2,slow); await join(cdp,"summary",[["text","BLE:"],["var","connect_result"],["text"," SRC:"],["var","source"],["text"," LAT:"],["var","lat"]],slow); await join(cdp,"env_line",[["text","L:"],["var","light_text"],["text"," T:"],["var","temp_text"],["text"," H:"],["var","humi_text"]],slow); await serial(cdp,"summary",true,slow); await serial(cdp,"\\r\\n",false,slow); await serial(cdp,"env_line",true,slow); await serial(cdp,"\\r\\n",false,slow); await addLcdWhenIdle(cdp,["summary","env_line","saved"],slow); await dragInto(cdp,slow,fast);
}

async function q10(cdp) {
  await initialize(cdp,["led","anjian","guangmin","wenhumi","jiasudu","gpio","timer","pwm","fengmingqi","i2c","spi","lcd","uart","cunchu","yinpin","lte","ble","gnss","lbs"],[["key_event","none"],["uart_rx","none"],["ble_rx","none"],["alarm_cmd","bool","false"],["clear_cmd","bool","false"],["risk_samples","list"],["count","number","0"],["risk","number","0"],["alarm","bool","false"],["saved","text"]],1000); const fast=await add(cdp,"fastloop"); await read(cdp,"button","key_event",fast); await read(cdp,"millis","now_ms",fast); await read(cdp,"uart_text","uart_rx",fast); await read(cdp,"ble_data","ble_rx",fast); await api(cdp,"updateaudio",fast); for(const [name,src,word] of [["u_alarm","uart_rx","ALARM"],["b_alarm","ble_rx","ALARM"],["u_clear","uart_rx","CLEAR"],["b_clear","ble_rx","CLEAR"]]) await textop(cdp,name,"contains","var",src,"text",word,fast); await add(cdp,"logicop",{logicTarget:"alarm_cmd",logicLeftMode:{select:"var"},logicLeft:"u_alarm",logicOperator:{select:"or"},logicRightMode:{select:"var"},logicRight:"b_alarm"},fast); await add(cdp,"logicop",{logicTarget:"clear_cmd",logicLeftMode:{select:"var"},logicLeft:"u_clear",logicOperator:{select:"or"},logicRightMode:{select:"var"},logicRight:"b_clear"},fast); const alarmIf=await condition(cdp,"compare",{conditionVar:"alarm_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"pwm_start",{paramA:"D3",paramB:"2500",paramC:"90"},alarmIf); await action(cdp,"red_on",alarmIf); await param(cdp,"tts_say_nowait",{paramA:"EMERGENCY"},alarmIf); await setvar(cdp,"alarm","bool","true",alarmIf); await dragInto(cdp,alarmIf,fast); const clearIf=await condition(cdp,"compare",{conditionVar:"clear_cmd",conditionOperator:{select:"=="},conditionValueMode:{select:"bool"},conditionValue:"true"}); await param(cdp,"pwm_stop",{},clearIf); await action(cdp,"led_off",clearIf); await setvar(cdp,"alarm","bool","false",clearIf); await dragInto(cdp,clearIf,fast);
  const user=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"user"},conditionEvent:{select:"press"}}); await append(cdp,"risk_samples","var","risk",user); await change(cdp,"count",1,user); const ten=await condition(cdp,"compare",{conditionVar:"count",conditionOperator:{select:">="},conditionValueMode:{select:"number"},conditionValue:"10"}); await sort(cdp,"ordered","risk_samples",false,ten); await stat(cdp,"risk_min","zuixiao","risk_samples",ten); await stat(cdp,"risk_max","zuidazhi","risk_samples",ten); await stat(cdp,"risk_avg","pingjunzhi","risk_samples",ten); await format(cdp,"risk_avg","risk_avg_text",2,ten); await join(cdp,"saved",[["text","RISK:"],["var","ordered"],["text"," AVG:"],["var","risk_avg_text"]],ten); await param(cdp,"file_write_var",{paramA:"SD:q10_risk.txt",paramB:"saved"},ten); await setvar(cdp,"risk_samples","list","",ten); await setvar(cdp,"count","number","0",ten); await dragInto(cdp,ten,user); await dragInto(cdp,user,fast); const center=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"center"},conditionEvent:{select:"press"}}); await param(cdp,"file_read",{paramOutputVar:"saved",paramA:"SD:q10_risk.txt",paramB:"1024"},center); await dualSend(cdp,"saved",center); await param(cdp,"lcd_temp_var",{paramA:"saved",paramB:"10000",paramC:"0"},center); await dragInto(cdp,center,fast); const rec=await condition(cdp,"keyeither",{conditionEventVar:"key_event",conditionKey1:{select:"left"},conditionKey2:{select:"right"},conditionEvent:{select:"press"}}); await param(cdp,"record_timed",{paramA:"SD:q10.wav",paramB:"5000"},rec); await dragInto(cdp,rec,fast); const up=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"up"},conditionEvent:{select:"press"}}); await param(cdp,"play_audio_nowait",{paramA:"SD:q10.wav"},up); await dragInto(cdp,up,fast); const down=await condition(cdp,"keyevent",{conditionEventVar:"key_event",conditionKey1:{select:"down"},conditionEvent:{select:"press"}}); await action(cdp,"stop_play",down); await dragInto(cdp,down,fast);
  const slow=await add(cdp,"slowloop"); for(const [p,v] of [["light_percent","light"],["temperature","temp"],["humidity","humi"],["axis_x","x"],["axis_y","y"],["axis_z","z"],["location_data","location_data"],["location_source","source"],["lat_value","lat"],["lon_value","lon"],["lte","lte_info"],["ble","ble_info"]]) await read(cdp,p,v,slow); await param(cdp,"gpio_read",{paramOutputVar:"gpio_value",paramA:"D3"},slow); await param(cdp,"i2c_scan",{paramOutputVar:"i2c_addrs"},slow); await param(cdp,"spi_send",{paramOutputVar:"spi_result",paramA:"Q10"},slow); await mathop(cdp,"abs_x","abs","var","x",slow); await mathop(cdp,"abs_y","abs","var","y",slow); await mathop(cdp,"abs_z","abs","var","z",slow); await numberop(cdp,"risk_a","var","light","+","var","temp",slow); await numberop(cdp,"risk_b","var","abs_x","+","var","abs_y",slow); await numberop(cdp,"risk_c","var","risk_a","+","var","risk_b",slow); await numberop(cdp,"risk","var","risk_c","+","var","abs_z",slow); for(const v of ["light","temp","humi","risk"]) await format(cdp,v,`${v}_text`,2,slow); await join(cdp,"env_line",[["text","L:"],["var","light_text"],["text"," T:"],["var","temp_text"],["text"," H:"],["var","humi_text"]],slow); await join(cdp,"risk_line",[["text","RISK:"],["var","risk_text"],["text"," GPIO:"],["var","gpio_value"]],slow); await join(cdp,"loc_line",[["text","SRC:"],["var","source"],["text"," LAT:"],["var","lat"],["text"," LON:"],["var","lon"]],slow); await join(cdp,"bus_line",[["text","I2C:"],["var","i2c_addrs"],["text"," SPI:"],["var","spi_result"]],slow); for(const v of ["env_line","risk_line","loc_line","bus_line"]) await dualSend(cdp,v,slow); await addLcdWhenIdle(cdp,["env_line","risk_line","loc_line","bus_line","saved"],slow); await dragInto(cdp,slow,fast);
}

const builders = { q01, q02, q03, q04, q05, q06, q07, q08, q09, q10 };

async function waitFile(filePath) {
  for (let attempt = 0; attempt < 200; attempt += 1) {
    if (fs.existsSync(filePath) && fs.statSync(filePath).size > 0) return;
    await sleep(100);
  }
  throw new Error(`Download timed out: ${filePath}`);
}

async function saveEvidence(cdp) {
  const mainPath = path.join(outputDir, "main.py");
  const htmlPath = path.join(outputDir, "easy_api_main_builder_configured.html");
  const preview = await value(cdp, "document.querySelector('#codePreview').textContent");
  const blockCount = await value(cdp, "document.querySelectorAll('.block[data-id]').length");
  await click(cdp, '[data-action="download"]'); log("下载", "main.py"); await waitFile(mainPath);
  await click(cdp, '[data-action="download-html"]'); log("下载", "easy_api_main_builder_configured.html"); await waitFile(htmlPath);
  const disk = fs.readFileSync(mainPath, "utf8");
  if (disk !== preview) throw new Error("Downloaded main.py differs from visible preview");
  const shot = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  fs.writeFileSync(path.join(outputDir, "configured_builder.png"), Buffer.from(shot.data, "base64"));
  const result = { question, blockCount, actionCount: actions.length, lineCount: disk.split("\n").length, sha256: hash(disk), previewMatchesDownload: true };
  fs.writeFileSync(path.join(outputDir, "build_result.json"), JSON.stringify(result, null, 2) + "\n", "utf8");
  fs.writeFileSync(path.join(outputDir, "browser_action_log.json"), JSON.stringify(actions, null, 2) + "\n", "utf8");
  console.log(`BROWSER_BUILD_PASS ${question} blocks=${blockCount} actions=${actions.length} sha256=${result.sha256}`);
}

async function verifyRestore(cdp) {
  const mainPath = path.join(outputDir, "main.py");
  const htmlPath = path.join(outputDir, "easy_api_main_builder_configured.html");
  const expected = JSON.parse(fs.readFileSync(path.join(outputDir, "build_result.json"), "utf8"));
  await navigate(cdp, htmlPath);
  const status = await value(cdp, "document.querySelector('#status').textContent");
  const preview = await value(cdp, "document.querySelector('#codePreview').textContent");
  const blockCount = await value(cdp, "document.querySelectorAll('.block[data-id]').length");
  const result = { status, blockCount, expectedBlockCount: expected.blockCount, codeMatchesDownloadedMain: preview === fs.readFileSync(mainPath, "utf8") };
  fs.writeFileSync(path.join(outputDir, "configured_restore_verification.json"), JSON.stringify(result, null, 2) + "\n", "utf8");
  if (!status.includes("已恢复") || blockCount !== expected.blockCount || !result.codeMatchesDownloadedMain) throw new Error(`Restore failed: ${JSON.stringify(result)}`);
  console.log(`CONFIGURED_RESTORE_PASS ${question} blocks=${blockCount}`);
}

(async () => {
  if (!builders[question]) throw new Error(`Unknown question: ${question}`);
  fs.mkdirSync(outputDir, { recursive: true });
  for (const name of ["main.py", "easy_api_main_builder_configured.html"]) {
    if (fs.existsSync(path.join(outputDir, name))) throw new Error(`Refusing to overwrite evidence: ${name}`);
  }
  const cdp = await connect();
  try {
    await navigate(cdp, builderPath);
    await builders[question](cdp);
    await saveEvidence(cdp);
    await verifyRestore(cdp);
  } catch (error) {
    fs.writeFileSync(path.join(outputDir, "browser_action_log.json"), JSON.stringify({ actions, error: error.stack }, null, 2) + "\n", "utf8");
    throw error;
  } finally { cdp.close(); }
})().catch(error => { console.error(error.stack || error); process.exitCode = 1; });
