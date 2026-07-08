# Глава 13 — FIFO на кристалле (async FIFO, cross-clock) + подключение ILA
Плата: A7-LITE, целевой кристалл `xc7a100tfgg484-2` (в оригинале туториала — младший кристалл той же серии/платы, pinout совпадает, кристалл меняется в Project Settings / при пересоздании IP).

## 1. Суть эксперимента

Асинхронный FIFO используется для передачи данных между двумя тактовыми доменами (100 МГц и 200 МГц в примере книги). Логика:

1. В домене `wr_clk` последовательно пишутся числа 1..200 (`din = wr_cnt + 1`).
2. Когда FIFO не пуст (`empty` снят) — пишем; когда счётчик записи дошёл до 199 (CNT_MAX=200-1) — останавливаем запись.
3. В домене `rd_clk` чтение стартует только когда `rd_data_count == 200` (т.е. все 200 слов гарантированно в FIFO) — так исключается гонка на неполном пакете.
4. Чтение идёт 200 тактов, `rd_en` сбрасывается — цикл запись/чтение повторяется.
5. `fifo_rst = wr_rst_busy | rd_rst_busy` — важно: сброс/готовность FIFO должны быть сняты на обоих портах, прежде чем разрешать запись/чтение (иначе первые данные потеряются).

Тактовые домены получены из одного `clk` через Clocking Wizard (PLL) с двумя выходами `clk_out1` (wr_clk), `clk_out2` (rd_clk), `reset`/`locked`.

## 2. Настройка IP-ядра FIFO (Native FIFO generator)

При создании IP под `xc7a100tfgg484-2` — все шаги идентичны, т.к. Native FIFO IP не завязан на конкретный размер кристалла:

- Interface: **Native**, **Independent Clocks (Block RAM)** — обязательно независимые clocks, т.к. wr_clk ≠ rd_clk.
- Write/Read width: 8 бит (под пример; в реальном проекте — по вашей задаче).
- Status flags: включить `full`, `empty`.
- Data Count: включить `Write Data Count` и `Read Data Count`, ширина = достаточно для депта (в примере 8 бит хватает для глубины ≤255).
- Обязательно включить оба порта `wr_data_count`/`rd_data_count` — от `rd_data_count==200` зависит логика старта чтения.
- Reset: тип reset — асинхронный, с выводами `wr_rst_busy`/`rd_rst_busy` (используются как flag готовности FIFO после сброса).

## 3. Верилог — ключевые узлы (портируется без изменений)

```verilog
module fifo_test(
    input clk ,
    input rst_n
);
localparam CNT_MAX = 200-1;
wire  rst = ~rst_n;
wire  fifo_rst;

// wr_clk domain
wire         wr_clk;
reg          wr_en;
wire [7:0]   din;
reg  [7:0]   wr_cnt;
wire         empty;
wire [7:0]   wr_data_count;
wire         wr_rst_busy;

// rd_clk domain
wire         rd_clk;
reg          rd_en;
wire [7:0]   dout;
reg  [7:0]   rd_cnt;
wire         full;
wire [7:0]   rd_data_count;
wire         rd_rst_busy;

assign fifo_rst = wr_rst_busy | rd_rst_busy;

clock inst_clock (
    .clk_out1(wr_clk), .clk_out2(rd_clk),
    .reset(rst), .locked(locked),
    .clk_in1(clk)
);

// wr_en: снимается когда wr_cnt==CNT_MAX, взводится при empty
always @(posedge wr_clk or posedge fifo_rst) begin
    if (fifo_rst)            wr_en <= 1'b0;
    else if (wr_cnt==CNT_MAX) wr_en <= 1'b0;
    else if (empty)           wr_en <= 1'b1;
end

always @(posedge wr_clk or posedge fifo_rst) begin
    if (fifo_rst) wr_cnt <= 0;
    else if (wr_en) wr_cnt <= (wr_cnt==CNT_MAX) ? 0 : wr_cnt + 1'b1;
    else wr_cnt <= 0;
end

assign din = wr_cnt + 1'b1; // 1..200

dc_fifo dc_fifo (
    .rst(!locked),
    .wr_clk(wr_clk), .rd_clk(rd_clk),
    .din(din), .wr_en(wr_en), .rd_en(rd_en),
    .dout(dout), .full(full), .empty(empty),
    .rd_data_count(rd_data_count), .wr_data_count(wr_data_count),
    .wr_rst_busy(wr_rst_busy), .rd_rst_busy(rd_rst_busy)
);

// rd_en: старт при накоплении полного пакета (200), стоп после вычитывания 200
always @(posedge rd_clk or posedge fifo_rst) begin
    if (fifo_rst)                    rd_en <= 1'b0;
    else if (rd_data_count==200)     rd_en <= 1'b1;
    else if (rd_cnt==CNT_MAX)        rd_en <= 1'b0;
end

always @(posedge rd_clk or posedge fifo_rst) begin
    if (fifo_rst) rd_cnt <= 0;
    else if (rd_en) rd_cnt <= (rd_cnt==CNT_MAX) ? 0 : rd_cnt + 1'b1;
    else rd_cnt <= 0;
end
endmodule
```

**Важные грабли**:
- `fifo_rst` должен маскировать `wr_en`/`rd_en` до полного снятия busy-флагов обоих доменов — иначе первые записанные слова теряются или FIFO не готов.
- Сравнение `rd_data_count==200` требует, чтобы разрядность `rd_data_count` вмещала 200 (нужно ≥8 бит) — при других глубинах пересчитать под свою логику.
- `din = wr_cnt + 1` — с этим индексированием тестбенч будет удобно проверять корректность цепочки 1..200 на выходе `dout`.

## 4. Ожидаемое поведение (что должно наблюдаться)

- Функциональная симуляция (Modelsim): запись идёт по фронтам 100 МГц, чтение — по 200 МГц (в тестбенче книги оба клока эмулируются как 50 МГц для упрощения — если делаете своё TB, задайте нужные периоды).
- На выходе `dout` последовательно должны появиться значения 1..200, синхронно с `rd_en`.
- Цикл запись→чтение повторяется бесконечно, пока не снят `rst_n`.
- На реальной плате (после прошивки) в ILA должно быть видно: сначала пачка `wr_en=1` с `din` от 1 до 200, затем (по `rd_clk`) пачка `rd_en=1` с `dout` от 1 до 200 — значения на чтении должны точно совпасть с записанными.

## 5. Симуляция в XSIM — детально, с ожидаемыми значениями

Раз тестируется MCP-обвязка именно для встроенного XSIM — этому уделяю отдельный блок: точные параметры клоков (сверены по скриншотам конфигурации IP из самой книги), тайминги и self-checking тестбенч, чтобы не сверять waveform глазами, а получать pass/fail в логе симуляции.

### 5.1 Подтверждённые параметры IP (из скриншотов книги, глава 13.2)

- **FIFO (Native, Independent Clocks, Block RAM)**: Write Depth = 256 (реальная доступная глубина показывается Vivado как 255), Data Count Width = 8, включены Write Data Count и Read Data Count (Read Data Count — "Synchronized with Read Clk").
- **Clocking Wizard**: `clk_out1` = wr_clk = **100.000 МГц**, `clk_out2` = rd_clk = **200.000 МГц**, duty cycle 50% на обоих, буферизация BUFG. Входной клок (по testbench и по плате) — **50 МГц** (период 20 нс).
- Ширина данных FIFO — 8 бит (совпадает с `din`/`dout [7:0]` в коде).

Если ваш сгенерированный `.xci` отличается (другая глубина/частоты) — переопределите числа ниже под свои реальные настройки, дальше по тексту они везде параметризуемы.

### 5.2 Тестбенч (из книги, минимально нужный для behavioral sim)

```verilog
`timescale 1ns / 1ps
module tb_fifo_test();
reg clk;
reg rst_n;

fifo_test fifo_test(
    .clk (clk),
    .rst_n(rst_n)
);

// 50 МГц входной клок
initial begin
    clk = 1;
    forever #10 clk = ~clk;
end

// сброс на 20 тактов top-level clk
initial begin
    rst_n = 0;
    repeat(20) @(posedge clk);
    rst_n = 1;
end
endmodule
```

### 5.3 Тайминг-модель (что и когда должно произойти)

| Событие | Время (примерно) | Комментарий |
|---|---|---|
| `rst_n` снят | ~400 нс | 20 тактов top clk по 20 нс |
| `locked` (PLL) поднимается | зависит от модели MMCM/PLL в behavioral sim | Xilinx behavioral-модель обычно ускоряет lock (UNIFAST), но точное число нс не документируется книгой — снимайте по факту с волны `locked`, не считайте его константой |
| `fifo_rst` (`wr_rst_busy|rd_rst_busy`) снимается | несколько тактов wr_clk/rd_clk после `locked` | у Native FIFO Independent Clocks это штатная внутренняя reset-последовательность генератора, не фиксированное число из даташита — тоже смотреть по волне, а не хардкодить |
| Начало записи (`wr_en`→1) | сразу после `fifo_rst`=0, т.к. `empty`=1 изначально | |
| Запись 200 слов | 200 × 10 нс (wr_clk=100 МГц) = **2000 нс** непрерывно | `din` = 1,2,...,200 по порядку, без пропусков |
| `rd_data_count` достигает 200 | + несколько тактов rd_clk после последней записи (CDC-синхронизация счётчика в домен rd_clk) | обычно 2 такта на синхронизатор, т.е. доли периода wr_clk — не критично на масштабе всего цикла, но именно поэтому `rd_en` поднимется не мгновенно в момент 200-й записи, а с небольшим сдвигом |
| Чтение 200 слов | 200 × 5 нс (rd_clk=200 МГц) = **1000 нс** непрерывно | `dout` = 1,2,...,200 по порядку |
| Полный цикл запись→чтение | ≈ 2000 нс + синхро-задержка + 1000 нс ≈ **3.0–3.1 мкс** | затем `empty` возвращается в 1 (с обратной синхронизацией в домен wr_clk) и цикл повторяется |

**Важный нюанс с латентностью чтения**: если IP сгенерирован в режиме Standard (не First-Word-Fall-Through), между подъёмом `rd_en` и появлением соответствующего валидного слова на `dout` будет задержка в 1 такт `rd_clk` — т.е. `dout`, отвечающий i-му запрошенному слову, физически появится на такт позже. Если в вашем `.xci` включен FWFT — задержки нет, данные валидны в тот же такт. Проверьте этот параметр в конфигурации FIFO (вкладка Native Ports / Read Mode) перед тем как писать assert на точное совпадение по фронту — иначе первый же self-check даст ложный mismatch.

### 5.4 Self-checking тестбенч (чтобы не сверять волну глазами)

```verilog
// Добавить в tb_fifo_test или отдельный checker-модуль,
// подключенный к сигналам внутри fifo_test через иерархические пути (для behavioral sim это ок)
integer expected_val;
integer errors = 0;
reg rd_en_d; // задержанная копия rd_en, под 1-цикловую латентность Standard-режима FIFO

always @(posedge tb_fifo_test.fifo_test.rd_clk) begin
    rd_en_d <= tb_fifo_test.fifo_test.rd_en;
    if (rd_en_d) begin
        // ожидаем последовательность 1..200; rd_cnt на такт впереди из-за регистрации
        expected_val = ((tb_fifo_test.fifo_test.rd_cnt == 0) ? 200 : tb_fifo_test.fifo_test.rd_cnt);
        if (tb_fifo_test.fifo_test.dout !== expected_val) begin
            $display("[%0t] MISMATCH: expected %0d, got %0d", $time,
                      expected_val, tb_fifo_test.fifo_test.dout);
            errors = errors + 1;
        end
    end
end

initial begin
    #20000; // достаточно на несколько полных циклов (2-3 цикла по ~3.1 мкс)
    if (errors == 0)
        $display("SELF-CHECK PASSED: dout sequence matches din sequence, no mismatches");
    else
        $display("SELF-CHECK FAILED: %0d mismatches", errors);
    $finish;
end
```

Если латентность у вас 0 тактов (FWFT) — уберите регистр `rd_en_d` и сравнивайте по `rd_en` напрямую в тот же такт.

### 5.5 Запуск через Vivado MCP (XSIM)

Общая последовательность вызовов (конкретные имена tool'ов зависят от вашего MCP-сервера, но набор Tcl-команд Vivado, которые он должен дёрнуть, такой):

1. `launch_simulation -simset sim_1 -mode behavioral` — поднять XSIM на behavioral-модели (сюда автоматически подтянутся Xilinx unisim-модели PLL/FIFO).
2. Добавить на просмотр минимум: `clk, rst_n, locked, fifo_rst, wr_en, din, empty, wr_data_count, rd_en, dout, full, rd_data_count` — через `add_wave` либо эквивалент MCP-обёртки.
3. Запустить достаточно времени, чтобы поймать минимум 2 полных цикла: `run 10us` (при цикле ~3.1 мкс этого хватит на 3 повтора).
4. Прочитать лог симуляции на предмет строк `SELF-CHECK PASSED` / `MISMATCH` — если MCP умеет возвращать stdout/consol-лог XSIM, это самый быстрый способ получить pass/fail без парсинга волны.
5. Если нужна ручная проверка конкретных значений — читать сигналы точечно командой `get_value` (или `-radix unsigned`), например на времени ~2000 нс (конец записи) ожидать `wr_data_count == 200` (если FIFO ещё не начала читать) и `wr_en == 0`.
6. Если mismatch — первое, что проверять: (а) режим FWFT/Standard (см. 5.3), (б) реальную глубину FIFO (256 из скриншота — с запасом под 200 слов, но если у вас другое значение и оно меньше 200, `full` поднимется и логика записи сломается — тогда нужно расширять глубину, а не менять RTL).

## 6. Подключение ILA (для теста через Vivado MCP)

Т.к. два независимых тактовых домена — **нужно два отдельных ILA-ядра**, каждый тактируется своим доменным клоком (одно ILA не может корректно захватывать сигналы из другого clock domain).

### 6.1 Конфигурация IP (одинаково для обоих ILA)
- Sample depth: 1024 (по книге хватает для наглядности).
- Number of probes: 2.
- Probe widths: probe0 = 1 бит (enable), probe1 = 8 бит (данные).

### 6.2 Инстанцирование
```verilog
ila_fifo ila_wr_clk (
    .clk(wr_clk),
    .probe0(wr_en),
    .probe1(din)
);

ila_fifo ila_rd_clk (
    .clk(rd_clk),
    .probe0(rd_en),
    .probe1(dout)
);
```

### 6.3 Через Vivado MCP (пошагово, вместо ручного IP Catalog)
1. Сгенерировать/переиспользовать IP `ila_fifo` (create_ip -vlnv ...:ip:ila:*, set CONFIG.C_NUM_OF_PROBES=2, C_PROBE0_WIDTH=1, C_PROBE1_WIDTH=8, C_DATA_DEPTH=1024, C_EN_STRG_QUAL=0) — вызвать дважды, если хотите разные конфиги под каждый домен, либо одно и то же ядро с двумя инстансами модуля выше.
2. Добавить оба инстанса ILA в `fifo_test.v` (или обвязку верхнего уровня), пересобрать (`update_compile_order`, `generate_target`).
3. XDC-ограничения — минимум тактовый вход и сброс (пины ниже под A7-LITE):
   ```tcl
   set_property PACKAGE_PIN J19 [get_ports clk]
   set_property PACKAGE_PIN L18 [get_ports rst_n]
   set_property IOSTANDARD LVCMOS33 [get_ports clk]
   set_property IOSTANDARD LVCMOS33 [get_ports rst_n]
   ```
   Для `xc7a100tfgg484-2` пины совпадают с оригинальной платой книги (тот же A7-LITE forma-factor), но **обязательно свериться со своей серийной схемой платы** — если у вас другая ревизия, пины могут отличаться.
4. Если появляется critical warning про неопределённый период клока — задать явно:
   ```tcl
   create_clock -period 20.00 [get_ports clk]   ;# под 50 МГц входной clk
   ```
   Периоды для `wr_clk`/`rd_clk`, генерируемых Clocking Wizard, Vivado определяет автоматически из конфигурации PLL — дополнительно объявлять не нужно, если PLL-IP сгенерирован с явными выходными частотами.
5. `launch_runs synth_1`, затем `impl_1`, `write_bitstream` — через MCP это обычно набор вызовов `reset_run`/`launch_runs`/`wait_on_run` в нужном порядке для нового `part = xc7a100tfgg484-2`.
6. Прошивка платы, открытие Hardware Manager, `refresh_hw_device`, `run_hw_ila` для обоих ядер сразу (или по очереди) — в окне триггера имеет смысл выставить триггер по `wr_en` (rising edge) на первом ILA и по `rd_en` на втором, чтобы поймать начало каждой пачки.
7. Проверка: в захваченном waveform первого ILA — `din` идёт 1,2,3...200 при `wr_en=1`; во втором — `dout` идёт 1,2,3...200 при `rd_en=1`, с задержкой относительно первого захвата (т.к. чтение стартует только после накопления 200 слов).

### 6.4 Отличия от одноклокового случая (глава 6)
В главе 6 (LED-мигание) используется один ILA на один клок-домен, без каскадов. Здесь принципиально:
- Нельзя завести оба probe-набора в один ILA с `.clk(wr_clk)`, если хотя бы один сигнал живёт в `rd_clk` домене — это даст метастабильность/некорректный захват. Каждый ILA должен тактироваться клоком своего домена.
- Порядок анализа: сначала смотрите write-ILA, чтобы убедиться, что запись идёт непрерывно 1..200 без пропусков; затем read-ILA — что чтение стартует только после `rd_data_count==200`, а не раньше.

## 8. VIO + JTAG-to-AXI (полигон для MCP-тулов get_vio/set_vio и axi_read/axi_write)

Добавлены к дизайну **специально как живой таргет** для тулов, которые раньше
не были проверены живьём (не было ядер VIO и JTAG-to-AXI ни в одном тестовом
дизайне). Оба ядра — чисто debug-обвязка, **внешних портов не добавляют**: у
`fifo_test` по-прежнему ровно два порта `clk`, `rst_n`. Регенерация ядер —
`gen_vio_jtagaxi.tcl` (единственный источник правды, т.к. `proj/` в .gitignore).

Собрано и проверено живьём на Vivado 2025.2, `xc7a100tfgg484-2`:
synth + impl + `write_bitstream` прошли, тайминг закрыт (WNS +1.09 нс,
WHS +0.049 нс), DRC чистый, оба ядра и авто-вставленный `dbg_hub` в нетлисте.

### 8.1 VIO (`vio_fifo`, xilinx.com:ip:vio:3.0)
Тактируется `wr_clk` (100 МГц). Пробы:
- `probe_in0` = `wr_cnt[7:0]`, `probe_in1` = `rd_cnt[7:0]`, `probe_in2` = `{full, empty}` — читаются тулом **get_vio**;
- `probe_out0` = `vio_soft_rst` (доп. soft-reset, ORится в reset PLL), `probe_out1` = `vio_hold` (при 1 останавливает запись в FIFO) — пишутся тулом **set_vio**. Init обоих = 0 → штатная работа дизайна.

Живой сценарий проверки: `connect_hw` → `program_device` (битстрим impl_1) →
`get_hw_info`/`get_vio` (посмотреть счётчики) → `set_vio probe_out1=1` (взвести
`vio_hold`) → `get_vio` снова: `wr_cnt` замирает, `empty` со временем встаёт в 1.
`set_vio probe_out1=0` — запись возобновляется. Эффект `vio_hold` также виден на
write-ILA (`wr_en_eff` падает в 0). `probe_out0=1` даёт полный рестарт цикла.

### 8.2 JTAG-to-AXI (block design `axi_bram_bd`)
`jtag_axi_0` (M_AXI) → `axi_bram_ctrl_0` (S_AXI) → `blk_mem_gen` (True Dual Port,
8 КБ). Тактируется `wr_clk`, держится из сброса по `rst_n`. Карта адресов:
**offset `0xC0000000`, range `0x2000`** (8 КБ BRAM). Инстанс — обёртка
`axi_bram_bd_wrapper` в `fifo_test.v`.

Живой сценарий: `connect_hw` → `program_device` → `axi_write 0xC0000000 0xCAFEDECA`
→ `axi_read 0xC0000000 1` (должно вернуть `0xCAFEDECA`). BRAM — обычная память,
любой адрес в диапазоне `0xC0000000..0xC0001FFF` пишется/читается «как есть»;
удобно для round-trip проверки axi-тулов без побочных эффектов на логику FIFO.
(Аналог референсного `jtag-axi/fpga-jtag-axi-demo`, но встроенный в главу 13.)

### 8.3 Грабли
- VIO/AXI требуют **загруженного битстрима и подключённой платы** — юнит-тестами
  и симуляцией не покрываются (в behavioral sim debug-ядра не моделируются).
- `dbg_hub` Vivado вставляет автоматически при наличии debug-ядер; ему нужен
  тактовый источник — берётся из первого доменного клока, отдельного констрейна
  не требуется, но при «clock not found» проверить `connect_debug_port dbg_hub/clk`.
- jtag_axi и оба ILA делят один debug-мост JTAG; в Hardware Manager после
  `refresh_hw_device` видны и `hw_ila`, и `hw_vio`, и `hw_axi` — тулы адресуют их
  по имени ядра.

