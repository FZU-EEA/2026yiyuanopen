# 50 道离线比赛测试题

约束：题目串口通信只使用 UART2 / USART_B（电脑 COM43）；COM17 只用于 REPL 烧录和调试。每题 main.py 均由 easy_api_main_builder.html 的 generateMainCode() 生成，不手写题解代码。

## Q01 LED 按键切换测试

- 分类：GPIO/按键/LED
- 题目：上键打开红灯，下键关闭红灯，UART2 输出按键事件。
- 模块：led, anjian, uart
- 生成文件：generated_50/q01_main.py

## Q02 五向按键 ADC 原始值

- 分类：ADC/按键
- 题目：持续读取五向按键 ADC，LCD 同页显示，UART2 单行输出。
- 模块：anjian, lcd, uart
- 生成文件：generated_50/q02_main.py

## Q03 光敏传感器两位小数显示

- 分类：光敏/算法/LCD/UART
- 题目：读取光敏 ADC，保留两位小数后显示到 LCD 和 UART2。
- 模块：guangmin, lcd, uart
- 生成文件：generated_50/q03_main.py

## Q04 温湿度同页显示

- 分类：I2C/温湿度/LCD/UART
- 题目：温度和湿度各保留两位小数，LCD 同页显示，UART2 单行输出。
- 模块：i2c, wenhumi, lcd, uart
- 生成文件：generated_50/q04_main.py

## Q05 三轴加速度显示

- 分类：I2C/加速度/LCD/UART
- 题目：读取 X/Y/Z 三轴，保留两位小数，LCD 三行显示，UART2 单行输出。
- 模块：i2c, jiasudu, lcd, uart
- 生成文件：generated_50/q05_main.py

## Q06 GPIO 输入读取

- 分类：GPIO/UART
- 题目：读取 D3 电平，LCD 显示 GPIO 值，UART2 输出 GPIO:D3=value。
- 模块：gpio, lcd, uart
- 生成文件：generated_50/q06_main.py

## Q07 GPIO 输出控制

- 分类：GPIO/按键
- 题目：上键使 D3 输出高电平，下键使 D3 输出低电平。
- 模块：gpio, anjian, uart
- 生成文件：generated_50/q07_main.py

## Q08 PWM 启停

- 分类：PWM/按键
- 题目：center 启动 D3 PWM 1kHz 50%，left 停止 PWM。
- 模块：pwm, anjian, uart
- 生成文件：generated_50/q08_main.py

## Q09 蜂鸣器报警阈值

- 分类：光敏/蜂鸣器/条件
- 题目：光敏值大于 30000 时蜂鸣器响一下，并输出报警。
- 模块：guangmin, fengmingqi, uart
- 生成文件：generated_50/q09_main.py

## Q10 I2C 地址扫描

- 分类：I2C/LCD/UART
- 题目：扫描 I2C 地址列表，并显示到 LCD 与 UART2。
- 模块：i2c, lcd, uart
- 生成文件：generated_50/q10_main.py

## Q11 SPI 发送

- 分类：SPI/UART
- 题目：通过 SPI 发送 TEST，并把返回结果通过 UART2 输出。
- 模块：spi, uart
- 生成文件：generated_50/q11_main.py

## Q12 UART2 等待命令

- 分类：UART2
- 题目：等待 UART2 输入，收到内容后回显到 UART2。
- 模块：uart
- 生成文件：generated_50/q12_main.py

## Q13 UART2 接收转发

- 分类：UART2/LED
- 题目：读取 UART2 文本并回显；不使用 USART_A。
- 模块：uart, led
- 生成文件：generated_50/q13_main.py

## Q14 LCD 同页传感器总览

- 分类：LCD/传感器
- 题目：LCD 同页显示光敏、温度、湿度、X/Y/Z 标题和数据。
- 模块：guangmin, i2c, wenhumi, jiasudu, lcd
- 生成文件：generated_50/q14_main.py

## Q15 串口单行总览

- 分类：UART2/传感器
- 题目：UART2 每秒单行输出光敏、温度、湿度和按键 ADC。
- 模块：guangmin, i2c, wenhumi, anjian, uart
- 生成文件：generated_50/q15_main.py

## Q16 存储卡写入

- 分类：存储卡/UART
- 题目：向 SD:test.txt 写入 hello，并通过 UART2 输出 WRITE_OK。
- 模块：cunchu, uart
- 生成文件：generated_50/q16_main.py

## Q17 存储卡读取

- 分类：存储卡/LCD/UART
- 题目：读取 SD:test.txt 前 128 字节，显示到 LCD 和 UART2。
- 模块：cunchu, lcd, uart
- 生成文件：generated_50/q17_main.py

## Q18 存储卡删除

- 分类：存储卡
- 题目：删除 SD:test.txt 并通过 UART2 输出 REMOVE_OK。
- 模块：cunchu, uart
- 生成文件：generated_50/q18_main.py

## Q19 录音控制

- 分类：麦克风/存储卡
- 题目：center 录音 1.5 秒到 SD:competition_test.wav，并输出 RECORD_OK。
- 模块：yinpin, cunchu, anjian, uart
- 生成文件：generated_50/q19_main.py

## Q20 本地音频播放

- 分类：扬声器/存储卡
- 题目：right 播放 SD:competition_test.wav，并输出 PLAY。
- 模块：yinpin, cunchu, anjian, uart
- 生成文件：generated_50/q20_main.py

## Q21 TTS 播报

- 分类：TTS/扬声器
- 题目：up 播放 TTS 文本 Quectel test，并输出 TTS。
- 模块：yinpin, anjian, uart
- 生成文件：generated_50/q21_main.py

## Q22 扬声器音量设置

- 分类：扬声器
- 题目：启动后设置扬声器音量为默认值，并通过 UART2 输出提示。
- 模块：yinpin, uart
- 生成文件：generated_50/q22_main.py

## Q23 BLE 状态读取

- 分类：BLE/UART
- 题目：启用 BLE，周期读取 BLE 状态并通过 UART2 输出。
- 模块：ble, uart
- 生成文件：generated_50/q23_main.py

## Q24 BLE 发送

- 分类：BLE
- 题目：center 通过 BLE 发送 BLE TEST，并通过 UART2 提示。
- 模块：ble, anjian, uart
- 生成文件：generated_50/q24_main.py

## Q25 LTE 信息读取

- 分类：LTE/UART
- 题目：读取 LTE 状态信息，并通过 UART2 单行输出。
- 模块：lte, uart
- 生成文件：generated_50/q25_main.py

## Q26 GNSS/LBS 定位回退

- 分类：GNSS/LBS/LCD/UART
- 题目：优先读 GNSS；GNSS 无值时读 LBS。Lat/Lon 保留完整值。
- 模块：gnss, lbs, lcd, uart
- 生成文件：generated_50/q26_main.py

## Q27 数字排序升序

- 分类：算法/排序
- 题目：把 3,1,2,9,5 升序排序，LCD 和 UART2 输出结果。
- 模块：lcd, uart
- 生成文件：generated_50/q27_main.py

## Q28 数字排序降序

- 分类：算法/排序
- 题目：把 3,1,2,9,5 降序排序，UART2 输出。
- 模块：uart
- 生成文件：generated_50/q28_main.py

## Q29 最大值计算

- 分类：算法/统计
- 题目：计算 10,2,8,4 最大值，保留两位小数后输出。
- 模块：lcd, uart
- 生成文件：generated_50/q29_main.py

## Q30 最小值计算

- 分类：算法/统计
- 题目：计算 10,2,8,4 最小值，保留两位小数后输出。
- 模块：lcd, uart
- 生成文件：generated_50/q30_main.py

## Q31 平均值计算

- 分类：算法/统计
- 题目：计算 10,2,8,4 平均值，保留两位小数后输出。
- 模块：lcd, uart
- 生成文件：generated_50/q31_main.py

## Q32 文字拼接显示

- 分类：算法/拼接
- 题目：拼接 Light: 和光敏两位小数值，LCD 与 UART2 输出完整文本。
- 模块：guangmin, lcd, uart
- 生成文件：generated_50/q32_main.py

## Q33 光敏阈值控制 LED

- 分类：ADC/LED/条件
- 题目：光敏值小于 10000 打开绿灯，否则关闭绿灯。
- 模块：guangmin, led, uart
- 生成文件：generated_50/q33_main.py

## Q34 温度阈值蜂鸣器

- 分类：温湿度/蜂鸣器
- 题目：温度大于 30 时蜂鸣器响一下，并输出 TEMP_HIGH。
- 模块：i2c, wenhumi, fengmingqi, uart
- 生成文件：generated_50/q34_main.py

## Q35 湿度阈值提示

- 分类：温湿度/LCD
- 题目：湿度小于 40 时 LCD 显示 DRY，否则显示 HUMI OK。
- 模块：i2c, wenhumi, lcd
- 生成文件：generated_50/q35_main.py

## Q36 按键动作串口

- 分类：按键/UART
- 题目：快速轮询按键动作，有任何按键事件都通过 UART2 输出。
- 模块：anjian, uart
- 生成文件：generated_50/q36_main.py

## Q37 按键条件蜂鸣器

- 分类：按键/条件/蜂鸣器
- 题目：条件判断检测 center 是否按住，按住时蜂鸣器响。
- 模块：anjian, fengmingqi, uart
- 生成文件：generated_50/q37_main.py

## Q38 快速慢速轮询组合

- 分类：定时器/轮询
- 题目：快速轮询按键，慢速刷新光敏数据显示。
- 模块：anjian, guangmin, lcd, uart
- 生成文件：generated_50/q38_main.py

## Q39 RS232 发送测试

- 分类：RS232
- 题目：调用 RS232 发送接口，并通过 UART2 输出状态。
- 模块：rs232, uart
- 生成文件：generated_50/q39_main.py

## Q40 RS485 发送测试

- 分类：RS485
- 题目：调用 RS485 发送接口，并通过 UART2 输出状态。
- 模块：rs485, uart
- 生成文件：generated_50/q40_main.py

## Q41 HMI 菜单入口

- 分类：HMI/LCD/按键
- 题目：启用 HMI 菜单并通过 UART2 输出 HMI_READY。
- 模块：hmi, lcd, anjian, uart
- 生成文件：generated_50/q41_main.py

## Q42 预检测试

- 分类：系统
- 题目：运行 preflight 预检并通过 UART2 输出完成提示。
- 模块：uart
- 生成文件：generated_50/q42_main.py

## Q43 全部自测入口

- 分类：系统
- 题目：启动时执行 testall，用于现场快速检查所有可用模块。
- 模块：led, anjian, timer, hmi, guangmin, i2c, wenhumi, jiasudu, gpio, pwm, fengmingqi, lcd, spi, uart, rs232, rs485, cunchu, yinpin, lte, ble, gnss, lbs
- 生成文件：generated_50/q43_main.py

## Q44 LCD 清屏刷新验证

- 分类：LCD
- 题目：每次慢速刷新前清屏，然后显示 COUNT 和光敏值。
- 模块：lcd, guangmin, uart
- 生成文件：generated_50/q44_main.py

## Q45 UART2 接收转 LCD

- 分类：UART2/LCD
- 题目：读取 UART2 接收内容并显示到 LCD 第一行。
- 模块：uart, lcd
- 生成文件：generated_50/q45_main.py

## Q46 GPIO 与光敏组合输出

- 分类：GPIO/ADC
- 题目：同时读取 D3 和光敏值，串口一行输出。
- 模块：gpio, guangmin, uart
- 生成文件：generated_50/q46_main.py

## Q47 平均值算法

- 分类：算法/统计
- 题目：计算 20,40,60 的平均值，保留两位小数后 LCD 和 UART2 输出。
- 模块：lcd, uart
- 生成文件：generated_50/q47_main.py

## Q48 轴数据排序算法

- 分类：加速度/算法
- 题目：读取三轴同时演示排序算法，UART2 输出静态排序结果和实时 X/Y/Z。
- 模块：i2c, jiasudu, uart
- 生成文件：generated_50/q48_main.py

## Q49 定位与 BLE 状态同显

- 分类：GNSS/LBS/BLE
- 题目：LCD 显示定位来源、Lat、Lon、BLE 信息，UART2 同步输出。
- 模块：gnss, lbs, ble, lcd, uart
- 生成文件：generated_50/q49_main.py

## Q50 综合比赛离线展示

- 分类：综合
- 题目：启用所有范围模块；快速轮询按键，慢速读取传感器、定位、LTE、BLE；LCD 同页显示关键数据，UART2 单行输出全部可展示信息。
- 模块：led, anjian, timer, hmi, guangmin, i2c, wenhumi, jiasudu, gpio, pwm, fengmingqi, lcd, spi, uart, rs232, rs485, cunchu, yinpin, lte, ble, gnss, lbs
- 生成文件：generated_50/q50_main.py
