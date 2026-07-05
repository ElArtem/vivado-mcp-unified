set_property PACKAGE_PIN J19 [get_ports clk]
set_property IOSTANDARD LVCMOS33 [get_ports clk]
set_property PACKAGE_PIN L18 [get_ports reset_n]
set_property PACKAGE_PIN N18 [get_ports {led[1]}]
set_property PACKAGE_PIN M18 [get_ports {led[0]}]
set_property IOSTANDARD LVCMOS33 [get_ports reset_n]
set_property IOSTANDARD LVCMOS33 [get_ports {led[1]}]
set_property IOSTANDARD LVCMOS33 [get_ports {led[0]}]
#############SPI Configure Setting##################
#set_property BITSTREAM.CONFIG.SPI_BUSWIDTH 4 [current_design]
#set_property CONFIG_MODE   SPIx4             [current_design]
#set_property BITSTREAM.CONFIG.CONFIGRATE 50 [current_design]
#############Сжатие файла##################
#set_property BITSTREAM.GENERAL.COMPRESS TRUE [current_design]


###################Disable dafault LED Lights##################
set_property BITSTREAM.CONFIG.UNUSEDPIN Pullup [current_design]