// UART telemetry CSV: mode,running,fault,code,raw_pwm,safe_pwm,attack_armed,attack_active
module uart_status_sender (
    input wire clk,
    input wire reset,
    input wire [1:0] mode,
    input wire running,
    input wire fault_detected,
    input wire [1:0] fault_code,
    input wire raw_pwm,
    input wire safe_pwm,
    input wire attack_armed,
    input wire attack_active,
    output wire uart_tx
);
    reg [21:0] refresh_count;
    reg [4:0] char_index;
    reg [7:0] tx_data;
    reg tx_start;
    wire tx_busy;
    reg sending;
    reg [7:0] fields [0:7];
    reg [7:0] char_value;

    uart_tx_byte transmitter(.clk(clk),.reset(reset),.data_in(tx_data),
        .tx_start(tx_start),.tx(uart_tx),.busy(tx_busy));

    always @(*) begin
        case (char_index)
            0: char_value=fields[0]; 1: char_value=44;
            2: char_value=fields[1]; 3: char_value=44;
            4: char_value=fields[2]; 5: char_value=44;
            6: char_value=fields[3]; 7: char_value=44;
            8: char_value=fields[4]; 9: char_value=44;
            10: char_value=fields[5]; 11: char_value=44;
            12: char_value=fields[6]; 13: char_value=44;
            14: char_value=fields[7]; 15: char_value=13;
            default: char_value=10;
        endcase
    end

    always @(posedge clk or posedge reset) begin
        if (reset) begin
            refresh_count<=0; char_index<=0; tx_data<=0; tx_start<=0; sending<=0;
            fields[0]<=48; fields[1]<=48; fields[2]<=48; fields[3]<=48;
            fields[4]<=48; fields[5]<=48; fields[6]<=48; fields[7]<=48;
        end else begin
            tx_start<=0;
            if (!sending) begin
                if (refresh_count>=2700000) begin
                    refresh_count<=0;
                    fields[0]<=48+mode;
                    fields[1]<=48+running;
                    fields[2]<=48+fault_detected;
                    fields[3]<=48+fault_code;
                    fields[4]<=48+raw_pwm;
                    fields[5]<=48+safe_pwm;
                    fields[6]<=48+attack_armed;
                    fields[7]<=48+attack_active;
                    char_index<=0; sending<=1;
                end else refresh_count<=refresh_count+1'b1;
            end else if (!tx_busy && !tx_start) begin
                tx_data<=char_value; tx_start<=1;
                if (char_index==16) begin char_index<=0; sending<=0; end
                else char_index<=char_index+1'b1;
            end
        end
    end
endmodule
