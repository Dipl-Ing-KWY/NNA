`timescale 1ns/1ps
// Compare W3 command-time predecode to the original live-size reader each cycle.
module tb_matrix_panel_predecode;
    bit clk, rstn, cancel, req_valid, cmd_ready, rd_valid, rd_last;
    bit sts_valid, sts_last=1, sts_keep=1, payload_ready;
    bit [31:0] base_addr, byte_count;
    bit [7:0] rd_keep='1, sts=8'h85;
    bit [63:0] rd_data;
    wire [1:0] req_ready, committed, offline, cmd_valid, rd_ready, sts_ready;
    wire [1:0] payload_valid, reject_now;
    wire [71:0] cmd [0:1];
    wire [63:0] payload [0:1];
    int checked=0, issued=0, bad=0, stalled=0;
    always #5 clk=!clk;
    for(genvar p=0;p<2;p++) begin: mode
        matrix_w0_panel_read #(.PREDECODE_LAST(p==1)) reader(
            .req_ready(req_ready[p]), .committed(committed[p]), .offline(offline[p]),
            .cmd_valid(cmd_valid[p]), .cmd(cmd[p]), .rd_ready(rd_ready[p]),
            .sts_ready(sts_ready[p]), .payload_valid(payload_valid[p]),
            .payload(payload[p]), .reject_now(reject_now[p]), .*);
    end
    always @(posedge clk) if(rstn) begin
        checked++;
        if({req_ready[0],committed[0],offline[0],cmd_valid[0],rd_ready[0],sts_ready[0],
            payload_valid[0],reject_now[0]} !==
           {req_ready[1],committed[1],offline[1],cmd_valid[1],rd_ready[1],sts_ready[1],
            payload_valid[1],reject_now[1]}) $fatal(1,"handshake diverged");
        if(cmd_valid[0] && cmd[0]!==cmd[1]) $fatal(1,"command diverged");
        if(payload_valid[0] && (payload[0]!==payload[1] || payload[1]!==rd_data))
            $fatal(1,"payload diverged");
        if(payload_valid[1] && !payload_ready) stalled++;
        if(cmd_valid[1] && cmd_ready) issued++;
        if(reject_now[1]) bad++;
    end
    task automatic step;
        @(negedge clk);
    endtask
    // Arrival: 0 before data, 1 with last data, 2 after last data.
    // Fault: 1 early LAST, 2 missing LAST, 3 extra beat, 4 status error.
    task automatic exercise(input int start, length, arrival, fault);
        int addr, left, n;
        begin
            rstn=0; req_valid=0; cmd_ready=0; rd_valid=0; sts_valid=0; sts=8'h85;
            payload_ready=0; step(); step(); rstn=1;
            base_addr=start; byte_count=length; req_valid=1; step(); req_valid=0;
            addr=start; left=length;
            while(left>0) begin
                n=(4096-(addr & 4095)) < left ? 4096-(addr & 4095) : left;
                repeat(2) begin
                    if(cmd_valid!==2'b11 || cmd[1][63:32]!==addr || cmd[1][22:0]!==n)
                        $fatal(1,"page command mismatch");
                    step();
                end
                cmd_ready=1; step(); cmd_ready=0;
                if(arrival==0) begin sts_valid=1; step(); sts_valid=0; end
                for(int i=0;i<n;i+=8) begin
                    rd_valid=1; rd_data=addr+i;
                    rd_last=(i+8==n && fault!=2) || (fault==1 && i==0);
                    if(fault==1 || (fault==2 && i+8==n)) begin
                        payload_ready=1; step(); rd_valid=0;
                        if(offline!==2'b11 || committed!==0) $fatal(1,"bad last");
                        return;
                    end
                    payload_ready=0;
                    if(i==0 || i+8==n || i%120==0) step();
                    sts_valid=arrival==1 && i+8==n;
                    payload_ready=1; #1;
                    if(rd_ready!==2'b11 || payload_valid!==2'b11) $fatal(1,"beat blocked");
                    step(); sts_valid=0; rd_valid=0;
                end
                if(arrival==2) begin
                    repeat(2) step();
                    if(fault==3) rd_valid=1;
                    else begin sts_valid=1; if(fault==4) sts=8'h05; end
                    step(); rd_valid=0; sts_valid=0;
                    if(fault>=3) begin
                        if(offline!==2'b11 || committed!==0) $fatal(1,"extra beat or bad status");
                        return;
                    end
                end
                addr+=n; left-=n;
            end
            if(committed!==2'b11 || offline!==0) $fatal(1,"lost commit");
            step();
        end
    endtask
    initial begin
        for(int p=0;p<3;p++) begin
            exercise(32'h101000,8,p,0);
            exercise(32'h101000,4096,p,0);
            exercise(32'h102fe8,4160,p,0);
            exercise(32'h104ff8,38912,p,0);
        end
        for(int fault=1;fault<=4;fault++) exercise(32'h110000,40,2,fault);
        if(bad!=4 || issued!=52 || stalled==0) $fatal(1,"coverage %0d %0d %0d",bad,issued,stalled);
        $display("PREDECODE_PASS cycles=%0d commands=%0d rejects=%0d stalls=%0d",checked,issued,bad,stalled);
        $finish;
    end
    initial #1000000 $fatal(1,"timeout");
endmodule
