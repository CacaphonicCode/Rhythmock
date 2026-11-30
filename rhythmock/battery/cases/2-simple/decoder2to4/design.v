// 2-to-4 decoder: with en = 1, exactly the output numbered a is 1; with en = 0, none.
module decoder2to4(input [1:0] a, input en, output reg [3:0] y);
  always @(*)
    if (!en) y = 4'b0000;
    else case (a)
      2'd0: y = 4'b0001;
      2'd1: y = 4'b0010;
      2'd2: y = 4'b0100;
      default: y = 4'b1000;
    endcase
endmodule
