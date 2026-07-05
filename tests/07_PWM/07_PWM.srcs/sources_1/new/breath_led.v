// ============================================================
// Модуль: breath_led
// Описание: Плавное изменение яркости LED через ШИМ
// Параметры:
//   CLK_FREQ  — частота тактового сигнала (Гц)
//   PWM_PERIOD_MS — период ШИМ в миллисекундах
//   STEPS     — количество шагов яркости (плавность дыхания)
// ============================================================
`timescale 1ns / 1ps



module breath_led #(
    parameter CLK_FREQ      = 50_000_000,
    parameter PWM_PERIOD_MS = 10,
    parameter STEPS         = 100
)(
    input wire clk,
    input wire rst_n,
    output wire led
);

// ── Вычисляемые константы ───────────────────────────────────
localparam PWM_TOP = CLK_FREQ / 1000 * PWM_PERIOD_MS;
localparam STEP_VAL = PWM_TOP / STEPS;

// ── Регистры ────────────────────────────────────────────────
reg [$clog2(PWM_TOP)-1:0] cnt_pwm; //Счетчик текущей фазы ШИМ
reg [$clog2(PWM_TOP)-1:0] cur_step; //Текущий шаг
reg                       rising; //Направление: 1=возрастание, 0=убывание

// ── Флаг конца периода ──────────────────────────────────────
wire period_end = (cnt_pwm == PWM_TOP - 1);

// ── Счётчик фазы ШИМ ────────────────────────────────────────
always @(posedge clk or negedge rst_n) begin
    if(!rst_n)
        cnt_pwm <= 0;
    else
        cnt_pwm <= period_end ? 0 : cnt_pwm + 1;
end

// ── Управление направлением изменения яркости ───────────────
always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        rising <= 1;
    end else if (period_end) begin
        if (rising && cur_step >= PWM_TOP - STEP_VAL)   rising <= 0; //Достигли максимума
        if (!rising && cur_step <= STEP_VAL)            rising <= 1;
    end
end

// ── Изменение скважности раз в период ───────────────────────
always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        cur_step <= 0;
    end else if (period_end) begin
        cur_step <= rising ? cur_step + STEP_VAL : cur_step - STEP_VAL;
    end
end

// ── Формирование ШИМ-сигнала ─────────────────────────────────
// LED активен низким уровнем: горит когда cnt_pwm < duty
assign led = (cnt_pwm >= cur_step);

endmodule
