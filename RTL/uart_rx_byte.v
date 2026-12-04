// =====================================================
// UART RX: 27 MHz / 115200 baud
// =====================================================
module uart_rx_byte (
    input wire clk,
    input wire reset,
    input wire rx,
    output reg [7:0] data,
    output reg valid
);

    localparam integer DIV = 234;

    localparam IDLE = 0;
    localparam START = 1;
    localparam DATA = 2;
    localparam STOP = 3;

    reg [1:0] state;
    reg [15:0] count;
    reg [2:0] bit_index;
    reg [7:0] shift;
    reg rx_meta, rx_sync;

    always @(posedge clk or posedge reset) begin
        if (reset) begin
            rx_meta <= 1;
            rx_sync <= 1;
        end else begin
            rx_meta <= rx;
            rx_sync <= rx_meta;
        end
    end

    always @(posedge clk or posedge reset) begin
        if (reset) begin
            state <= IDLE;
            count <= 0;
            bit_index <= 0;
            shift <= 0;
            data <= 0;
            valid <= 0;
        end else begin
            valid <= 0;

            case (state)
                IDLE: begin
                    if (!rx_sync) begin
                        count <= 0;
                        state <= START;
                    end
                end

                START: begin
                    if (count == DIV/2) begin
                        count <= 0;
                        if (!rx_sync) begin
                            bit_index <= 0;
                            state <= DATA;
                        end else
                            state <= IDLE;
                    end else
                        count <= count + 1'b1;
                end

                DATA: begin
                    if (count == DIV-1) begin
                        count <= 0;
                        shift[bit_index] <= rx_sync;

                        if (bit_index == 7)
                            state <= STOP;
                        else
                            bit_index <= bit_index + 1'b1;
                    end else
                        count <= count + 1'b1;
                end

                STOP: begin
                    if (count == DIV-1) begin
                        count <= 0;
                        data <= shift;
                        valid <= 1;
                        state <= IDLE;
                    end else
                        count <= count + 1'b1;
                end

                default: state <= IDLE;
            endcase
        end
    end
endmodule
