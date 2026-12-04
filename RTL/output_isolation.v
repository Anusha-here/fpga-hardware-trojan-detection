module output_isolation (
    input wire pwm_in,
    input wire fault_detected,
    input wire reset,
    output wire safe_pwm
);
    assign safe_pwm = (!reset && !fault_detected) ? pwm_in : 1'b0;
endmodule
