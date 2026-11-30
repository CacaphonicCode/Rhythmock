// 8-bit counter: load = 1 loads d; otherwise, while en is 1, counts up when up is 1
// and down when 0 (wrapping). tc is 1 at the end of the count: 255 counting up, 0
// counting down. rst = 1 sets it to 0.
module counter8(input clk, input rst, input load, input en, input up, input [7:0] d, output reg [7:0] q, output tc);
  always @(posedge clk)
    if (rst) q <= 8'd0;
    else if (load) q <= d;
    else if (en) q <= up ? q + 8'd1 : q - 8'd1;
  assign tc = up ? (q == 8'd255) : (q == 8'd0);
endmodule
