// Watches the bit x at each rising clock edge; found is 1 for one cycle after the
// last three bits seen were 1, 0, 1 (overlapping: 10101 gives two). rst = 1 forgets.
module detect101(input clk, input rst, input x, output reg found);
  reg [1:0] state;      // 0: nothing, 1: seen 1, 2: seen 10
  always @(posedge clk)
    if (rst) begin state <= 2'd0; found <= 1'b0; end
    else begin
      found <= (state == 2'd2) && x;
      case (state)
        2'd0: state <= x ? 2'd1 : 2'd0;
        2'd1: state <= x ? 2'd1 : 2'd2;
        default: state <= x ? 2'd1 : 2'd0;
      endcase
    end
endmodule
