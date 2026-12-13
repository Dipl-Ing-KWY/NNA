`timescale 1ns/1ps
module tb;
    logic clk=0,rstn=0,refclk=0;
    logic [31:0] request=0;
    wire [31:0] reply;
    wire irq;
    wire [31:0] h0_araddr;
    wire [3:0] h0_arlen;
    logic h0_arready=0;
    wire h0_arvalid;
    wire [31:0] h0_awaddr;
    logic h0_awready=0;
    wire h0_awvalid;
    logic [5:0] h0_bid=0;
    wire h0_bready;
    logic [1:0] h0_bresp=0;
    logic h0_bvalid=0;
    logic [63:0] h0_rdata=0;
    logic [5:0] h0_rid=0;
    logic h0_rlast=0;
    wire h0_rready;
    logic [1:0] h0_rresp=0;
    logic h0_rvalid=0;
    wire [63:0] h0_wdata;
    wire h0_wlast;
    logic h0_wready=0;
    wire h0_wvalid;
    wire [31:0] h2_araddr;
    wire [3:0] h2_arlen;
    logic h2_arready=0;
    wire h2_arvalid;
    logic [63:0] h2_rdata=0;
    logic [5:0] h2_rid=0;
    logic h2_rlast=0;
    wire h2_rready;
    logic [1:0] h2_rresp=0;
    logic h2_rvalid=0;
    w3d_core #(.REF_WINDOW(100)) u(.*);
    defparam u.ctl.LIMIT=3000; // shortened only for isolation tests
    always #5 clk=~clk;
    always #10 refclk=~refclk;
    logic [63:0] a[0:9727],b[0:58367],gold[0:3071],actual[0:3071];
    logic seen[0:3071];
    logic [31:0] rng=32'h49a012d3;
    integer t=0,k,start_t=0,end_t=0,nw=0,starts=0;
    logic [31:0] pa,pb,pc;
    always @(posedge clk) begin
        t<=t+1;
        rng<={rng[30:0],rng[31]^rng[21]^rng[1]^rng[0]};
        if(t>600000) $fatal(1,"Timeout %0x %0x %0x %0x",u.ctl.reason,u.fault,u.cmds0,u.cmds2);
        if(u.dut.control.start) begin start_t<=t;starts<=starts+1;end
        if(u.dut.control.snapshot_ready) end_t<=t;
        if(rstn && u.halt && !$test$plusargs("CROSS") && !$test$plusargs("STALL")) $fatal(1,"halt %x faults=%b t=%0d",u.ctl.reason,u.fault,t);
    end
    integer left0=0,ar0=0;
    always @(posedge clk) begin
        h0_arready<=rng[4];
        if(h0_arvalid && h0_arready) begin
            if(left0!=0 || h0_araddr[2:0]!=0 || h0_araddr[11:0]+8*(h0_arlen+1)>4096) $fatal(1,"AR0");
            ar0<=h0_araddr; left0<=h0_arlen+1;
        end
        if(!h0_rvalid || h0_rready) begin
            h0_rvalid<=0;
            if(left0>0 && rng[0+8+:2]!=0) begin
                if(0==0 && ar0>=pa && ar0<pa+32*k) h0_rdata<=a[(ar0-pa)/8];
                else if(ar0>=pb && ar0<pb+192*k) h0_rdata<=b[(ar0-pb)/8];
                else $fatal(1,"DDR read bounds HP0 %x",ar0);
                h0_rlast<=left0==1;h0_rvalid<=1;
                ar0<=ar0+8;left0<=left0-1;
            end
        end
    end
    integer left2=0,ar2=0;
    logic injected=0;
    always @(posedge clk) begin
        h2_arready<=rng[6];
        if(h2_arvalid && h2_arready) begin
            if(left2!=0 || h2_araddr[2:0]!=0 || h2_araddr[11:0]+8*(h2_arlen+1)>4096) $fatal(1,"AR2");
            ar2<=h2_araddr; left2<=h2_arlen+1;
        end
        if(!h2_rvalid || h2_rready) begin
            h2_rvalid<=0;
            h2_rresp<=0;
            if(left2>0 && $test$plusargs("CROSS") && (injected || (u.read_hp0.state==4 && !u.read_hp0.sts_valid && !u.read_hp0.rd_valid))) begin
                if(!injected) begin h2_rresp<=2; injected<=1;end
                if(2==0 && ar2>=pa && ar2<pa+32*k) h2_rdata<=a[(ar2-pa)/8];
                else if(ar2>=pb && ar2<pb+192*k) h2_rdata<=b[(ar2-pb)/8];
                else $fatal(1,"DDR read bounds HP2 %x",ar2);
                h2_rlast<=left2==1;h2_rvalid<=1;
                ar2<=ar2+8;left2<=left2-1;
            end
        end
    end
    // Independent address and data receivers. Every third transaction stalls
    // AW until all eight W beats are received, including immediately after reset.
    integer aw=0,wr=0,tx=0,late_aw=0,q;
    logic addr_seen=0;
    logic [63:0] wbuf[0:7];
    always @(posedge clk) begin
        h0_awready<=!addr_seen && (tx%3!=0 || wr==8) && rng[18];
        h0_wready<=wr<8 && rng[29];
        if(h0_awvalid && h0_awready) begin
            if(addr_seen || h0_awaddr[5:0]!=0 || h0_awaddr<pc || h0_awaddr>=pc+24576) $fatal(1,"AW %x",h0_awaddr);
            aw<=(h0_awaddr-pc)/8;addr_seen<=1;
            if(wr==8) late_aw<=late_aw+1;
        end
        if(h0_wvalid && h0_wready) begin
            if(wr>=8 || h0_wlast!==(wr==7)) $fatal(1,"W");
            wbuf[wr]<=h0_wdata;wr<=wr+1;nw<=nw+1;
        end
        if(wr==8 && addr_seen && !h0_bvalid) begin
            for(q=0;q<8;q=q+1)begin
                if(seen[aw+q]) $fatal(1,"duplicate C");
                actual[aw+q]<=wbuf[q];seen[aw+q]<=1;
            end
            h0_bvalid<=1;
        end
        if(h0_bvalid && h0_bready) begin
           h0_bvalid<=0;addr_seen<=0;wr<=0;tx<=tx+1;
        end
    end
    logic [7:0] tag=0;
    task automatic send(input logic[7:0] op,output logic[15:0] v);
        integer i;
        begin
            tag=tag==255?1:tag+1;
            @(negedge clk);request={tag,~tag,~op,op};
            i=0;
            while(reply[31:24]!==tag) begin
                @(negedge clk);i=i+1;if(i>80)$fatal(1,"No reply %x %x",op,reply);
            end
            if(reply[23:16]!=op && !$test$plusargs("DENY")) $fatal(1,"unexpected response op=%x reply=%x",op,reply);
            v=reply[15:0];request=0;repeat(5)@(negedge clk);
        end
    endtask
    task automatic read32(input logic[7:0] op,output logic[31:0] data);
        logic[15:0] lo,hi;
        begin send(op,lo);send('h7f,hi);data={hi,lo};end
    endtask
    task automatic ck(input logic[7:0] op,input logic[31:0] expected);
        logic[31:0] v;
        begin read32(op,v);if(v!==expected)$fatal(1,"op=%h got %h expected %h",op,v,expected);end
    endtask
    task automatic ident;
        begin ck(0,'h4d4a5631);ck(1,'hf6060003);ck(2,'hf6064301);ck(3,1);end
    endtask
    task automatic job(input integer j);
        integer i;
        logic [31:0] v,busy;
        begin
            if(j==0) begin
                k=640;pa='h08401000;
                $readmemh("../data/ffn3_a.hex",a,0,2559);
                $readmemh("../data/ffn3_b.hex",b,0,15359);
                $readmemh("../data/ffn3_c.hex",gold);
            end else begin
                k=2432;pa='h08801000;
                $readmemh("../data/out_a.hex",a);
                $readmemh("../data/out_b.hex",b);
                $readmemh("../data/out_c.hex",gold);
            end
            pb=pa+'h100000;pc=pa+'h200000;
            for(i=0;i<3072;i=i+1)begin actual[i]=~gold[i];seen[i]=0;end
            ck('h20,'h57443331);ck('h21,6+j*32);ck('h23,200);
            ident();ck(5,0);ck(6,0);ck(18,0);ck(19,0);ck(24,'h10000);
            for(i=0;i<7;i=i+1)ck('h40+i,'hacce0040+i);
            ck(7,2-j);ck(8,j+1);ck(9,0);ck(10,pa);ck(11,pb);ck(12,pc);ck(13,j?114:1);
            ck('h21,'hfef706+j*32);
            ck('h51,'hacce0051);
            if($test$plusargs("CROSS")) begin
                while(!u.halt) @(negedge clk);
                repeat(100) @(negedge clk);
                if(u.ctl.reason!=8'h82 || !injected || left0 || left2 || h0_rvalid || h2_rvalid || h0_arvalid || h2_arvalid || starts!=1 || nw || u.bursts0!=33 || u.bursts2!=1 || !u.fault)
                    $fatal(1,"cross %h %d %d %d %d",u.ctl.reason,u.bursts0,u.bursts2,left0,left2);
                $display("CROSS_PASS reason=%h faults=%b idle=%b admitted_hp0=%0d bursts=%0d",u.ctl.reason,u.fault,u.idle,u.cmds0,u.bursts0);
                $finish;
            end
            if($test$plusargs("STALL")) begin
                while(!u.halt) @(negedge clk);
                repeat(500) @(negedge clk);
                if(u.ctl.reason!=8'h92 || u.bursts2!=1 || u.idle[1] || !h2_rready || !left2 || starts!=1 || nw) $fatal(1,"lost outstanding stall");
                $display("STALL_PASS reason=%h faults=%b idle=%b held_at=%0d",u.ctl.reason,u.fault,u.idle,u.ctl.elapsed);
                $finish;
            end
            while(!irq) @(negedge clk);
            ck('h21,'hfef717+j*32);ck('h2f,7);ident();ck(5,2);ck(6,0);ck(24,'h10001);
            ck(14,j?150:52);ck(15,384);ck(16,k*224);ck(17,24576);ck(18,0);ck(19,0);ck(20,k*24);
            ck('h26,k*15);ck('h27,k*13);ck('h28,3072);
            ck('h2c,j?80:27);ck('h2d,j?70:25);ck('h2e,384);
            read32(21,busy);read32('h25,v);
            $display("TIMING job=%0d busy=%0d elapsed=%0d checked=%0d AR=%0d/%0d",j,busy,v,end_t-start_t,u.bursts0,u.bursts2);
            if(end_t-start_t!==v || busy+2!==v)$fatal(1,"timing");
            if(starts!=j+1 || nw!=(j+1)*3072)$fatal(1,"counts");
            for(i=0;i<3072;i=i+1) if(!seen[i] || actual[i]!==gold[i]) $fatal(1,"bad C index %d actual=%h expected=%h",i,actual[i],gold[i]);
            ck('h52,'hacce0052); ck('h21,38+j*32);ck(5,0);ck(6,0);ck(24,'h10000);
            $display("MATCH job=%0d words=6144",j);
        end
    endtask
    logic [15:0] denial;
    initial begin
        repeat(15) @(negedge clk);rstn=1;
        repeat(1100)@(negedge clk);
        if($test$plusargs("DENY")) begin
            send('h51,denial);
            if(reply[23:0]!=='hfe00b1 || !u.halt || starts || nw || u.active) $fatal(1,"unguarded start");
            $display("DENY_PASS");
        end else begin
            job(0);job(1);
            if(late_aw<256 || tx!=768) $fatal(1,"no late AW data");
            $display("W3D_SYSTEM_PASS late_AW=%0d",late_aw);
        end
        $finish;
    end
endmodule
