
// Compiled only for omac profile. Use a private pipe, separate from the
// application's streams, and leave the user's frontmost window alone.
#if OMAC_PROBE && !defined(OMAC_CUSTOM_PROBE)
#import <mach/mach.h>
#import <sys/resource.h>
#import <unistd.h>

typedef struct {
    double wall, cpu;
    uint64_t resident, footprint, peak;
    uint64_t ticks, copies, bitmaps;
} OilSample;

static OilSample sample(void) {
    struct rusage usage;
    task_vm_info_data_t memory;
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    require(!getrusage(RUSAGE_SELF, &usage), "cannot read CPU usage");
    require(task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&memory, &count) == KERN_SUCCESS &&
            count >= TASK_VM_INFO_REV1_COUNT, "cannot read memory usage");
    double cpu = usage.ru_utime.tv_sec + usage.ru_stime.tv_sec +
                 (usage.ru_utime.tv_usec + usage.ru_stime.tv_usec) / 1e6;
    return (OilSample){ NSProcessInfo.processInfo.systemUptime, cpu, memory.resident_size,
                        memory.phys_footprint, memory.resident_size_peak, timerEvents, frames, allocations };
}

static NSDictionary *interval(OilSample start, OilSample end) {
    double wall = end.wall - start.wall;
    return @{@"wallMs": @(wall * 1000), @"cpuMs": @((end.cpu - start.cpu) * 1000),
             @"cpuPercent": @(100 * (end.cpu - start.cpu) / wall),
             @"residentBytes": @(end.resident), @"physicalFootprintBytes": @(end.footprint),
             @"timerEvents": @(end.ticks - start.ticks), @"framesCopied": @(end.copies - start.copies),
             @"bitmapAllocations": @(end.bitmaps - start.bitmaps),
             @"peakResidentBytes": @(end.peak)};
}

static void probeWindow(void) {
    int fd = atoi(getenv("OMAC_PROFILE_FD") ?: "0");
    uint64_t button = strtoull(getenv("OMAC_PROFILE_BUTTON") ?: "0", NULL, 10);
    int seconds = atoi(getenv("OMAC_PROFILE_SECONDS") ?: "0");
    require(fd > 2 && seconds >= 1 && seconds <= 60, "run profile builds with omac profile");
    dispatch_async(dispatch_get_main_queue(), ^{
        [window display];
        require(write(fd, "R", 1) == 1, "cannot report launch");
        OilSample launch = sample();
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, seconds * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            OilSample idle = sample();
            if (button) {
                NSButton *target = (NSButton *)lookup(button, NSButton.class);
                require(target.enabled, "cannot press a disabled button");
                [target performClick:nil];
            }
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, seconds * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
                OilSample after = sample();
                NSDictionary *values = @{@"button": @(button),
                    @"launchFrames": @(launch.copies), @"launchBitmaps": @(launch.bitmaps),
                    @"initial": interval(launch, idle), @"second": interval(idle, after)};
                NSData *json = [NSJSONSerialization dataWithJSONObject:values options:0 error:NULL];
                require(json && write(fd, json.bytes, json.length) == (ssize_t)json.length,
                        "cannot report measurements");
                close(fd);
                [NSApp terminate:nil];
            });
        });
    });
}
#endif
