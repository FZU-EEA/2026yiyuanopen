const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");

const port = Number(process.argv[2] || 9444);
const builderPath = path.resolve(__dirname, "..", "easy_api_main_builder.html");

function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
function assert(value, message) { if (!value) throw new Error(message); }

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
  for (let attempt = 0; attempt < 60; attempt += 1) {
    try {
      pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      if (pages.length) break;
    } catch (_) {}
    await sleep(150);
  }
  const page = pages.find(item => item.type === "page");
  assert(page, "浏览器 CDP 页面未启动");
  const cdp = new Cdp(page.webSocketDebuggerUrl);
  await cdp.open();
  await cdp.send("Runtime.enable");
  await cdp.send("Page.enable");
  return cdp;
}

async function evaluate(cdp, expression) {
  const result = await cdp.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text || "页面执行失败");
  return result.result.value;
}

async function main() {
  const cdp = await connect();
  try {
    await cdp.send("Page.navigate", { url: pathToFileURL(builderPath).href });
    for (let attempt = 0; attempt < 80; attempt += 1) {
      if (await evaluate(cdp, "document.readyState === 'complete' && typeof collectBuilderState === 'function'")) break;
      await sleep(100);
    }
    await evaluate(cdp, "localStorage.removeItem('easy_api_main_builder_autosave_v2'); true");
    await cdp.send("Page.navigate", { url: pathToFileURL(builderPath).href });
    for (let attempt = 0; attempt < 80; attempt += 1) {
      if (await evaluate(cdp, "document.readyState === 'complete' && typeof collectBuilderState === 'function'")) break;
      await sleep(100);
    }
    await sleep(300);

    const initial = await evaluate(cdp, `({
      count: blockCount(),
      errors: latestDiagnostics.errors.length,
      warnings: latestDiagnostics.warnings.length,
      status: document.querySelector('#status').textContent,
      hasFullModules: ['anjian','guangmin','i2c','wenhumi','jiasudu','gpio','pwm','lcd','uart','ble','yinpin','cunchu'].every(name => blocksOfType('enable').some(block => block.module === name)),
      autosave: !!localStorage.getItem(LOCAL_STORAGE_KEY)
    })`);
    assert(initial.count > 70, `默认全功能模板积木数量异常：${initial.count}`);
    assert(initial.hasFullModules, "默认打开不再是全功能展示");
    assert(initial.errors === 0, `默认模板存在 ${initial.errors} 个错误：${initial.status}`);
    assert(initial.autosave, "初始配置没有写入自动保存");

    const history = await evaluate(cdp, `(() => {
      const before = blockCount();
      addBlock('read', {readKey: 'light'});
      const added = blockCount();
      undo();
      const undone = blockCount();
      redo();
      const redone = blockCount();
      return {before, added, undone, redone};
    })()`);
    assert(history.added === history.before + 1, "添加积木失败");
    assert(history.undone === history.before, "撤销没有恢复添加操作");
    assert(history.redone === history.added, "重做没有恢复积木");

    const structure = await evaluate(cdp, `(() => {
      const before = blockCount();
      const source = allBlocks().find(block => block.type === 'slowloop');
      const info = findBlockInfo(source.id);
      cloneBlock(info);
      const afterClone = blockCount();
      const ids = allBlocks().map(block => block.id);
      setAllCollapsed(true);
      const collapsedBodies = document.querySelectorAll('.block-body').length;
      setAllCollapsed(false);
      const expandedBodies = document.querySelectorAll('.block-body').length;
      return {before, afterClone, uniqueIds: new Set(ids).size === ids.length, collapsedBodies, expandedBodies};
    })()`);
    assert(structure.afterClone > structure.before + 1, "复制整组没有复制内部积木");
    assert(structure.uniqueIds, "复制整组产生重复积木编号");
    assert(structure.collapsedBodies === 0 && structure.expandedBodies > 0, "全部收起/展开失败");

    const semantic = await evaluate(cdp, `(() => {
      addBlock('paramapi', {paramApiKey: 'pwm_start'});
      const block = allBlocks().slice().reverse().find(item => item.type === 'paramapi' && item.paramApiKey === 'pwm_start');
      const element = document.querySelector('.block[data-id="' + block.id + '"]');
      const labels = Array.from(element.querySelectorAll('label')).map(label => label.textContent);
      return {labels, hasGeneric: labels.some(label => /^参数\\s*[123]$/.test(label))};
    })()`);
    assert(semantic.labels.includes("PWM 引脚") && semantic.labels.includes("频率 Hz") && semantic.labels.includes("占空比 0-100"), "参数接口没有显示语义标签");
    assert(!semantic.hasGeneric, "仍然存在参数1/参数2/参数3");

    const validation = await evaluate(cdp, `(() => {
      addBlock('serial', {serialIsVar: true, serialText: 'missing value'});
      const block = allBlocks().slice().reverse().find(item => item.type === 'serial');
      generateAndRender();
      const error = latestDiagnostics.errors.find(item => item.blockId === block.id);
      const input = document.querySelector('.block[data-id="' + block.id + '"] [data-field="serialText"]');
      return {
        found: !!error,
        highlighted: input.classList.contains('input-error'),
        datalist: input.getAttribute('list'),
        statusClass: document.querySelector('#status').className
      };
    })()`);
    assert(validation.found && validation.highlighted, "无效变量没有被诊断和标记");
    assert(validation.datalist === "variableSuggestions", "变量输入没有建议列表");
    assert(validation.statusClass.includes("error"), "存在错误时状态栏仍显示正常");

    const controls = await evaluate(cdp, `(() => {
      const beforeHidden = codeHidden;
      document.querySelector('[data-action="toggle-code"]').click();
      const hidden = document.querySelector('#codePanel').classList.contains('is-hidden');
      document.querySelector('[data-action="toggle-code"]').click();
      document.querySelector('#paletteSearch').value = '录音';
      document.querySelector('#paletteSearch').dispatchEvent(new Event('input', {bubbles: true}));
      const visible = Array.from(document.querySelectorAll('.chip')).filter(chip => getComputedStyle(chip).display !== 'none').map(chip => chip.textContent);
      document.querySelector('#paletteSearch').value = '';
      document.querySelector('#paletteSearch').dispatchEvent(new Event('input', {bubbles: true}));
      return {beforeHidden, hidden, recordingResult: visible.some(text => text.includes('录音'))};
    })()`);
    assert(controls.hidden !== controls.beforeHidden, "隐藏代码按钮无效");
    assert(controls.recordingResult, "统一搜索无法找到录音功能");

    const clearUndo = await evaluate(cdp, `new Promise(resolve => {
      const before = blockCount();
      document.querySelector('[data-action="clear"]').click();
      setTimeout(() => {
        const cleared = blockCount();
        undo();
        resolve({before, cleared, restored: blockCount()});
      }, 80);
    })`);
    assert(clearUndo.cleared === 0, "确认后没有清空积木");
    assert(clearUndo.restored === clearUndo.before, "清空后撤销没有恢复工程");

    await cdp.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    await evaluate(cdp, "document.querySelector('[data-action=\"toggle-code\"]').click(); true");
    const mobile = await evaluate(cdp, `(() => {
      window.scrollTo(0, 0);
      return {
        scrollWidth: document.documentElement.scrollWidth,
        viewportWidth: document.documentElement.clientWidth,
        panels: document.querySelectorAll('.layout > .panel').length,
        titleFits: document.querySelector('h1').scrollWidth <= document.querySelector('h1').clientWidth
      };
    })()`);
    assert(mobile.scrollWidth <= mobile.viewportWidth + 1, `移动宽度出现横向页面溢出：${mobile.scrollWidth}/${mobile.viewportWidth}`);
    assert(mobile.panels === 3 && mobile.titleFits, "移动布局内容缺失或标题溢出");
    await evaluate(cdp, "document.querySelector('[data-action=\"toggle-code\"]').click(); true");
    const screenshot = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
    fs.writeFileSync(path.join(__dirname, "builder_ux_mobile.png"), Buffer.from(screenshot.data, "base64"));

    console.log(JSON.stringify({ result: "BUILDER_UX_REGRESSION_PASS", initial, history, structure, semantic, validation, controls, clearUndo, mobile }, null, 2));
  } finally {
    cdp.close();
  }
}

main().catch(error => {
  console.error(error.stack || error);
  process.exit(1);
});
