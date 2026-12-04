// 4-to-1 multiplexer: y is d[s].
module mux4(input [3:0] d, input [1:0] s, output reg y);
  always @(*)
    case (s)
      2'd0: y = d[0];
      2'd1: y = d[1];
      2'd2: y = d[2];
      default: y = d[3];
    endcase
endmodule
