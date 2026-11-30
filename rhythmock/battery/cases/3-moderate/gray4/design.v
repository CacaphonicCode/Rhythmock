// 4-bit counter whose output g is in Gray code (one bit changes per step);
// counts while en is 1; rst = 1 sets it to 0.
module gray4(input clk, input rst, input en, output [3:0] g);
  reg [3:0] n;
  always @(posedge clk)
    if (rst) n <= 4'd0;
    else if (en) n <= n + 4'd1;
  assign g = n ^ (n >> 1);
endmodule
