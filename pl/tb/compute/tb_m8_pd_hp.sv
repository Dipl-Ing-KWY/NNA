`timescale 1ns/1ps
module tb_m8_pd_hp;
`ifdef DUAL_READ
    localparam bit DUAL=1;
`else
    localparam bit DUAL=0;
`endif
`ifdef EARLY_WEIGHT
    localparam bit EARLY=1;
`else
    localparam bit EARLY=0;
`endif
    localparam [31:0] A=32'h100ff8, B=32'h200fe8;
    bit clk, rstn, ack, cmd_valid;
    always #5 clk=!clk;
    wire cmd_ready, m_valid, m_last, busy, done, error, irq;
    logic [1:0] cmd_mode;
    logic [5:0] cmd_m;
    logic [7:0] cmd_n,cmd_za;
    logic [11:0] cmd_k;
    logic [31:0] a_base,b_base;
    wire [63:0] m_data;
    wire [7:0] m_keep;
    wire [143:0] read_cmd;
    wire [1:0] read_cmd_valid,read_cmd_ready,rd_valid,rd_last,rd_ready;
    wire [1:0] sts_valid,sts_ready;
    wire [1:0] sts_keep=2'b11,sts_last=2'b11;
    wire [15:0] sts,rd_keep;
    wire [127:0] rd_data;
    logic [63:0] memory [0:68095];
    integer seen [0:68095];
    integer left[2],delay_sts[2],gap[2],beats[2],commands[2],statuses[2];
    logic [31:0] addr[2];
    logic bad[2], sent_early[2];
    integer cycles, e0, pace, fault, awords, bwords, expected, number;
    integer received, ordered, first_c, last_c, last_sts, simultaneous, ab, stalled_c;
    integer i, file_in, file_out, cases, rc, z, m, n, k, mode;
    integer idx, nbytes, expected_last;
    logic [31:0] start_addr;
    logic [63:0] expected_data;
    logic [7:0] expected_keep;
    logic [72:0] held_c;
    bit pending_c;
    bit [1:0] pending_cmd;
    logic [71:0] held_cmd[2];
    string label, input_path, output_path;
    wire m_ready = fault!=5 && (pace!=2 || (cycles%7)<3) && (pace!=3 || cycles%9==0);
    for(genvar p=0;p<2;p++) begin: source
        wire [31:0] pos = addr[p]>=B ? awords+((addr[p]-B)>>3) : (addr[p]-A)>>3;
        assign read_cmd_ready[p]=(pace!=2 || (cycles+3*p)%5!=1);
        assign rd_valid[p]=left[p]>0 && gap[p]==0;
        assign rd_last[p]=left[p]==1;
        assign rd_keep[8*p+:8]=(fault==2 && addr[p]==B) ? 8'hfe : 8'hff;
        assign rd_data[64*p+:64]=left[p]>0 ? memory[pos] : 64'd0;
        assign sts_valid[p]=delay_sts[p]==1;
        assign sts[8*p+:8]=bad[p] ? 8'h05 : 8'h85;
    end
    m8_pd_hp_top #(.DUAL_HP(DUAL),.OVERLAP_A(EARLY)) dut(.*);

    always @(posedge clk) begin
        cycles <= cycles+1;
        if(!rstn || (cmd_ready && cmd_valid)) begin
            if(!rstn) cycles<=0;
            e0=cycles; first_c=-1; last_c=-1; last_sts=-1;
            received=0; ordered=0; simultaneous=0; ab=0; stalled_c=0;
            pending_c=0; pending_cmd=0;
            for(i=0;i<2;i=i+1) begin
                left[i]<=0; gap[i]<=0; delay_sts[i]<=0; addr[i]<=0; bad[i]<=0;
                sent_early[i]<=0; beats[i]=0; commands[i]=0; statuses[i]=0;
            end
        end else begin
            if((cycles-e0)>350000) $fatal(1,"timeout %s",label);
            if((done && error) || irq!=(done || error)) $fatal(1,"terminal");
            if(pending_c && !error && (!m_valid || held_c!=={m_last,m_keep,m_data}))
                $fatal(1,"unstable stalled output");
            pending_c=m_valid && !m_ready;
            if(pending_c) begin held_c={m_last,m_keep,m_data}; stalled_c=stalled_c+1;end
            if(m_valid && m_ready) begin
                rc=$fscanf(file_out,"%h %h %d\n",expected_data,expected_keep,expected_last);
                if(rc!=3 || m_data!==expected_data || m_keep!==expected_keep ||
                   m_last!==expected_last[0] || m_last!==(received==expected-1))
                    $fatal(1,"golden %s beat=%0d got=%h expected=%h",label,received,m_data,expected_data);
                if(first_c<0) first_c=cycles-e0;
                last_c=cycles-e0; received=received+1;
            end
            if(dut.stream_valid && dut.stream_ready) begin
                if(ordered>=awords+bwords || dut.stream_data[63:0]!==memory[ordered])
                    $fatal(1,"stream low half %s %0d",label,ordered);
                if(ordered>=awords && DUAL) begin
                    if(dut.stream_data[127:64]!==memory[ordered+1]) $fatal(1,"stream high half");
                    ordered=ordered+2;
                end else ordered=ordered+1;
                if(dut.stream_last!==(ordered==awords+bwords)) $fatal(1,"stream TLAST");
            end
            if(&(rd_valid & rd_ready)) begin
                simultaneous=simultaneous+1;
                if(addr[0]<B) ab=ab+1;
            end
            for(i=0;i<2;i=i+1) begin
                if(pending_cmd[i] && (!read_cmd_valid[i] || held_cmd[i]!==read_cmd[72*i+:72]))
                    $fatal(1,"stalled CMD");
                pending_cmd[i]=read_cmd_valid[i] && !read_cmd_ready[i];
                held_cmd[i]=read_cmd[72*i+:72];
                if(gap[i]>0) gap[i]<=gap[i]-1;
                if(delay_sts[i]>1) delay_sts[i]<=delay_sts[i]-1;
                if(sts_valid[i] && sts_ready[i]) begin
                    last_sts=cycles-e0; statuses[i]=statuses[i]+1; delay_sts[i]<=0;
                end
                if(read_cmd_valid[i] && read_cmd_ready[i]) begin
                    start_addr=read_cmd[72*i+32+:32];
                    nbytes=read_cmd[72*i+:23];
                    if((!DUAL && i!=0) || left[i]!=0 || delay_sts[i]!=0 ||
                       start_addr[2:0]!=0 || nbytes==0 || nbytes%8!=0 ||
                       (start_addr&4095)+nbytes>4096 || read_cmd[72*i+64+:8]!=8'h05 ||
                       read_cmd[72*i+23+:9]!=9'h081) $fatal(1,"illegal command lane %0d",i);
                    if(start_addr>=B) begin
                        if(start_addr+nbytes>B+bwords*8) $fatal(1,"B range");
                        if(DUAL && (i!=1-(((start_addr-B)/512)%2) ||
                            (start_addr-B)%512+nbytes>512)) $fatal(1,"stripe mapping");
                        if((!EARLY || i==0) && beats[0]<awords) $fatal(1,"early B");
                    end else if(i!=0 || start_addr<A || start_addr+nbytes>A+awords*8)
                        $fatal(1,"A range");
                    left[i]<=nbytes/8; addr[i]<=start_addr; commands[i]=commands[i]+1;
                    bad[i]<=((fault==1 || fault==5) && start_addr+nbytes==B+bwords*8);
                    gap[i]<=(pace==2 && i==1) ? 5 : 0;
                    sent_early[i]<=pace==3 && nbytes>8;
                    if(pace==3 && nbytes>8) delay_sts[i]<=1;
                end
                if(rd_valid[i] && rd_ready[i]) begin
                    idx=addr[i]>=B ? awords+(addr[i]-B)/8 : (addr[i]-A)/8;
                    if(idx<0 || idx>=awords+bwords || seen[idx]===number) $fatal(1,"duplicate/read outside");
                    seen[idx]=number;
                    left[i]<=left[i]-1; addr[i]<=addr[i]+8; beats[i]=beats[i]+1;
                    if(left[i]==1) begin
                        if(!sent_early[i]) delay_sts[i]<=(bad[i] ||
                            (pace==4 && addr[i]+8==B+bwords*8)) ? 320 : 1;
                    end else if(pace==1) gap[i]<=1;
                    else if(pace==2 && ((cycles+7*i)%13<3)) gap[i]<=i+1;
                end
            end
        end
    end

    task reset_all;
        begin
            rstn=0; cmd_valid=0; ack=0;
            repeat(3) @(negedge clk);
            rstn=1; @(negedge clk);
        end
    endtask
    initial begin
        file_in=$fopen("cases.txt","r");
        rc=$fscanf(file_in,"%d\n",cases);
        if(rc!=1 || cases<1) $fatal(1,"no cases");
        reset_all();
        for(number=1;number<=cases;number=number+1) begin
            rc=$fscanf(file_in,"%s %d %d %d %d %d %d %d %s %s\n",
                       label,m,n,k,z,mode,pace,fault,input_path,output_path);
            if(rc!=10) $fatal(1,"missing case");
            awords=m*((k+7)/8); bwords=((n+15)/16)*2*k; expected=m*((n+1)/2);
            $readmemh(input_path,memory,0,awords+bwords-1);
            file_out=$fopen(output_path,"r");
            if(!file_out) $fatal(1,"missing oracle");
            a_base=A; b_base=(fault==4) ? A : B;
            cmd_m=m; cmd_n=n; cmd_za=z; cmd_mode=mode; cmd_k=k;
            if(!cmd_ready) $fatal(1,"not rearmed");
            cmd_valid=1; @(negedge clk); cmd_valid=0;
            if(fault==3) begin
                wait(|rd_valid); repeat(11) @(negedge clk);
                if(!busy) $fatal(1,"missing active reset");
                reset_all();
                if(done || irq || !cmd_ready) $fatal(1,"reset leakage");
                $display("HP_RESET_PASS case=%s",label);
            end else begin
                while(!irq) @(negedge clk);
                @(posedge clk);
                if(fault!=0) begin
                    if(!error || done) $fatal(1,"fault missed");
                    if(fault==1 && received!=expected) $fatal(1,"late status not exercised");
                    if(fault==5 && (received!=0 || stalled_c<16)) $fatal(1,"no stalled offer at rejection");
                    if(fault==4 && (commands[0]+commands[1]!=0)) $fatal(1,"invalid command issued");
                    @(negedge clk); ack=1; @(negedge clk); ack=0;
                    if(fault!=4 && (cmd_ready || !error)) $fatal(1,"unisolated");
                    $display("HP_FAULT_PASS case=%s fault=%0d",label,fault);
                    reset_all();
                end else begin
                    if(!done || error || ordered!=awords+bwords || received!=expected ||
                       beats[0]+beats[1]!=awords+bwords || last_c>=cycles-e0 ||
                       statuses[0]!=commands[0] || statuses[1]!=commands[1] ||
                       left[0] || left[1] || delay_sts[0] || delay_sts[1]) $fatal(1,"retire ledger");
                    if(pace==4 && (last_sts<=last_c || last_sts>=cycles-e0)) $fatal(1,"late retirement untested");
                    if(!EARLY && ab!=0) $fatal(1,"A/B overlap disabled");
                    if(DUAL && n==192 && k>=640 && (simultaneous<=ab || (EARLY && !ab)))
                        $fatal(1,"overlap absent");
                    $display("HP_METRIC case=%s m=%0d n=%0d k=%0d pace=%0d first=%0d last=%0d sts=%0d done=%0d cmd0=%0d cmd2=%0d words0=%0d words2=%0d both=%0d ab=%0d stalls=%0d",label,m,n,k,pace,first_c,last_c,last_sts,cycles-e0,commands[0],commands[1],beats[0],beats[1],simultaneous,ab,stalled_c);
                    @(negedge clk);
                    if(!done || !irq || cmd_ready) $fatal(1,"unstable done");
                    ack=1; @(negedge clk); ack=0;
                end
            end
            $fclose(file_out);
        end
        $display("HP_ALL_PASS cases=%0d dual=%0d early=%0d",cases,DUAL,EARLY);
        $finish;
    end
endmodule
