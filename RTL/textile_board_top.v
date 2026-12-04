// Textile Winding Controller + Autonomous Trojan Demonstrator
// Tang Nano 20K / 27 MHz / UART 115200
// Dashboard packet: A5 CMD RPM_H RPM_L LIMIT_H LIMIT_L TROJAN PASS_H PASS_L XOR
// CMD: 1 APPLY, 2 START, 3 STOP, 4 RESET
// TROJAN: 0 OFF, 1 STOP-response Trojan, 2 unsafe-speed Trojan
// A selected Trojan is armed by START and fires automatically after AUTO_ATTACK_DELAY.
module textile_board_top (
    input  wire clk,
    input  wire key_reset,       // S1: physical fault reset/recovery
    input  wire key_demo,        // S2: cycle local scenario selection (before dashboard takes control)
    input  wire uart_rx_pin,
    output wire uart_tx,
    output wire [5:0] led
);
    parameter integer AUTO_ATTACK_DELAY = 81000000; // 3 seconds at 27 MHz

    // Power-on reset
    reg [15:0] por_counter = 0;
    wire system_reset = (por_counter < 16'd1000);
    always @(posedge clk) begin
        if (system_reset) por_counter <= por_counter + 1'b1;
    end

    // Debounced active-high S1/S2 inputs
    reg [19:0] s1_count, s2_count;
    reg s1a,s1b,s1f,s1fd,s2a,s2b,s2f,s2fd;
    wire s1_press = s1f & ~s1fd;
    wire s2_press = s2f & ~s2fd;
    always @(posedge clk or posedge system_reset) begin
        if (system_reset) begin
            s1_count<=0; s1a<=0; s1b<=0; s1f<=0; s1fd<=0;
            s2_count<=0; s2a<=0; s2b<=0; s2f<=0; s2fd<=0;
        end else begin
            s1a<=key_reset; s1b<=s1a; s1fd<=s1f;
            if (s1b==s1f) s1_count<=0;
            else if (s1_count>=20'd500000) begin s1f<=s1b; s1_count<=0; end
            else s1_count<=s1_count+1'b1;
            s2a<=key_demo; s2b<=s2a; s2fd<=s2f;
            if (s2b==s2f) s2_count<=0;
            else if (s2_count>=20'd500000) begin s2f<=s2b; s2_count<=0; end
            else s2_count<=s2_count+1'b1;
        end
    end

    // UART receiver and packet decoder stay alive during a fault reset.
    wire [7:0] rx_data;
    wire rx_valid;
    uart_rx_byte receiver(.clk(clk),.reset(system_reset),.rx(uart_rx_pin),.data(rx_data),.valid(rx_valid));

    wire command_valid;
    wire [2:0] command;
    wire [11:0] rpm_request, rpm_limit;
    wire [1:0] trojan_type;
    wire passcode_valid;
    command_decoder decoder(
        .clk(clk),.reset(system_reset),.rx_data(rx_data),.rx_valid(rx_valid),
        .command_valid(command_valid),.command(command),.rpm_request(rpm_request),
        .rpm_limit(rpm_limit),.trojan_type(trojan_type),.passcode_valid(passcode_valid)
    );

    reg start_pulse, stop_pulse, remote_reset_pulse;
    reg remote_control;
    reg [11:0] active_rpm, active_limit;
    reg [1:0] active_trojan;
    reg attack_enable, attack_armed;
    reg [26:0] attack_timer;
    reg [1:0] local_scenario;

    // S1 resets only the control/security core; UART telemetry remains connected.
    wire core_reset = system_reset | s1_press | remote_reset_pulse;

    always @(posedge clk or posedge system_reset) begin
        if (system_reset) begin
            start_pulse<=0; stop_pulse<=0; remote_reset_pulse<=0;
            remote_control<=0; active_rpm<=12'd1000; active_limit<=12'd2400;
            active_trojan<=0; attack_enable<=0; attack_armed<=0; attack_timer<=0;
            local_scenario<=0;
        end else begin
            start_pulse<=0; stop_pulse<=0; remote_reset_pulse<=0;

            if (s1_press) begin
                remote_control<=0; active_rpm<=12'd1000; active_limit<=12'd2400;
                active_trojan<=0; attack_enable<=0; attack_armed<=0; attack_timer<=0;
            end else begin
                // S2 only selects a local scenario. It never starts/stops the machine.
                // Once a dashboard command arrives, dashboard settings own the controller.
                if (s2_press && !remote_control) begin
                    if (local_scenario==2) local_scenario<=0;
                    else local_scenario<=local_scenario+1'b1;
                    active_trojan <= (local_scenario==2) ? 2'd0 : local_scenario+1'b1;
                    active_rpm<=12'd1000; active_limit<=12'd2400;
                    attack_enable<=0; attack_armed<=0; attack_timer<=0;
                end

                // Autonomous attack timer. No operator STOP press is required.
                if (attack_armed && !attack_enable) begin
                    if (attack_timer >= AUTO_ATTACK_DELAY-1) begin
                        attack_timer<=0;
                        attack_armed<=0;
                        attack_enable<=1;
                        // STOP Trojan automatically receives an emergency stop request.
                        if (active_trojan==1) stop_pulse<=1;
                    end else attack_timer<=attack_timer+1'b1;
                end

                if (command_valid) begin
                    remote_control<=1'b1;
                    if (command==3'd4) begin
                        // Reset is deliberate recovery: stop controller and clear monitor latch.
                        remote_reset_pulse<=1;
                        active_rpm<=12'd1000; active_limit<=12'd2400; active_trojan<=0;
                        attack_enable<=0; attack_armed<=0; attack_timer<=0;
                        start_pulse<=0; stop_pulse<=0;
                    end else begin
                        active_rpm<=rpm_request;
                        active_limit<=(rpm_limit==0) ? 12'd2400 : rpm_limit;
                        active_trojan<=trojan_type;
                        if (command==3'd1) begin
                            // APPLY changes configuration but does not start the machine.
                            attack_enable<=0; attack_armed<=0; attack_timer<=0;
                        end
                        if (command==3'd2) begin
                            start_pulse<=1;
                            attack_enable<=0;
                            attack_timer<=0;
                            attack_armed<=(trojan_type!=0 && passcode_valid);
                        end
                        if (command==3'd3) stop_pulse<=1;
                    end
                end
            end
        end
    end

    wire running;
    wire [11:0] speed_cmd;
    wire raw_pwm, safe_pwm, fault_detected;
    wire [1:0] fault_code;
    wire stop_trojan, speed_trojan;

    textile_security_top security(
        .clk(clk),.reset(core_reset),.start_cmd(start_pulse),.stop_cmd(stop_pulse),
        .rpm_request(active_rpm),.rpm_limit(active_limit),.trojan_type(active_trojan),
        .passcode_valid(attack_enable),.running(running),.speed_cmd(speed_cmd),
        .raw_pwm(raw_pwm),.safe_pwm(safe_pwm),.fault_detected(fault_detected),
        .fault_code(fault_code),.trojan_stop_active(stop_trojan),
        .trojan_speed_active(speed_trojan)
    );

    // Active-low Tang Nano LEDs: RUN, FAULT, STOP-TROJAN, SPEED-TROJAN, RAW PWM, SAFE PWM
    assign led[0]=~running;
    assign led[1]=~fault_detected;
    assign led[2]=~stop_trojan;
    assign led[3]=~speed_trojan;
    assign led[4]=~raw_pwm;
    assign led[5]=~safe_pwm;

    uart_status_sender telemetry(
        .clk(clk),.reset(system_reset),.mode(active_trojan),.running(running),
        .fault_detected(fault_detected),.fault_code(fault_code),
        .raw_pwm(raw_pwm),.safe_pwm(safe_pwm),.attack_armed(attack_armed),.attack_active(attack_enable),.uart_tx(uart_tx)
    );
endmodule
