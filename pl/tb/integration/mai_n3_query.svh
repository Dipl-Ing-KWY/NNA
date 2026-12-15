        // 11 is a file-transport token, not an accelerator opcode.
        11: begin
          check(b<=3 && ((b==0 && !online && !staged) ||
                (b==1 && staged==closed && closed>released && vis_req && !irq) ||
                (b==2 && staged==masked && irq && !vis_req) ||
                (b==3 && accepted_acks==staged && !irq && !vis_req)), "snapshot phase");
          check(a[31:24]==8'hae && a[23]==gpio_i[63] && a[22:9]==14'h3e80, "bad query");
          gpio_o[31:0]=a;
          repeat(18) @(negedge clk);
          reply=gpio_i[63:32];
          repeat(4) @(negedge clk);
          check(reply===gpio_i[63:32] && reply[20:17]==4'he && reply[16:8]==a[8:0],
                "late or unstable observer reply");
          check(!dut.fence_valid && !dut.vis_ack, "query asserted grant");
        end
