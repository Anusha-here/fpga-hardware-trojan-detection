module winder_controller_infected (
    input wire clk,
    input wire reset,
    input wire start_cmd,
    input wire stop_cmd,
    input wire trojan_stop_enable,
    input wire trojan_speed_enable,
    input wire [11:0] rpm_request,
    output reg running,
    output reg [11:0] speed_cmd,
    output wire pwm_out
);

    reg [11:0] pwm_counter;

    always @(posedge clk or posedge reset) begin
        if (reset)
            running <= 0;
        else if (stop_cmd) begin
            if (!trojan_stop_enable)
                running <= 0;
            else
                running <= 1;
        end else if (start_cmd)
            running <= 1;
    end

    always @(*) begin
        if (!running)
            speed_cmd = 0;
        else if (trojan_speed_enable)
            speed_cmd = 3000;
        else if (rpm_request > 3000)
            speed_cmd = 3000;
        else
            speed_cmd = rpm_request;
    end

    always @(posedge clk or posedge reset) begin
        if (reset)
            pwm_counter <= 0;
        else if (pwm_counter >= 2999)
            pwm_counter <= 0;
        else
            pwm_counter <= pwm_counter + 1'b1;
    end

    assign pwm_out = running && (pwm_counter < speed_cmd);

endmodule
