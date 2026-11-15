module shift8(input clk, input rst, input load, input dir, input sin, input [7:0] d, output reg [7:0] q, output sout);
  always @(posedge clk)
    if (rst) q <= 8'd0;
    else if (load) q <= d;
    else if (dir) q <= {q[6:0], sin};
    else q <= {sin, q[7:1]};
  assign sout = dir ? q[7] : q[0];
endmodule
