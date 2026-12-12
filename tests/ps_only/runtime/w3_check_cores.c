/* Offline-built for the existing ARM Linux userland. No MMIO or device access. */
#define _GNU_SOURCE
#include <sched.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    cpu_set_t saved, one, live;
    if (argc != 2 || strcmp(argv[1], "--check-both-cpus"))
        return 2;
    if (sysconf(_SC_NPROCESSORS_ONLN) != 2 ||
        sched_getaffinity(0, sizeof(saved), &saved))
        return 1;
    for (int cpu = 0; cpu < 2; cpu++) {
        CPU_ZERO(&one);
        CPU_SET(cpu, &one);
        if (!CPU_ISSET(cpu, &saved) ||
            sched_setaffinity(0, sizeof(one), &one) ||
            sched_getaffinity(0, sizeof(live), &live) || !CPU_EQUAL(&live, &one))
            return 1;
        for (int i = 0; i < 4096; ++i)
            if (sched_getcpu() != cpu)
                return 1;
        printf("cpu=%d samples=4096 mismatches=0\n", cpu);
    }
    return sched_setaffinity(0, sizeof(saved), &saved) ? 1 : 0;
}
