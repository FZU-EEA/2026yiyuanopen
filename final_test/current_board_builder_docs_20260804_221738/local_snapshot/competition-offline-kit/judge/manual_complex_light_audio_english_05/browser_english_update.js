const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");

const port = Number(process.argv[2] || 9223);
const sourceHtml = path.resolve(process.argv[3]);
const outputDir = path.resolve(process.argv[4] || __dirname);
const actions = [];

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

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

  close() {
    this.ws.close();
  }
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
  if (!page) throw new Error("Edge CDP page not found");
  const cdp = new Cdp(page.webSocketDebuggerUrl);
  await cdp.open();
  await cdp.send("Runtime.enable");
  await cdp.send("Page.enable");
  await cdp.send("Browser.setDownloadBehavior", {
    behavior: "allow",
    downloadPath: outputDir,
  });
  return cdp;
}

async function value(cdp, expression) {
  const result = await cdp.send("Runtime.evaluate", {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.text || "browser evaluation failed");
  }
  return result.result.value;
}

async function waitReady(cdp) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    const ready = await value(
      cdp,
      "document.readyState === 'complete' && !!document.querySelector('#codePreview')"
    );
    if (ready) return;
    await sleep(100);
  }
  throw new Error("Configured HTML did not become ready");
}

async function center(cdp, selector) {
  return value(cdp, `(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) throw new Error("Missing element: " + ${JSON.stringify(selector)});
    el.scrollIntoView({block: "center", inline: "center"});
    const rect = el.getBoundingClientRect();
    return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
  })()`);
}

async function click(cdp, selector) {
  const point = await center(cdp, selector);
  await cdp.send("Input.dispatchMouseEvent", {
    type: "mousePressed",
    x: point.x,
    y: point.y,
    button: "left",
    clickCount: 1,
  });
  await cdp.send("Input.dispatchMouseEvent", {
    type: "mouseReleased",
    x: point.x,
    y: point.y,
    button: "left",
    clickCount: 1,
  });
  await sleep(50);
}

async function key(cdp, keyName, code, virtualKeyCode, modifiers = 0) {
  await cdp.send("Input.dispatchKeyEvent", {
    type: "rawKeyDown",
    key: keyName,
    code,
    windowsVirtualKeyCode: virtualKeyCode,
    modifiers,
  });
  await cdp.send("Input.dispatchKeyEvent", {
    type: "keyUp",
    key: keyName,
    code,
    windowsVirtualKeyCode: virtualKeyCode,
    modifiers,
  });
}

async function typeInput(cdp, selector, text) {
  await click(cdp, selector);
  await cdp.send("Input.dispatchKeyEvent", {
    type: "rawKeyDown",
    key: "Control",
    code: "ControlLeft",
    windowsVirtualKeyCode: 17,
    modifiers: 2,
  });
  await key(cdp, "a", "KeyA", 65, 2);
  await cdp.send("Input.dispatchKeyEvent", {
    type: "keyUp",
    key: "Control",
    code: "ControlLeft",
    windowsVirtualKeyCode: 17,
  });
  await cdp.send("Input.insertText", { text });
  await sleep(100);
}

async function findStatusBlock(cdp, targetName) {
  return value(cdp, `(() => {
    const blocks = Array.from(document.querySelectorAll('.block[data-id]'));
    const block = blocks.find(item => {
      const target = item.querySelector('[data-field="setTarget"]');
      return target && target.value === ${JSON.stringify(targetName)};
    });
    return block ? block.dataset.id : null;
  })()`);
}

async function waitForFile(filePath) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    if (fs.existsSync(filePath) && fs.statSync(filePath).size > 0) return;
    await sleep(100);
  }
  throw new Error(`Download timed out: ${filePath}`);
}

async function download(cdp) {
  const mainPath = path.join(outputDir, "main.py");
  const htmlPath = path.join(outputDir, "easy_api_main_builder_configured.html");
  for (const filePath of [mainPath, htmlPath]) {
    if (fs.existsSync(filePath)) fs.unlinkSync(filePath);
  }

  const preview = await value(cdp, "document.querySelector('#codePreview').textContent");
  await click(cdp, '[data-action="download"]');
  actions.push({ action: "下载", detail: "通过 HTML 下载 main.py" });
  await waitForFile(mainPath);
  await click(cdp, '[data-action="download-html"]');
  actions.push({ action: "下载", detail: "通过 HTML 下载配置文件" });
  await waitForFile(htmlPath);

  const downloaded = fs.readFileSync(mainPath, "utf8");
  if (downloaded !== preview) {
    throw new Error("Downloaded main.py differs from visible HTML preview");
  }
  return { preview, mainPath, htmlPath };
}

async function main() {
  if (!fs.existsSync(sourceHtml)) throw new Error(`Missing source HTML: ${sourceHtml}`);
  fs.mkdirSync(outputDir, { recursive: true });
  const cdp = await connect();
  try {
    await cdp.send("Page.navigate", { url: pathToFileURL(sourceHtml).href });
    await waitReady(cdp);
    const restoredStatus = await value(cdp, "document.querySelector('#status').textContent");
    const beforeCount = await value(cdp, "document.querySelectorAll('.block').length");
    if (!restoredStatus.includes("已恢复") || beforeCount !== 101) {
      throw new Error(`Unexpected restored state: ${restoredStatus}, blocks=${beforeCount}`);
    }
    actions.push({ action: "恢复配置", detail: `${beforeCount} 个积木` });

    const recordId = await findStatusBlock(cdp, "record_lcd_message");
    const playId = await findStatusBlock(cdp, "play_lcd_message");
    if (!recordId || !playId) throw new Error("LCD status blocks were not found");

    await typeInput(cdp, `.block[data-id="${recordId}"] [data-field="setValue"]`, "Recording...");
    actions.push({ action: "设置字段", detail: `${recordId}.setValue=Recording...` });
    await typeInput(cdp, `.block[data-id="${playId}"] [data-field="setValue"]`, "Playing audio");
    actions.push({ action: "设置字段", detail: `${playId}.setValue=Playing audio` });

    const { preview, mainPath, htmlPath } = await download(cdp);
    if (!preview.includes('record_lcd_message = "Recording..."')) {
      throw new Error("Recording LCD text missing from generated preview");
    }
    if (!preview.includes('play_lcd_message = "Playing audio"')) {
      throw new Error("Playback LCD text missing from generated preview");
    }
    if (preview.includes("正在录音") || preview.includes("播放录音")) {
      throw new Error("Chinese LCD status text remains in generated preview");
    }

    const screenshot = await cdp.send("Page.captureScreenshot", {
      format: "png",
      captureBeyondViewport: true,
    });
    fs.writeFileSync(
      path.join(outputDir, "configured_builder.png"),
      Buffer.from(screenshot.data, "base64")
    );
    fs.writeFileSync(
      path.join(outputDir, "browser_action_log.json"),
      JSON.stringify(actions, null, 2) + "\n",
      "utf8"
    );

    await cdp.send("Page.navigate", { url: pathToFileURL(htmlPath).href });
    await waitReady(cdp);
    const status = await value(cdp, "document.querySelector('#status').textContent");
    const blockCount = await value(cdp, "document.querySelectorAll('.block').length");
    const restoredCode = await value(cdp, "document.querySelector('#codePreview').textContent");
    const diskCode = fs.readFileSync(mainPath, "utf8");
    const verification = {
      status,
      blockCount,
      codeMatchesDownloadedMain: restoredCode === diskCode,
      lcdStatusTextIsEnglish:
        restoredCode.includes('record_lcd_message = "Recording..."') &&
        restoredCode.includes('play_lcd_message = "Playing audio"') &&
        !restoredCode.includes("正在录音") &&
        !restoredCode.includes("播放录音"),
    };
    fs.writeFileSync(
      path.join(outputDir, "configured_restore_verification.json"),
      JSON.stringify(verification, null, 2) + "\n",
      "utf8"
    );
    if (!status.includes("已恢复") || blockCount !== 101 || !verification.codeMatchesDownloadedMain || !verification.lcdStatusTextIsEnglish) {
      throw new Error(`Configured HTML restore failed: ${JSON.stringify(verification)}`);
    }
    console.log("HTML_ENGLISH_UPDATE_PASS blocks=101 preview_match=true");
  } finally {
    cdp.close();
  }
}

main().catch(error => {
  fs.writeFileSync(path.join(outputDir, "browser_error.log"), String(error.stack || error), "utf8");
  console.error(error);
  process.exitCode = 1;
});
