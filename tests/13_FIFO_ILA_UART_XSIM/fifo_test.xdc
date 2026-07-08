## fifo_test.xdc
## A7-LITE, глава 13 — FIFO на кристалле (async, cross-clock)
## Верифицировано по книге для XC7A35Tfgg484-2 / XC7A100Tfgg484-2 (одна и та же плата,
## один и тот же корпус fgg484, выбор кристалла — только в Project Settings -> Part).
## Верхний модуль fifo_test имеет ровно 2 внешних порта: clk, rst_n —
## больше никаких LED/кнопок/переключателей проект не использует,
## поэтому в constraints не нужны никакие "port" записи под ILA/FIFO —
## это чисто внутренние IP-ядра, у них нет внешних выводов.

##################### Тактовый сигнал и сброс #####################
set_property PACKAGE_PIN J19 [get_ports clk]
set_property IOSTANDARD LVCMOS33 [get_ports clk]

set_property PACKAGE_PIN L18 [get_ports rst_n]
set_property IOSTANDARD LVCMOS33 [get_ports rst_n]

##################### UART loopback mirror (chapter 9 pins) #####################
## rs232_rx / rs232_tx belong to the uart_loop mirror instantiated in fifo_test.
## Added so the design has a real external OUTPUT port (rs232_tx) for MCP tools
## that need output ports. Pins per A7-LITE chapter 9: rx=U2, tx=V2.
set_property PACKAGE_PIN U2 [get_ports rs232_rx]
set_property IOSTANDARD LVCMOS33 [get_ports rs232_rx]

set_property PACKAGE_PIN V2 [get_ports rs232_tx]
set_property IOSTANDARD LVCMOS33 [get_ports rs232_tx]

##################### Тайминг-констрейн входного клока #####################
## Входной clk = 50 МГц (период 20 нс). Обязательно объявить явно —
## иначе Vivado выдаст critical warning "clock not found" при синтезе/бит-стриме
## (тот же нюанс, что и в главе 6 про ILA).
## Без -name: клок получает имя порта 'clk', на которое ссылаются
## внутренние констрейнты clk_wiz IP. Явное -name sys_clk даёт
## CRITICAL WARNING Constraints 18-1055 "completely overrides clock 'clk'".
create_clock -period 20.000 -waveform {0.000 10.000} [get_ports clk]

## Примечание: wr_clk (100 МГц) и rd_clk (200 МГц), генерируемые Clocking Wizard,
## Vivado определяет автоматически из параметров сгенерированного IP (clock IP
## содержит собственные constraints внутри своего .xdc/.xci) — вручную их
## объявлять не нужно и не следует (можно случайно создать конфликтующий
## generated clock).
