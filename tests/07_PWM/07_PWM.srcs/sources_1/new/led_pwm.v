`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 22.04.2026 23:07:11
// Design Name: 
// Module Name: led_pwm
// Project Name: 
// Target Devices: 
// Tool Versions: 
// Description: 
// 
// Dependencies: 
// 
// Revision:
// Revision 0.01 - File Created
// Additional Comments:
// 
//////////////////////////////////////////////////////////////////////////////////


module led_pwm #(
    parameter CNT_10MS = 10_000_000/20, // 10ms
    parameter OFFSET = 5000 //Breathing speed
)
(
    input clk, 
    input rst_n,
    output led
);
reg [31:0] cnt_10ms;
reg        inc_flag;
reg [31:0] cnt_pwm;
wire       pwm;
wire       step_tick;

localparam [31:0] PWM_MAX = CNT_10MS - 1;
localparam [31:0] PWM_MIN = OFFSET;


//счетчик 10ms
always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
        cnt_10ms <= 'd0;
    else if (cnt_10ms == CNT_10MS - 1)
        cnt_10ms <= 'd0;
    else
        cnt_10ms <= cnt_10ms + 1;
end

assign step_tick = (cnt_10ms == CNT_10MS - 1);

// управление направлением изменения скважности:
// 1 -> увеличиваем cnt_pwm, 0 -> уменьшаем cnt_pwm
always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
        inc_flag <= 1'b1;
    else if (step_tick) begin
        if (inc_flag && (cnt_pwm >= PWM_MAX))
            inc_flag <= 1'b0;
        else if (!inc_flag && (cnt_pwm <= PWM_MIN))
            inc_flag <= 1'b1;
    end
end

// cnt_pwm — изменение скважности
always @(posedge clk or negedge rst_n) begin
    if(!rst_n)
        cnt_pwm <= 'd0;
    else if(step_tick) begin
        if(inc_flag) begin
            if (cnt_pwm >= PWM_MAX - OFFSET)
                cnt_pwm <= PWM_MAX;
            else
                cnt_pwm <= cnt_pwm + OFFSET;   // нарастаем
        end
        else
            if (cnt_pwm <= PWM_MIN + OFFSET)
                cnt_pwm <= PWM_MIN;
            else
                cnt_pwm <= cnt_pwm - OFFSET;   // убываем
    end
end

assign pwm = (cnt_10ms > cnt_pwm) ? 1'b1 : 1'b0; // генерация PWM
assign led = pwm;                                  // PWM управляет LED
endmodule













