// Priority encoder: idx is the number of the highest request r that is 1; valid
// says whether any is 1 (idx is 0 then).
module priority4(input [3:0] r, output reg [1:0] idx, output valid);
  assign valid = |r;
  always @(*)
    casez (r)
      4'b1???: idx = 2'd3;
      4'b01??: idx = 2'd2;
      4'b001?: idx = 2'd1;
      default: idx = 2'd0;
    endcase
endmodule
