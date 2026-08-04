const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");

const port = Number(process.argv[2] || 9556);
const outputDir = path.resolve(__dirname);
const builderPath = path.resolve(__dirname, "..", "..", "easy_api_main_builder.html");
const actionLog = [];

function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
function assert(value, message) { if (!value) throw new Error(message); }
function record(action, detail) { actionLog.push({ step: actionLog.length + 1, action, detail }); }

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
  for (let attempt = 0; attempt < 80; attempt += 1) {
    try {
      pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      if (pages.length) break;
    } catch (_) {}
    await sleep(100);
  }
  const page = pages.find(item => item.type === "page");
  assert(page, "CDP browser page was not available");
  const cdp = new Cdp(page.webSocketDebuggerUrl);
  await cdp.open();
  await cdp.send("Runtime.enable");
  await cdp.send("Page.enable");
  await cdp.send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: outputDir });
  return cdp;
}

async function evaluate(cdp, expression) {
  const result = await cdp.send("Runtime.evaluate", {
    expression, returnByValue: true, awaitPromise: true
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text || "page evaluation failed");
  }
  return result.result.value;
}

async function click(cdp, selector) {
  const point = await evaluate(cdp, `(() => {
    const element = document.querySelector(${JSON.stringify(selector)});
    if (!element) throw new Error("missing element: " + ${JSON.stringify(selector)});
    element.scrollIntoView({block: "center", inline: "center"});
    const rect = element.getBoundingClientRect();
    return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
  })()`);
  await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: point.x, y: point.y, button: "left", clickCount: 1 });
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: point.x, y: point.y, button: "left", clickCount: 1 });
  await sleep(120);
}

async function waitReady(cdp) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (await evaluate(cdp, "document.readyState === 'complete' && typeof collectBuilderState === 'function'")) return;
    await sleep(100);
  }
  throw new Error("builder did not become ready");
}

async function waitFile(filePath) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    if (fs.existsSync(filePath) && fs.statSync(filePath).size > 0) return;
    await sleep(100);
  }
  throw new Error(`download timed out: ${filePath}`);
}

async function main() {
  const mainPath = path.join(outputDir, "main.py");
  const configuredPath = path.join(outputDir, "easy_api_main_builder_configured.html");
  for (const filePath of [mainPath, configuredPath]) {
    if (fs.existsSync(filePath)) fs.unlinkSync(filePath);
  }

  const cdp = await connect();
  try {
    await cdp.send("Page.navigate", { url: pathToFileURL(builderPath).href });
    await waitReady(cdp);
    await evaluate(cdp, "localStorage.removeItem('easy_api_main_builder_autosave_v2'); true");
    record("清除浏览器旧自动保存", "确保首次打开载入当前全功能展示默认模板");
    await cdp.send("Page.navigate", { url: pathToFileURL(builderPath).href });
    await waitReady(cdp);
    await sleep(300);

    const evidence = await evaluate(cdp, `(() => {
      const code = generateMainCode();
      return {
        blockCount: blockCount(),
        errors: latestDiagnostics.errors.map(item => item.message),
        warnings: latestDiagnostics.warnings.map(item => item.message),
        status: document.querySelector('#status').textContent,
        modules: blocksOfType('enable').map(block => block.module),
        code,
        checks: {
          uart2: code.includes('UART_ID = 2'),
          temperatureRed: code.includes('api.showlcdcolor("T:", 0, 0, "red")'),
          humidityBlue: code.includes('api.showlcdcolor("H:", 0, 9, "blue")'),
          xyzColors: code.includes('api.showlcdcolor("X:", 2, 0, "red")') && code.includes('api.showlcdcolor("Y:", 2, 7, "green")') && code.includes('api.showlcdcolor("Z:", 2, 14, "blue")'),
          rxRows: code.includes('api.showlcdrowtemp(uart_received_text, 5000, 3, 0, "cyan")') && code.includes('api.showlcdrowtemp(ble_received_text, 5000, 3, 0, "magenta")'),
          keyStatus: code.includes('key_status = api.keytext(key_event)'),
          recordFiveSeconds: code.includes('api.recordtimed("SD:competition_test.wav", 5000)'),
          playRecording: code.includes('api.playfile("SD:competition_test.wav", False)'),
          playStatus: code.includes('api.showlcdrowtemp(play_message, 5000, 5, 0, "green")') && code.includes('row6_message_active = api.lcdrowtempactive(5)'),
          gpioSummary: code.includes('api.highpins(("PA3", "PC0", "PC3", "PA5", "PA6", "PF13", "PF14", "PF15"))') &&
            !code.includes('api.highpins(("PA3", "PC0", "PC3", "PB8"'),
          pwm: code.includes('api.startpwm("D3", 1000, 50)') && code.includes('api.setpwmduty(pwm_duty)'),
          uartSend: code.includes('api.senduart(sensor_text)'),
          bleShortSends: code.includes('api.sendble(climate_text)') &&
            code.includes('api.sendble(light_text)') &&
            code.includes('api.sendble(ble_x_text)') &&
            code.includes('api.sendble(ble_y_text)') &&
            code.includes('api.sendble(ble_z_text)'),
          noLongBleSend: !code.includes('api.sendble(sensor_text)')
        }
      };
    })()`);
    assert(evidence.blockCount === 97, `unexpected block count ${evidence.blockCount}`);
    assert(evidence.errors.length === 0, `builder errors: ${evidence.errors.join("; ")}`);
    assert(evidence.warnings.length === 0, `builder warnings: ${evidence.warnings.join("; ")}`);
    Object.entries(evidence.checks).forEach(([name, passed]) => assert(passed, `generated-code check failed: ${name}`));
    record("检查默认积木", `${evidence.blockCount} 个积木，0 错误，0 警告`);

    await click(cdp, '[data-action="download"]');
    await waitFile(mainPath);
    record("点击下载 main.py", path.basename(mainPath));
    await click(cdp, '[data-action="download-html"]');
    await waitFile(configuredPath);
    record("点击下载已配置 HTML", path.basename(configuredPath));

    const downloadedCode = fs.readFileSync(mainPath, "utf8");
    assert(downloadedCode === evidence.code, "downloaded main.py differs from page preview");
    const configuredHtml = fs.readFileSync(configuredPath, "utf8");
    assert(configuredHtml.includes("/*__BUILDER_SAVED_STATE__*/"), "configured HTML has no saved builder state");
    record("逐字节核对", "下载 main.py 与页面预览完全一致");

    await cdp.send("Page.navigate", { url: pathToFileURL(configuredPath).href });
    await waitReady(cdp);
    await sleep(250);
    const restored = await evaluate(cdp, `({
      status: document.querySelector('#saveState').textContent,
      blockCount: blockCount(),
      errors: latestDiagnostics.errors.length,
      warnings: latestDiagnostics.warnings.length,
      embeddedStateLoaded: !!BUILDER_SAVED_STATE,
      codeMatches: generateMainCode() === ${JSON.stringify(downloadedCode)}
    })`);
    assert(restored.embeddedStateLoaded, "configured HTML has no active embedded state");
    assert(restored.blockCount === evidence.blockCount && restored.errors === 0 && restored.warnings === 0 && restored.codeMatches,
      `configured HTML restore mismatch: ${JSON.stringify(restored)}`);
    fs.writeFileSync(path.join(outputDir, "configured_restore_verification.json"), JSON.stringify(restored, null, 2));
    record("重新打开已配置 HTML", `${evidence.blockCount} 个积木恢复成功，生成代码保持一致`);

    const screenshot = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
    fs.writeFileSync(path.join(outputDir, "configured_builder.png"), Buffer.from(screenshot.data, "base64"));
    fs.writeFileSync(path.join(outputDir, "browser_action_log.json"), JSON.stringify(actionLog, null, 2));
    const report = { result: "DEFAULT_FULL_SHOWCASE_BROWSER_BUILD_PASS", ...evidence, mainBytes: fs.statSync(mainPath).size };
    fs.writeFileSync(path.join(outputDir, "browser_build_result.json"), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } finally {
    cdp.close();
  }
}

main().catch(error => {
  console.error(error.stack || error);
  process.exit(1);
});
