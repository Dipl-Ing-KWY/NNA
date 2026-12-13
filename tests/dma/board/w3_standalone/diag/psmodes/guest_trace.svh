    // Replay the opcode stream produced by the compiled ARM program. The
    // transport uses the original r02 two-half receiver and accelerated gaps.
    logic [31:0] envelope[0:1];
    logic [39:0] stream[0:1023];
    integer p=0, size, job_ops, out_file, j, cnt, init_count;
    logic [31:0] result_word, busy_count, elapsed_count;
    task automatic burst(input integer stop_index);
        integer i;
        logic [7:0] op;
        logic [31:0] model;
        begin
            while(p<stop_index) begin
                op=stream[p][39:32]; model=stream[p][31:0];
                if((^op)===1'bx || (^model)===1'bx) $fatal(1,"unknown trace");
                read32(op,result_word);
                // Only counter values dependent on simulated time may differ.
                case(op)
                    21: busy_count=result_word;
                    22,23: if(result_word>2*busy_count) $fatal(1,"stall count");
                    34: if((^result_word)===1'bx) $fatal(1,"ticks");
                    35: if(result_word!==200) $fatal(1,"period");
                    36: if(result_word<3) $fatal(1,"windows");
                    37: begin
                        elapsed_count=result_word;
                        if(result_word!==end_t-start_t || result_word<24*k || result_word>=8000000)
                            $fatal(1,"elapsed");
                        if(job_ops!=50 && busy_count+2!==result_word) $fatal(1,"busy");
                    end
                    default: if(result_word!==model)
                        $fatal(1,"reply index=%0d op=%0d got=%x expected=%x",p,op,result_word,model);
                endcase
                if(op==81) begin
                    while(!irq) @(negedge clk);
                    if(starts!=j+1 || nw!=(j+1)*3072 || u.fault || !u.active)
                        $fatal(1,"incomplete job %0d",j);
                    if(u.beats0!==15*k || u.beats2!==13*k || u.beatsw!==3072)
                        $fatal(1,"wrong HP beat counts");
                    for(i=0;i<3072;i=i+1) begin
                        if(!seen[i] || actual[i]!==gold[i]) $fatal(1,"C mismatch job=%0d index=%0d",j,i);
                        $fdisplay(out_file,"%016x",actual[i]);
                    end
                end
                if(op==82 && (irq || u.active)) $fatal(1,"uncleared IRQ after ACK");
                p=p+1;
            end
        end
    endtask
    initial begin
        repeat(15) @(negedge clk); rstn=1;
        repeat(1100) @(negedge clk);
        $readmemh("plan.hex",envelope);
        size=envelope[0]; job_ops=envelope[1];
        if((^size)===1'bx || (^job_ops)===1'bx) $fatal(1,"no plan");
        init_count=size-2*job_ops-7;
        if(init_count<15 || size>1024 || (job_ops!=73 && job_ops!=64 && job_ops!=50))
            $fatal(1,"bad trace envelope");
        $readmemh("guest.hex",stream,0,size-1);
        out_file=$fopen("actual.hex","w");
        if(!out_file) $fatal(1,"open");
        burst(init_count);
        for(j=0;j<2;j=j+1) begin
            load_matrix(j);
            busy_count=0;elapsed_count=0;
            burst(init_count+(j+1)*job_ops);
            if(!elapsed_count || irq || u.halt || u.active) $fatal(1,"phase");
            $display("RTL_MATCH job=%0d words=6144 ops=%0d cycles=%0d hp0=%0d hp2=%0d write=%0d",j,job_ops,elapsed_count,u.beats0,u.beats2,u.beatsw);
        end
        burst(size);
        $fclose(out_file);
        if(starts!=2 || late_aw<256 || tx!=768 || irq || u.active || u.halt || u.ctl.phase!==4)
            $fatal(1,"terminal");
        $display("PSMODES_RTL_OK ops=%0d total=%0d starts=%0d late_aw=%0d",job_ops,p,starts,late_aw);
        $finish;
    end
endmodule
