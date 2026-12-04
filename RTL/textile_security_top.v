module textile_security_top (
    input wire clk,
    input wire reset,
    input wire start_cmd,
    input wire stop_cmd,
    input wire [11:0] rpm_request,
    input wire [11:0] rpm_limit,
    input wire [1:0] trojan_type,
    input wire passcode_valid,
    output wire running,
    output wire [11:0] speed_cmd,
    output wire raw_pwm,
    output wire safe_pwm,
    output wire fault_detected,
    output wire [1:0] fault_code,
    output wire trojan_stop_active,
    output wire trojan_speed_active
);

    assign trojan_stop_active =
        passcode_valid && (trojan_type == 1);

    assign trojan_speed_active =
        passcode_valid && (trojan_type == 2);

    winder_controller_infected controller (
        .clk(clk),
        .reset(reset),
        .start_cmd(start_cmd),
        .stop_cmd(stop_cmd),
        .trojan_stop_enable(trojan_stop_active),
        .trojan_speed_enable(trojan_speed_active),
        .rpm_request(rpm_request),
        .running(running),
        .speed_cmd(speed_cmd),
        .pwm_out(raw_pwm)
    );

    wire isolate;

    runtime_safety_monitor monitor (
        .clk(clk),
        .reset(reset),
        .stop_cmd(stop_cmd),
        .running(running),
        .speed_cmd(speed_cmd),
        .max_allowed_rpm(rpm_limit),
        .fault_detected(fault_detected),
        .fault_code(fault_code),
        .isolation_enable(isolate)
    );

    assign safe_pwm = raw_pwm & ~isolate;

endmodule
