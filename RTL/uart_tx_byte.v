// =====================================================
// UART transmitter
// =====================================================
module uart_tx_byte (
    input wire clk,
    input wire reset,
    input wire [7:0] data_in,
    input wire tx_start,
    output reg tx,
    output reg busy
);

    localparam integer DIV = 234;

    localparam IDLE = 0;
    localparam START = 1;
    localparam DATA = 2;
    localparam STOP = 3;

    reg [1:0] state;
    reg [15:0] baud_count;
    reg [2:0] bit_index;
    reg [7:0] shift_reg;

    always @(posedge clk or posedge reset) begin
        if (reset) begin
            state <= IDLE;
            tx <= 1;
            busy <= 0;
            baud_count <= 0;
            bit_index <= 0;
            shift_reg <= 0;
        end else begin
            case (state)

                IDLE: begin
                    tx <= 1;
                    busy <= 0;
                    baud_count <= 0;

                    if (tx_start) begin
                        shift_reg <= data_in;
                        tx <= 0;
                        busy <= 1;
                        state <= START;
                    end
                end

                START: begin
                    if (baud_count < DIV-1)
                        baud_count <= baud_count + 1'b1;
                    else begin
                        baud_count <= 0;
                        bit_index <= 0;
                        tx <= shift_reg[0];
                        state <= DATA;
                    end
                end

                DATA: begin
                    if (baud_count < DIV-1)
                        baud_count <= baud_count + 1'b1;
                    else begin
                        baud_count <= 0;

                        if (bit_index < 7) begin
                            shift_reg <= {1'b0,shift_reg[7:1]};
                            bit_index <= bit_index + 1'b1;
                            tx <= shift_reg[1];
                        end else begin
                            tx <= 1;
                            state <= STOP;
                        end
                    end
                end

                STOP: begin
                    if (baud_count < DIV-1)
                        baud_count <= baud_count + 1'b1;
                    else begin
                        baud_count <= 0;
                        tx <= 1;
                        busy <= 0;
                        state <= IDLE;
                    end
                end

                default: begin
                    state <= IDLE;
                    tx <= 1;
                    busy <= 0;
                end

            endcase
        end
    end

endmodule
