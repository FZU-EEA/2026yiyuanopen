const fs = require("fs");
const path = require("path");
const vm = require("vm");

const kitDir = path.resolve(__dirname, "..");
const htmlPath = path.join(kitDir, "easy_api_main_builder.html");
const outDir = __dirname;
const generatedDir = path.join(outDir, "generated_50");

function fail(message) { throw new Error(message); }
function assert(ok, message) { if (!ok) fail(message); }

function makeElement(id) {
  return {
    id, value: "", textContent: "", innerHTML: "", dataset: {},
    classList: { add() {}, remove() {}, contains() { return false; } },
    appendChild() {}, remove() {}, click() {}, closest() { return null; },
  };
}

function loadBuilder() {
  const html = fs.readFileSync(htmlPath, "utf8");
  const script = (html.match(/<script>([\s\S]*?)<\/script>/) || [])[1];
  assert(script, "Cannot find builder script");
  const elements = {};
  [
    "displayCycles", "buttonPollMs", "sensorRefreshMs", "defaultDigits", "uartId",
    "uartBaudrate", "uartTimeout", "apiSearch", "modulePalette", "apiPalette",
    "workspace", "codePreview", "status",
  ].forEach((id) => { elements[id] = makeElement(id); });
  Object.assign(elements.displayCycles, { value: "3" });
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
  vm.runInNewContext(`${script}
globalThis.__builder = {
  elements: globalThis.elements,
  setInputs(values) {
    Object.keys(values || {}).forEach((key) => {
      if (globalThis.elements[key]) globalThis.elements[key].value = String(values[key]);
    });
  },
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
  generateMainCode,
  getBlocks: () => blocks,
};`, context, { filename: htmlPath });
  return context.__builder;
}

const allModules = [
  "led", "anjian", "timer", "hmi", "guangmin", "i2c", "wenhumi", "jiasudu",
  "gpio", "pwm", "fengmingqi", "lcd", "spi", "uart", "rs232", "rs485",
  "cunchu", "yinpin", "lte", "ble", "gnss", "lbs",
];

const enable = (...modules) => modules.map((module) => ({ type: "enable", module, enabled: "1" }));
const read = (readKey, varName) => ({ type: "read", readKey, varName });
const fmt = (formatKey, sourceName, targetName, digits = 2, keepRaw = false) => ({
  type: "format", formatKey, sourceName, targetName, blockDigits: String(digits), keepRaw,
});
const lcd = (text, row, col = 0, isVar = false) => ({ type: "lcd", lcdText: text, row: String(row), col: String(col), lcdIsVar: isVar });
const uart = (text, isVar = false) => ({ type: "serial", serialText: text, serialIsVar: isVar });
const act = (expr) => ({ type: "button", actionExpr: expr });
const p = (paramApiKey, paramA = "", paramB = "", paramC = "", paramOutputVar = "") => ({
  type: "paramapi", paramApiKey, paramA, paramB, paramC, paramOutputVar,
});
const api = (apiName, placement = "slow") => ({ type: "api", apiName, apiKey: apiName, placement });
const fast = (...children) => ({ type: "fastloop", children });
const slow = (...children) => ({ type: "slowloop", children });
const iff = (condition, ...children) => ({ type: "if", condition, children });
const wh = (condition, ...children) => ({ type: "while", condition, children });
const sort = (target, source, reverse = false) => ({ type: "sort", sortTarget: target, sortSource: source, sortReverse: String(reverse), sortSourceMode: "text" });
const stat = (target, fn, source) => ({ type: "stat", statTarget: target, statFunc: fn, statSource: source, statSourceMode: "text" });
const join = (target, m1, v1, m2, v2, m3 = "text", v3 = "") => ({
  type: "join", joinTarget: target, joinMode1: m1, joinValue1: v1, joinMode2: m2, joinValue2: v2, joinMode3: m3, joinValue3: v3,
});
const show = (label, value, row) => [lcd(label, row, 0), lcd(value, row, label.length, true)];
const line = (label, value) => [uart(label), uart(value, true), uart(" ")];

const questions = [];
function Q(id, title, category, prompt, modules, blocks, extra = {}) {
  questions.push(Object.assign({ id, title, category, prompt, modules, blocks }, extra));
}

Q("q01", "LED 按键切换测试", "GPIO/按键/LED", "上键打开红灯，下键关闭红灯，UART2 输出按键事件。", ["led", "anjian", "uart"], [...enable("led", "anjian", "uart"), fast(read("button", "key_event"), ...line("KEY:", "key_event"), uart("\\r\\n"), iff('api.iskey("up")', act('api.setled("red", 1)')), iff('api.iskey("down")', act('api.setled("red", 0)')))]);
Q("q02", "五向按键 ADC 原始值", "ADC/按键", "持续读取五向按键 ADC，LCD 同页显示，UART2 单行输出。", ["anjian", "lcd", "uart"], [...enable("anjian", "lcd", "uart"), slow(read("button_adc", "key_adc"), fmt("button_adc", "key_adc", "key_adc_text", 2), ...show("ADC:", "key_adc_text", 0), ...line("ADC:", "key_adc_text"), uart("\\r\\n"))]);
Q("q03", "光敏传感器两位小数显示", "光敏/算法/LCD/UART", "读取光敏 ADC，保留两位小数后显示到 LCD 和 UART2。", ["guangmin", "lcd", "uart"], [...enable("guangmin", "lcd", "uart"), slow(read("light", "light_value"), fmt("light", "light_value", "light_text", 2), ...show("L:", "light_text", 0), ...line("LIGHT:", "light_text"), uart("\\r\\n"))]);
Q("q04", "温湿度同页显示", "I2C/温湿度/LCD/UART", "温度和湿度各保留两位小数，LCD 同页显示，UART2 单行输出。", ["i2c", "wenhumi", "lcd", "uart"], [...enable("i2c", "wenhumi", "lcd", "uart"), slow(read("temperature", "temp"), fmt("temperature", "temp", "temp_text", 2), read("humidity", "humi"), fmt("humidity", "humi", "humi_text", 2), ...show("T:", "temp_text", 0), ...show("H:", "humi_text", 1), ...line("T:", "temp_text"), ...line("H:", "humi_text"), uart("\\r\\n"))]);
Q("q05", "三轴加速度显示", "I2C/加速度/LCD/UART", "读取 X/Y/Z 三轴，保留两位小数，LCD 三行显示，UART2 单行输出。", ["i2c", "jiasudu", "lcd", "uart"], [...enable("i2c", "jiasudu", "lcd", "uart"), slow(read("axis_x", "x"), fmt("axis_x", "x", "x_text"), read("axis_y", "y"), fmt("axis_y", "y", "y_text"), read("axis_z", "z"), fmt("axis_z", "z", "z_text"), ...show("X:", "x_text", 0), ...show("Y:", "y_text", 1), ...show("Z:", "z_text", 2), ...line("X:", "x_text"), ...line("Y:", "y_text"), ...line("Z:", "z_text"), uart("\\r\\n"))]);
Q("q06", "GPIO 输入读取", "GPIO/UART", "读取 D3 电平，LCD 显示 GPIO 值，UART2 输出 GPIO:D3=value。", ["gpio", "lcd", "uart"], [...enable("gpio", "lcd", "uart"), slow(p("gpio_read", "D3", "", "", "gpio_value"), fmt("light", "gpio_value", "gpio_text", 0), ...show("D3:", "gpio_text", 0), ...line("GPIO D3:", "gpio_text"), uart("\\r\\n"))]);
Q("q07", "GPIO 输出控制", "GPIO/按键", "上键使 D3 输出高电平，下键使 D3 输出低电平。", ["gpio", "anjian", "uart"], [...enable("gpio", "anjian", "uart"), fast(iff('api.iskey("up")', p("gpio_write", "D3", "1"), uart("D3 HIGH\\r\\n")), iff('api.iskey("down")', p("gpio_write", "D3", "0"), uart("D3 LOW\\r\\n")))]);
Q("q08", "PWM 启停", "PWM/按键", "center 启动 D3 PWM 1kHz 50%，left 停止 PWM。", ["pwm", "anjian", "uart"], [...enable("pwm", "anjian", "uart"), fast(iff('api.iskey("center")', p("pwm_start", "D3", "1000", "50"), uart("PWM ON\\r\\n")), iff('api.iskey("left")', p("pwm_stop"), uart("PWM OFF\\r\\n")))]);
Q("q09", "蜂鸣器报警阈值", "光敏/蜂鸣器/条件", "光敏值大于 30000 时蜂鸣器响一下，并输出报警。", ["guangmin", "fengmingqi", "uart"], [...enable("guangmin", "fengmingqi", "uart"), slow(read("light", "light_value"), iff("light_value > 30000", act("api.beep()"), uart("LIGHT ALERT\\r\\n")))]);
Q("q10", "I2C 地址扫描", "I2C/LCD/UART", "扫描 I2C 地址列表，并显示到 LCD 与 UART2。", ["i2c", "lcd", "uart"], [...enable("i2c", "lcd", "uart"), slow(p("i2c_scan", "", "", "", "i2c_addrs"), join("i2c_text", "text", "I2C:", "var", "i2c_addrs"), lcd("i2c_text", 0, 0, true), uart("i2c_text", true), uart("\\r\\n"))]);
Q("q11", "SPI 发送", "SPI/UART", "通过 SPI 发送 TEST，并把返回结果通过 UART2 输出。", ["spi", "uart"], [...enable("spi", "uart"), slow(p("spi_send", "TEST", "", "", "spi_result"), ...line("SPI:", "spi_result"), uart("\\r\\n"))]);
Q("q12", "UART2 等待命令", "UART2", "等待 UART2 输入，收到内容后回显到 UART2。", ["uart"], [...enable("uart"), slow(p("uart_wait", "3000", "", "", "uart_cmd"), uart("RX:"), uart("uart_cmd", true), uart("\\r\\n"))]);
Q("q13", "UART2 接收转发", "UART2/LED", "读取 UART2 文本并回显；不使用 USART_A。", ["uart", "led"], [...enable("uart", "led"), slow(read("uart", "uart_text"), uart("UART2:"), uart("uart_text", true), uart("\\r\\n"))]);
Q("q14", "LCD 同页传感器总览", "LCD/传感器", "LCD 同页显示光敏、温度、湿度、X/Y/Z 标题和数据。", ["guangmin", "i2c", "wenhumi", "jiasudu", "lcd"], [...enable("guangmin", "i2c", "wenhumi", "jiasudu", "lcd"), slow(read("light", "light"), fmt("light", "light", "light_text"), read("temperature", "temp"), fmt("temperature", "temp", "temp_text"), read("humidity", "humi"), fmt("humidity", "humi", "humi_text"), read("axis_x", "x"), fmt("axis_x", "x", "x_text"), read("axis_y", "y"), fmt("axis_y", "y", "y_text"), read("axis_z", "z"), fmt("axis_z", "z", "z_text"), ...show("L:", "light_text", 0), ...show("T:", "temp_text", 1), ...show("H:", "humi_text", 2), ...show("X:", "x_text", 3), ...show("Y:", "y_text", 4), ...show("Z:", "z_text", 5))]);
Q("q15", "串口单行总览", "UART2/传感器", "UART2 每秒单行输出光敏、温度、湿度和按键 ADC。", ["guangmin", "i2c", "wenhumi", "anjian", "uart"], [...enable("guangmin", "i2c", "wenhumi", "anjian", "uart"), slow(read("light", "light"), fmt("light", "light", "light_text"), read("temperature", "temp"), fmt("temperature", "temp", "temp_text"), read("humidity", "humi"), fmt("humidity", "humi", "humi_text"), read("button_adc", "adc"), fmt("button_adc", "adc", "adc_text"), ...line("L:", "light_text"), ...line("T:", "temp_text"), ...line("H:", "humi_text"), ...line("ADC:", "adc_text"), uart("\\r\\n"))]);
Q("q16", "存储卡写入", "存储卡/UART", "向 SD:test.txt 写入 hello，并通过 UART2 输出 WRITE_OK。", ["cunchu", "uart"], [...enable("cunchu", "uart"), slow(p("file_write", "SD:test.txt", "hello"), uart("WRITE_OK\\r\\n"))]);
Q("q17", "存储卡读取", "存储卡/LCD/UART", "读取 SD:test.txt 前 128 字节，显示到 LCD 和 UART2。", ["cunchu", "lcd", "uart"], [...enable("cunchu", "lcd", "uart"), slow(p("file_read", "SD:test.txt", "128", "", "file_text"), lcd("file_text", 0, 0, true), uart("FILE:"), uart("file_text", true), uart("\\r\\n"))]);
Q("q18", "存储卡删除", "存储卡", "删除 SD:test.txt 并通过 UART2 输出 REMOVE_OK。", ["cunchu", "uart"], [...enable("cunchu", "uart"), slow(p("file_remove", "SD:test.txt"), uart("REMOVE_OK\\r\\n"))]);
Q("q19", "录音控制", "麦克风/存储卡", "center 录音 1.5 秒到 SD:competition_test.wav，并输出 RECORD_OK。", ["yinpin", "cunchu", "anjian", "uart"], [...enable("yinpin", "cunchu", "anjian", "uart"), fast(iff('api.iskey("center")', p("record_audio", "SD:competition_test.wav", "1500"), uart("RECORD_OK\\r\\n")))]);
Q("q20", "本地音频播放", "扬声器/存储卡", "right 播放 SD:competition_test.wav，并输出 PLAY。", ["yinpin", "cunchu", "anjian", "uart"], [...enable("yinpin", "cunchu", "anjian", "uart"), fast(iff('api.iskey("right")', p("play_audio", "SD:competition_test.wav"), uart("PLAY\\r\\n")))]);
Q("q21", "TTS 播报", "TTS/扬声器", "up 播放 TTS 文本 Quectel test，并输出 TTS。", ["yinpin", "anjian", "uart"], [...enable("yinpin", "anjian", "uart"), fast(iff('api.iskey("up")', p("tts_say", "Quectel test"), uart("TTS\\r\\n")))]);
Q("q22", "扬声器音量设置", "扬声器", "启动后设置扬声器音量为默认值，并通过 UART2 输出提示。", ["yinpin", "uart"], [...enable("yinpin", "uart"), api("setvolume", "startup"), slow(api("readvolume"), uart("VOL_READY\\r\\n"))]);
Q("q23", "BLE 状态读取", "BLE/UART", "启用 BLE，周期读取 BLE 状态并通过 UART2 输出。", ["ble", "uart"], [...enable("ble", "uart"), slow(read("ble", "ble_info"), uart("BLE:"), uart("ble_info", true), uart("\\r\\n"))]);
Q("q24", "BLE 发送", "BLE", "center 通过 BLE 发送 BLE TEST，并通过 UART2 提示。", ["ble", "anjian", "uart"], [...enable("ble", "anjian", "uart"), fast(iff('api.iskey("center")', p("ble_send", "BLE TEST"), uart("BLE_SEND\\r\\n")))]);
Q("q25", "LTE 信息读取", "LTE/UART", "读取 LTE 状态信息，并通过 UART2 单行输出。", ["lte", "uart"], [...enable("lte", "uart"), slow(read("lte", "lte_info"), uart("LTE:"), uart("lte_info", true), uart("\\r\\n"))]);
Q("q26", "GNSS/LBS 定位回退", "GNSS/LBS/LCD/UART", "优先读 GNSS；GNSS 无值时读 LBS。Lat/Lon 保留完整值。", ["gnss", "lbs", "lcd", "uart"], [...enable("gnss", "lbs", "lcd", "uart"), slow(read("location_data", "location_data"), read("location_source", "loc_src"), fmt("location_source", "loc_src", "loc_src_text", 2, true), read("lat_value", "lat_value"), fmt("lat_value", "lat_value", "lat_text", 2, true), read("lon_value", "lon_value"), fmt("lon_value", "lon_value", "lon_text", 2, true), ...show("SRC:", "loc_src_text", 0), ...show("LAT:", "lat_text", 1), ...show("LON:", "lon_text", 2), ...line("SRC:", "loc_src_text"), ...line("LAT:", "lat_text"), ...line("LON:", "lon_text"), uart("\\r\\n"))]);
Q("q27", "数字排序升序", "算法/排序", "把 3,1,2,9,5 升序排序，LCD 和 UART2 输出结果。", ["lcd", "uart"], [...enable("lcd", "uart"), slow(sort("sorted_values", "3, 1, 2, 9, 5"), lcd("sorted_values", 0, 0, true), uart("SORT:"), uart("sorted_values", true), uart("\\r\\n"))]);
Q("q28", "数字排序降序", "算法/排序", "把 3,1,2,9,5 降序排序，UART2 输出。", ["uart"], [...enable("uart"), slow(sort("sorted_values", "3, 1, 2, 9, 5", true), uart("SORT_DESC:"), uart("sorted_values", true), uart("\\r\\n"))]);
Q("q29", "最大值计算", "算法/统计", "计算 10,2,8,4 最大值，保留两位小数后输出。", ["lcd", "uart"], [...enable("lcd", "uart"), slow(stat("max_value", "zuidazhi", "10, 2, 8, 4"), fmt("light", "max_value", "max_text"), ...show("MAX:", "max_text", 0), ...line("MAX:", "max_text"), uart("\\r\\n"))]);
Q("q30", "最小值计算", "算法/统计", "计算 10,2,8,4 最小值，保留两位小数后输出。", ["lcd", "uart"], [...enable("lcd", "uart"), slow(stat("min_value", "zuixiao", "10, 2, 8, 4"), fmt("light", "min_value", "min_text"), ...show("MIN:", "min_text", 0), ...line("MIN:", "min_text"), uart("\\r\\n"))]);
Q("q31", "平均值计算", "算法/统计", "计算 10,2,8,4 平均值，保留两位小数后输出。", ["lcd", "uart"], [...enable("lcd", "uart"), slow(stat("avg_value", "pingjunzhi", "10, 2, 8, 4"), fmt("light", "avg_value", "avg_text"), ...show("AVG:", "avg_text", 0), ...line("AVG:", "avg_text"), uart("\\r\\n"))]);
Q("q32", "文字拼接显示", "算法/拼接", "拼接 Light: 和光敏两位小数值，LCD 与 UART2 输出完整文本。", ["guangmin", "lcd", "uart"], [...enable("guangmin", "lcd", "uart"), slow(read("light", "light"), fmt("light", "light", "light_text"), join("show_text", "text", "Light:", "var", "light_text"), lcd("show_text", 0, 0, true), uart("show_text", true), uart("\\r\\n"))]);
Q("q33", "光敏阈值控制 LED", "ADC/LED/条件", "光敏值小于 10000 打开绿灯，否则关闭绿灯。", ["guangmin", "led", "uart"], [...enable("guangmin", "led", "uart"), slow(read("light", "light"), iff("light < 10000", act('api.setled("green", 1)'), uart("DARK\\r\\n")), iff("light >= 10000", act('api.setled("green", 0)'), uart("BRIGHT\\r\\n")))]);
Q("q34", "温度阈值蜂鸣器", "温湿度/蜂鸣器", "温度大于 30 时蜂鸣器响一下，并输出 TEMP_HIGH。", ["i2c", "wenhumi", "fengmingqi", "uart"], [...enable("i2c", "wenhumi", "fengmingqi", "uart"), slow(read("temperature", "temp"), iff("temp > 30", act("api.beep()"), uart("TEMP_HIGH\\r\\n")))]);
Q("q35", "湿度阈值提示", "温湿度/LCD", "湿度小于 40 时 LCD 显示 DRY，否则显示 HUMI OK。", ["i2c", "wenhumi", "lcd"], [...enable("i2c", "wenhumi", "lcd"), slow(read("humidity", "humi"), iff("humi < 40", lcd("DRY", 0, 0)), iff("humi >= 40", lcd("HUMI OK", 0, 0)))]);
Q("q36", "按键动作串口", "按键/UART", "快速轮询按键动作，有任何按键事件都通过 UART2 输出。", ["anjian", "uart"], [...enable("anjian", "uart"), fast(read("button", "key_event"), ...line("KEY:", "key_event"), uart("\\r\\n"))]);
Q("q37", "按键条件蜂鸣器", "按键/条件/蜂鸣器", "条件判断检测 center 是否按住，按住时蜂鸣器响。", ["anjian", "fengmingqi", "uart"], [...enable("anjian", "fengmingqi", "uart"), fast(iff('api.iskey("center")', act("api.beep()"), uart("CENTER\\r\\n")))]);
Q("q38", "快速慢速轮询组合", "定时器/轮询", "快速轮询按键，慢速刷新光敏数据显示。", ["anjian", "guangmin", "lcd", "uart"], [...enable("anjian", "guangmin", "lcd", "uart"), fast(read("button", "key_event"), ...line("KEY:", "key_event"), uart("\\r\\n")), slow(read("light", "light"), fmt("light", "light", "light_text"), ...show("L:", "light_text", 0))]);
Q("q39", "RS232 发送测试", "RS232", "调用 RS232 发送接口，并通过 UART2 输出状态。", ["rs232", "uart"], [...enable("rs232", "uart"), slow(p("rs232_send", "RS232_SEND"), uart("RS232_SEND\\r\\n"))]);
Q("q40", "RS485 发送测试", "RS485", "调用 RS485 发送接口，并通过 UART2 输出状态。", ["rs485", "uart"], [...enable("rs485", "uart"), slow(p("rs485_send", "RS485_SEND"), uart("RS485_SEND\\r\\n"))]);
Q("q41", "HMI 菜单入口", "HMI/LCD/按键", "启用 HMI 菜单并通过 UART2 输出 HMI_READY。", ["hmi", "lcd", "anjian", "uart"], [...enable("hmi", "lcd", "anjian", "uart"), slow(uart("HMI_READY\\r\\n"))]);
Q("q42", "预检测试", "系统", "运行 preflight 预检并通过 UART2 输出完成提示。", ["uart"], [...enable("uart"), api("preflight", "startup"), slow(uart("PREFLIGHT_DONE\\r\\n"))]);
Q("q43", "全部自测入口", "系统", "启动时执行 testall，用于现场快速检查所有可用模块。", allModules, [...enable(...allModules), api("testall", "startup"), slow(uart("TESTALL_LOOP\\r\\n"))]);
Q("q44", "LCD 清屏刷新验证", "LCD", "每次慢速刷新前清屏，然后显示 COUNT 和光敏值。", ["lcd", "guangmin", "uart"], [...enable("lcd", "guangmin", "uart"), slow(read("light", "light"), fmt("light", "light", "light_text"), lcd("COUNT", 0, 0), ...show("L:", "light_text", 1), ...line("L:", "light_text"), uart("\\r\\n"))]);
Q("q45", "UART2 接收转 LCD", "UART2/LCD", "读取 UART2 接收内容并显示到 LCD 第一行。", ["uart", "lcd"], [...enable("uart", "lcd"), slow(read("uart", "uart_text"), lcd("uart_text", 0, 0, true), uart("SHOW:"), uart("uart_text", true), uart("\\r\\n"))]);
Q("q46", "GPIO 与光敏组合输出", "GPIO/ADC", "同时读取 D3 和光敏值，串口一行输出。", ["gpio", "guangmin", "uart"], [...enable("gpio", "guangmin", "uart"), slow(p("gpio_read", "D3", "", "", "gpio_value"), read("light", "light"), fmt("light", "light", "light_text"), ...line("D3:", "gpio_value"), ...line("L:", "light_text"), uart("\\r\\n"))]);
Q("q47", "平均值算法", "算法/统计", "计算 20,40,60 的平均值，保留两位小数后 LCD 和 UART2 输出。", ["lcd", "uart"], [...enable("lcd", "uart"), slow(stat("avg_env", "pingjunzhi", "20, 40, 60"), fmt("light", "avg_env", "avg_env_text"), ...show("AVG:", "avg_env_text", 0), ...line("AVG:", "avg_env_text"), uart("\\r\\n"))]);
Q("q48", "轴数据排序算法", "加速度/算法", "读取三轴同时演示排序算法，UART2 输出静态排序结果和实时 X/Y/Z。", ["i2c", "jiasudu", "uart"], [...enable("i2c", "jiasudu", "uart"), slow(read("axis_x", "x"), fmt("axis_x", "x", "x_text"), read("axis_y", "y"), fmt("axis_y", "y", "y_text"), read("axis_z", "z"), fmt("axis_z", "z", "z_text"), sort("axis_sorted", "3, 1, 2"), ...line("X:", "x_text"), ...line("Y:", "y_text"), ...line("Z:", "z_text"), ...line("SORT:", "axis_sorted"), uart("\\r\\n"))]);
Q("q49", "定位与 BLE 状态同显", "GNSS/LBS/BLE", "LCD 显示定位来源、Lat、Lon、BLE 信息，UART2 同步输出。", ["gnss", "lbs", "ble", "lcd", "uart"], [...enable("gnss", "lbs", "ble", "lcd", "uart"), slow(read("location_data", "location_data"), read("location_source", "loc_src"), fmt("location_source", "loc_src", "loc_src_text", 2, true), read("lat_value", "lat_value"), fmt("lat_value", "lat_value", "lat_text", 2, true), read("lon_value", "lon_value"), fmt("lon_value", "lon_value", "lon_text", 2, true), read("ble", "ble_info"), ...show("SRC:", "loc_src_text", 0), ...show("LAT:", "lat_text", 1), ...show("LON:", "lon_text", 2), ...show("BLE:", "ble_info", 3), ...line("SRC:", "loc_src_text"), ...line("LAT:", "lat_text"), ...line("LON:", "lon_text"), ...line("BLE:", "ble_info"), uart("\\r\\n"))]);
Q("q50", "综合比赛离线展示", "综合", "启用所有范围模块；快速轮询按键，慢速读取传感器、定位、LTE、BLE；LCD 同页显示关键数据，UART2 单行输出全部可展示信息。", allModules, [...enable(...allModules), fast(read("button", "key_event"), read("button_adc", "key_adc"), uart("KEY:"), uart("key_event", true), uart(" ADC:"), uart("key_adc", true), uart("\\r\\n")), slow(read("light", "light"), fmt("light", "light", "light_text"), read("temperature", "temp"), fmt("temperature", "temp", "temp_text"), read("humidity", "humi"), fmt("humidity", "humi", "humi_text"), read("axis_x", "x"), fmt("axis_x", "x", "x_text"), read("axis_y", "y"), fmt("axis_y", "y", "y_text"), read("axis_z", "z"), fmt("axis_z", "z", "z_text"), read("location_data", "location_data"), read("location_source", "loc_src"), fmt("location_source", "loc_src", "loc_src_text", 2, true), read("lat_value", "lat_value"), fmt("lat_value", "lat_value", "lat_text", 2, true), read("lon_value", "lon_value"), fmt("lon_value", "lon_value", "lon_text", 2, true), read("lte", "lte_info"), read("ble", "ble_info"), ...show("L:", "light_text", 0), ...show("T:", "temp_text", 1), ...show("H:", "humi_text", 2), ...show("X:", "x_text", 3), ...show("LAT:", "lat_text", 4), ...show("LON:", "lon_text", 5), ...line("L:", "light_text"), ...line("T:", "temp_text"), ...line("H:", "humi_text"), ...line("X:", "x_text"), ...line("Y:", "y_text"), ...line("Z:", "z_text"), ...line("SRC:", "loc_src_text"), ...line("LAT:", "lat_text"), ...line("LON:", "lon_text"), ...line("LTE:", "lte_info"), ...line("BLE:", "ble_info"), uart("\\r\\n"))]);

const q50 = questions.find((q) => q.id === "q50");
const q50Slow = q50 && q50.blocks.find((block) => block.type === "slowloop");
if (q50Slow) {
  q50Slow.children.push(
    ...show("Y:", "y_text", 6),
    ...show("Z:", "z_text", 7),
    ...show("SRC:", "loc_src_text", 8),
    ...show("LTE:", "lte_info", 9),
    ...show("BLE:", "ble_info", 10),
  );
}

function write(file, text) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, text, "utf8");
}

function main() {
  assert(questions.length === 50, `Expected 50 questions, got ${questions.length}`);
  const builder = loadBuilder();
  const exported = [];
  const report = [];
  fs.mkdirSync(generatedDir, { recursive: true });

  for (const q of questions) {
    assert(/^q\d\d$/.test(q.id), `Bad question id: ${q.id}`);
    builder.setInputs({
      displayCycles: q.displayCycles || "3",
      buttonPollMs: q.buttonPollMs || "20",
      sensorRefreshMs: q.sensorRefreshMs || "1000",
      defaultDigits: q.defaultDigits || "2",
      uartId: "2",
      uartBaudrate: "115200",
      uartTimeout: "1000",
    });
    builder.reset(q);
    const code = builder.generateMainCode();
    assert(code.includes("UART_ID = 2"), `${q.id} did not fix UART2`);
    assert(!code.includes("UART_ID = 1"), `${q.id} uses USART_A`);
    assert(code.includes("import easy_api as api"), `${q.id} missing easy_api import`);
    const fileName = `${q.id}_main.py`;
    write(path.join(generatedDir, fileName), code);
    exported.push({
      id: q.id,
      title: q.title,
      category: q.category,
      prompt: q.prompt,
      modules: q.modules,
      generated_main: `generated_50/${fileName}`,
      uart_rule: "题目通信只使用 UART2 / USART_B；电脑侧连接 COM43。",
      repl_rule: "COM17 只用于 REPL 烧录和调试。",
    });
    report.push(`- ${q.id.toUpperCase()} ${q.title}: ${q.category}; blocks=${q.blocks.length}; file=generated_50/${fileName}`);
  }

  builder.reset({
    blocks: [
      ...enable("uart", "lcd"),
      { type: "varinit", initName: "value_a", initType: "number", initValue: "7" },
      { type: "varinit", initName: "received_text", initType: "none", initValue: "" },
      fast(
        read("uart_text", "received_text"),
        {
          type: "if",
          conditionMode: "compare",
          conditionVar: "received_text",
          conditionOperator: "!=",
          conditionValueMode: "none",
          children: [
            { type: "textop", textTarget: "received_length", textOperator: "length", textLeftMode: "var", textLeft: "received_text" },
            lcd("received_text", 0, 0, true),
          ],
        },
      ),
      slow(
        { type: "numberop", numberTarget: "sum_value", numberLeftMode: "var", numberLeft: "value_a", numberOperator: "+", numberRightMode: "number", numberRight: "2" },
        { type: "numberop", numberTarget: "random_value", numberLeftMode: "number", numberLeft: "1", numberOperator: "random", numberRightMode: "number", numberRight: "6" },
        { type: "mathop", mathTarget: "root_value", mathOperator: "sqrt", mathValueMode: "number", mathValue: "81" },
        { type: "logicop", logicTarget: "large_value", logicOperator: ">", logicLeftMode: "var", logicLeft: "sum_value", logicRightMode: "number", logicRight: "5" },
        { type: "logicop", logicTarget: "both_true", logicOperator: "and", logicLeftMode: "var", logicLeft: "large_value", logicRightMode: "bool", logicRight: "true" },
        { type: "logicop", logicTarget: "inverted", logicOperator: "not", logicLeftMode: "var", logicLeft: "both_true" },
        { type: "textop", textTarget: "second_letter", textOperator: "letter", textLeftMode: "text", textLeft: "ABC", textRightMode: "number", textRight: "2" },
        { type: "textop", textTarget: "contains_ok", textOperator: "contains", textLeftMode: "text", textLeft: "UniKnect", textRightMode: "text", textRight: "knect" },
        { type: "textop", textTarget: "number_value", textOperator: "to_number", textLeftMode: "text", textLeft: "12.5" },
        { type: "textop", textTarget: "display_value", textOperator: "to_text", textLeftMode: "var", textLeft: "sum_value" },
        uart("display_value", true),
      ),
    ],
  });
  const operatorCode = builder.generateMainCode();
  [
    "if received_text is not None:",
    'sum_value = api.yunsuan(value_a, "+", 2)',
    "random_value = api.suijishu(1, 6)",
    'root_value = api.shuxue("sqrt", 81)',
    'large_value = api.bijiao(sum_value, ">", 5)',
    'both_true = api.luoji(large_value, "and", True)',
    'inverted = api.luoji(both_true, "not")',
    'second_letter = api.wenbenzifu("ABC", 2)',
    'contains_ok = api.wenbenbaohan("UniKnect", "knect")',
    'number_value = api.zhuanshuzi("12.5")',
    "display_value = api.zhuanwenzi(sum_value)",
  ].forEach((line) => assert(operatorCode.includes(line), `Operator builder missing: ${line}`));
  write(path.join(outDir, "generated_operators", "operator_validation_main.py"), operatorCode);

  write(path.join(outDir, "questions_50.json"), `${JSON.stringify(exported, null, 2)}\n`);
  write(path.join(outDir, "50_questions.md"), `# 50 道离线比赛测试题\n\n约束：题目串口通信只使用 UART2 / USART_B（电脑 COM43）；COM17 只用于 REPL 烧录和调试。每题 main.py 均由 easy_api_main_builder.html 的 generateMainCode() 生成，不手写题解代码。\n\n${exported.map((q) => `## ${q.id.toUpperCase()} ${q.title}\n\n- 分类：${q.category}\n- 题目：${q.prompt}\n- 模块：${q.modules.join(", ")}\n- 生成文件：${q.generated_main}\n`).join("\n")}`);
  write(path.join(outDir, "generation_report.md"), `# 50 题生成报告\n\n- 生成方式：Node 读取 easy_api_main_builder.html 内的真实 generateMainCode()，用积木规格模拟拖拽、选择和输入框配置后生成 main.py。\n- 题目数量：${questions.length}\n- 串口规则：题目通信固定 UART2 / USART_B，电脑 COM43；COM17 只用于 REPL 烧录/调试。\n- 输出目录：competition-offline-kit/judge/generated_50\n\n## 文件清单\n\n${report.join("\n")}\n`);
  console.log(`GENERATED_50_PASS files=${exported.length}`);
  console.log("GENERATED_OPERATORS_PASS families=4");
}

main();
