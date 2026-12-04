// =====================================================
// Dashboard packet decoder
// Packet: A5 CMD RPM_H RPM_L LIMIT_H LIMIT_L TROJAN
//         PASS_H PASS_L CHECKSUM
// CMD: 1=APPLY, 2=START, 3=STOP, 4=RESET
// Trojan: 0=OFF, 1=STOP, 2=SPEED
// Passcode: 4826
// =====================================================
module command_decoder (
    input wire clk,
    input wire reset,
    input wire [7:0] rx_data,
    input wire rx_valid,
    output reg command_valid,
    output reg [2:0] command,
    output reg [11:0] rpm_request,
    output reg [11:0] rpm_limit,
    output reg [1:0] trojan_type,
    output reg passcode_valid
);

    reg [7:0] packet [0:9];
    reg [3:0] index;
    reg [7:0] checksum;

    integer i;

    always @(posedge clk or posedge reset) begin
        if (reset) begin
            index <= 0;
            command_valid <= 0;
            command <= 0;
            rpm_request <= 0;
            rpm_limit <= 1500;
            trojan_type <= 0;
            passcode_valid <= 0;
            checksum <= 0;

            for (i=0; i<10; i=i+1)
                packet[i] <= 0;

        end else begin
            command_valid <= 0;

            if (rx_valid) begin
                if (index == 0) begin
                    if (rx_data == 8'hA5) begin
                        packet[0] <= rx_data;
                        index <= 1;
                    end
                end else begin
                    packet[index] <= rx_data;

                    if (index == 9) begin
                        checksum = packet[1] ^ packet[2] ^
                                   packet[3] ^ packet[4] ^
                                   packet[5] ^ packet[6] ^
                                   packet[7] ^ packet[8];

                        if (checksum == rx_data &&
                            packet[1] >= 1 &&
                            packet[1] <= 4 &&
                            {packet[2][3:0],packet[3]} <= 3000 &&
                            {packet[4][3:0],packet[5]} <= 3000 &&
                            packet[6] <= 2) begin

                            rpm_request <= {packet[2][3:0],packet[3]};
                            rpm_limit <= {packet[4][3:0],packet[5]};
                            command <= packet[1][2:0];

                            passcode_valid <=
                                (packet[6] == 0) ||
                                ({packet[7],packet[8]} == 16'd4826);

                            if (packet[6] == 0 ||
                                {packet[7],packet[8]} == 16'd4826)
                                trojan_type <= packet[6][1:0];
                            else
                                trojan_type <= 0;

                            command_valid <= 1;
                        end

                        index <= 0;
                    end else
                        index <= index + 1'b1;
                end
            end
        end
    end
endmodule
