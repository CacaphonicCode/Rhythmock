`timescale 1ns/1ps
// Self-checking testbench: synchronous reset, then 300 clock cycles of random
// inputs (fixed seed, so every run is the same); a reference model here is compared
// with the design after every rising clock edge. Prints PASS or FAIL.
module tb;
  reg clk, rst;
  reg x; wire found; reg [2:0] last; reg m;
  integer i, errors, checks, seed;
  detect101 dut(.clk(clk), .rst(rst), .x(x), .found(found));
  task tick; begin #5 clk = 1; #5 clk = 0; end endtask
  initial begin
    errors = 0; checks = 0; seed = 1;
    clk = 0; rst = 1;
    x = 0;
    tick;
    last = 0; m = 0;
    rst = 0;
    for (i = 0; i < 300; i = i + 1) begin
      // inputs change while the clock is low; rst is raised now and then
      rst = ($random(seed) % 23) == 0;
      x = $random(seed);
      #1;
      if (rst) begin
        last = 0; m = 0;
      end else begin
        last = {last[1:0], x}; m = (last == 3'b101);
      end
      tick;
      checks = checks + 1;
      if (found !== m) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at cycle %0d: found=%b expected %b", found, m, "", i);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
