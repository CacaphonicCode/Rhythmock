`timescale 1ns/1ps
// Self-checking testbench: synchronous reset, then 300 clock cycles of random
// inputs (fixed seed, so every run is the same); a reference model here is compared
// with the design after every rising clock edge. Prints PASS or FAIL.
module tb;
  reg clk, rst;
  reg go, stop; reg [1:0] mode; wire [2:0] state; wire busy, done; reg [2:0] s; reg dn;
  integer i, errors, checks, seed;
  fsm dut(.clk(clk), .rst(rst), .go(go), .stop(stop), .mode(mode), .state(state), .busy(busy), .done(done));
  task tick; begin #5 clk = 1; #5 clk = 0; end endtask
  initial begin
    errors = 0; checks = 0; seed = 1;
    clk = 0; rst = 1;
    {go, stop, mode} = 0;
    tick;
    s = 0; dn = 0;
    rst = 0;
    for (i = 0; i < 300; i = i + 1) begin
      // inputs change while the clock is low; rst is raised now and then
      rst = ($random(seed) % 23) == 0;
      {go, stop, mode} = $random(seed);
      #1;
      if (rst) begin
        s = 0; dn = 0;
      end else begin
        dn = (s == 4);
        s = s == 0 ? (go ? 1 : 0) : s == 1 ? (mode[0] ? 2 : 3) : s == 2 ? (stop ? 0 : 3) : s == 3 ? (mode[1] ? 4 : 1) : 0;
      end
      tick;
      checks = checks + 1;
      if ({state, busy, done} !== {s, s != 0, dn}) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at cycle %0d: state=%d expected %d", state, s, "", i);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
