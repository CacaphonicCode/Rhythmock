`timescale 1ns/1ps
// Self-checking testbench: synchronous reset, then 200 clock cycles of random
// inputs (fixed seed, so every run is the same); a reference model here is compared
// with the design after every rising clock edge. Prints PASS or FAIL.
module tb;
  reg clk, rst;
  reg en, up; wire [3:0] q; reg [3:0] m;
  integer i, errors, checks, seed;
  updown4 dut(.clk(clk), .rst(rst), .en(en), .up(up), .q(q));
  task tick; begin #5 clk = 1; #5 clk = 0; end endtask
  initial begin
    errors = 0; checks = 0; seed = 1;
    clk = 0; rst = 1;
    {en, up} = 0;
    tick;
    m = 0;
    rst = 0;
    for (i = 0; i < 200; i = i + 1) begin
      // inputs change while the clock is low; rst is raised now and then
      rst = ($random(seed) % 23) == 0;
      {en, up} = $random(seed);
      #1;
      if (rst) begin
        m = 0;
      end else begin
        if (en) m = up ? m + 1 : m + 15;
      end
      tick;
      checks = checks + 1;
      if (q !== m) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at cycle %0d: q=%d expected %d", q, m, "", i);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
