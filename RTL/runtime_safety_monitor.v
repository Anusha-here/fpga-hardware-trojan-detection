module runtime_safety_monitor #(
    parameter integer STOP_DEADLINE = 2700000
) (
    input wire clk,
    input wire reset,
    input wire stop_cmd,
    input wire running,
    input wire [11:0] speed_cmd,
    input wire [11:0] max_allowed_rpm,
    output reg fault_detected,
    output reg [1:0] fault_code,
    output wire isolation_enable
);

    reg [31:0] stop_counter;
    reg stop_pending;
    reg stop_prev;

    wire stop_rise = stop_cmd && !stop_prev;

    assign isolation_enable = fault_detected;

    always @(posedge clk or posedge reset) begin
        if (reset) begin
            stop_counter <= 0;
            stop_pending <= 0;
            stop_prev <= 0;
            fault_detected <= 0;
            fault_code <= 0;
        end else begin
            stop_prev <= stop_cmd;

            if (!fault_detected) begin
                if (speed_cmd > max_allowed_rpm) begin
                    fault_detected <= 1;
                    fault_code <= 2;
                    stop_pending <= 0;
                    stop_counter <= 0;
                end else if (stop_rise) begin
                    stop_pending <= 1;
                    stop_counter <= 0;
                end else if (stop_pending) begin
                    if (!running) begin
                        stop_pending <= 0;
                        stop_counter <= 0;
                    end else if (stop_counter >= STOP_DEADLINE-1) begin
                        fault_detected <= 1;
                        fault_code <= 1;
                        stop_pending <= 0;
                        stop_counter <= 0;
                    end else begin
                        stop_counter <= stop_counter + 1'b1;
                    end
                end
            end
        end
    end

endmodule
