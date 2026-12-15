`timescale 1ns/1ps
module tb_mai_n3_observer_hold;
    logic clk=0, rstn=0, capture=0;
    logic [7:0] read_index=0;
    logic online=1, isolated=0, vis_req=1, irq=0;
    logic [7:0] isolate_cause=0;
    logic [63:0] vis_epoch=64'h0000000100000001, vis_gen=64'h0000000000000042;
    logic [31:0] vis_base=32'h000b0000, vis_bytes=32'h00006000;
    logic [31:0] obs_ar0=11,obs_ar2=12,obs_r0=13,obs_r2=14,obs_aw=15,obs_w=16,obs_b=17;
    logic [31:0] obs_cycles=1000,obs_wait=17;
    logic [24:0] hp0_queues=25'h1234567,hp2_queues=25'h056789a;
    wire [7:0] read_byte;
    logic [31:0] first_hp0,first_hp2,second_hp0,second_hp2;
    integer i;
    always #5 clk=~clk;

    mai_n3_observer dut(.*);

    task automatic expect_word(input integer wi,input logic [31:0] expected);
        integer j;
        logic [7:0] got;
        begin
            for(j=0;j<4;j=j+1) begin
                read_index=wi*4+j; #1; got=read_byte;
                if(got !== expected[j*8 +: 8])
                    $fatal(1,"word %0d byte %0d got %02x expected %02x",wi,j,got,expected[j*8 +:8]);
            end
        end
    endtask

    initial begin
        repeat(3) @(negedge clk); rstn=1; repeat(3) @(negedge clk);
        first_hp0=hp0_queues; first_hp2=hp2_queues;
        capture=1; @(posedge clk); #1; capture=0;
        expect_word(4,32'd11); // fixed READY + DDRCLOSED phase
        // Change the live source for longer than a complete page read. The
        // captured page must retain its first pair until another capture.
        hp0_queues=25'h01abcde; hp2_queues=25'h0765432;
        for(i=0;i<96;i=i+1) begin read_index=i; #1; end
        expect_word(20,{7'b0,first_hp0}); expect_word(21,{7'b0,first_hp2});

        second_hp0=25'h01abcde; second_hp2=25'h0765432;
        obs_ar0=101; obs_ar2=202; obs_r0=303; obs_r2=404;
        capture=1; @(posedge clk); #1; capture=0;
        expect_word(4,32'd11); // phase is unchanged while queue inputs differ
        // Keep changing live inputs while repeatedly reading both queue words.
        for(i=0;i<8;i=i+1) begin
            hp0_queues=hp0_queues+1; hp2_queues=hp2_queues+3;
            expect_word(20,{7'b0,second_hp0}); expect_word(21,{7'b0,second_hp2});
        end
        expect_word(2,32'd2);
        read_index=8'd96; #1; if(read_byte!==8'h00) $fatal(1,"out-of-page byte was not zero");
        $display("N3_OBSERVER_HOLD_PASS captures=2 page_bytes=96 hp0=%08x,%08x hp2=%08x,%08x",first_hp0,second_hp0,first_hp2,second_hp2);
        $finish;
    end
endmodule
