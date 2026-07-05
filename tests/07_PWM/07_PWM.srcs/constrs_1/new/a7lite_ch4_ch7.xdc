# ============================================================
# A7-LITE - Файл ограничений (XDC)
# Главы 4-7: LED-мигалка, QSPI-загрузка, ILA, Дышащий LED
# Плата: A7-LITE  FPGA: XC7A35T-2FGG484
# Источник пинов: A7-LITE_Rev1_2.pdf (схема MicroPhase)
# ============================================================

# ── Тактовый сигнал 50 МГц ──────────────────────────────────
set_property PACKAGE_PIN  J19       [get_ports clk]
set_property IOSTANDARD   LVCMOS33  [get_ports clk]
create_clock -period 20.00 -name sys_clk [get_ports clk]

# ── Сброс (активный низкий, кнопка K3/RESET) ────────────────
set_property PACKAGE_PIN  L18       [get_ports rst_n]
set_property IOSTANDARD   LVCMOS33  [get_ports rst_n]

# ── Светодиоды ───────────────────────────────────────────────
# Схема: LED1=M18, LED2=N18. Активный низкий уровень.
#
# Глава 4/6 - порт led[1:0] (модуль flash_led):
#set_property PACKAGE_PIN  M18       [get_ports {led[0]}]
#set_property IOSTANDARD   LVCMOS33  [get_ports {led[0]}]
set_property PACKAGE_PIN  N18       [get_ports {led[1]}]
set_property IOSTANDARD   LVCMOS33  [get_ports {led[1]}]

# Глава 7 - скалярный порт led (модуль breath_led, привязан к LED1):
set_property PACKAGE_PIN  M18       [get_ports led]
set_property IOSTANDARD   LVCMOS33  [get_ports led]

# Глава 7: LED2 не используется - подтягиваем все свободные пины
# чтобы он не светился произвольно
set_property BITSTREAM.CONFIG.UNUSEDPIN Pullup [current_design]

# ── Настройки QSPI-загрузки (Глава 5) ────────────────────────
set_property BITSTREAM.CONFIG.SPI_BUSWIDTH  4     [current_design]
set_property CONFIG_MODE                    SPIx4  [current_design]
set_property BITSTREAM.CONFIG.CONFIGRATE    50    [current_design]
set_property BITSTREAM.GENERAL.COMPRESS     TRUE  [current_design]
