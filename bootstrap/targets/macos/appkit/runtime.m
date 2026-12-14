// The header emitted from bindings.py precedes this file. All messages go
// through SDK declarations. Oil sees numeric control IDs, never pointers.
#import <objc/runtime.h>
#include <time.h>
#ifndef OMAC_PROBE
#define OMAC_PROBE 0
#endif
#if OMAC_SPARKLE
#import <Sparkle/Sparkle.h>
#endif

static void require(bool ok, const char *message) {
    if (!ok) {
        fprintf(stderr, "Oil AppKit: %s\n", message);
        exit(2);
    }
}

static NSString *string(const char *text) {
    NSString *result = [NSString stringWithUTF8String:text];
    require(result != nil, "expected UTF-8");
    return result;
}

static NSString *title;
static NSSize initial;
static NSWindow *window;
static NSPanel *panel;
static NSPopover *popover;
static NSStatusItem *status;
static uint64_t statusKey;
static NSMutableDictionary<NSNumber *, NSView *> *views;
static NSTimer *timer;
static bool ready, delivering, keepAlive;
#if OMAC_PROBE
static uint64_t timerEvents, frames, allocations;
#endif

// No callback borrows another callback's workspace. AppKit can deliver
// notifications synchronously inside a setter. Queue those for the next
// turn, after the active Oil invocation (and any loans) has finished.
static void event(uint64_t kind, uint64_t control, int64_t x, int64_t y) {
    require(NSThread.isMainThread, "expected the main thread");
    if (!ready) return;
    if (delivering) {
        dispatch_async(dispatch_get_main_queue(), ^{ event(kind, control, x, y); });
        return;
    }
    delivering = true;
#if OMAC_PROBE
    if (kind == 3) timerEvents++;
#endif
    // Include sleep, preserve monotonicity across wall clock changes.
    uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000000;
    oil_mac_v1_event(kind, control, x, y, now);
    delivering = false;
}

@interface OilContent : NSView
@end
@implementation OilContent
- (BOOL)isFlipped { return YES; }
@end

// Retain the bitmap and its backing bytes across frames of the same size.
// A redraw reads only the last complete frame, never Oil's live cells.
@interface OilCanvas : NSView
@property(nonatomic, strong) NSBitmapImageRep *bitmap;
@property(nonatomic) uint64_t control;
@end
@implementation OilCanvas
- (BOOL)isFlipped { return YES; }
- (void)drawRect:(NSRect)dirty {
    if (_bitmap) {
        [_bitmap drawInRect:self.bounds fromRect:NSZeroRect operation:NSCompositingOperationCopy
                  fraction:1.0 respectFlipped:YES hints:nil];
    }
}
- (void)mouseDown:(NSEvent *)e {
    NSPoint p = [self convertPoint:e.locationInWindow fromView:nil];
    if (_bitmap && NSPointInRect(p, self.bounds)) {
        event(8, _control, floor(p.x * _bitmap.pixelsWide / self.bounds.size.width),
              floor(p.y * _bitmap.pixelsHigh / self.bounds.size.height));
    }
}
@end

@interface OilDelegate : NSObject <NSApplicationDelegate, NSWindowDelegate>
- (void)pressed:(NSButton *)sender;
- (void)submitted:(NSTextField *)sender;
- (void)changed:(NSSlider *)sender;
- (void)togglePopover:(NSStatusBarButton *)sender;
#if OMAC_SPARKLE
@property(nonatomic, strong) SPUStandardUpdaterController *updates;
#endif
@end

static NSView *lookup(uint64_t key, Class cls) {
    NSView *view = views[@(key)];
    require([view isKindOfClass:cls], "unknown control or incorrect control type");
    return view;
}

static void remember(uint64_t key, NSView *view) {
    require(ready && key > 0 && views.count <= 1024 && !views[@(key)],
            "controls need a live window and unique positive IDs (limit 1024)");
    views[@(key)] = view;
}

static void add(uint64_t key, NSView *view) {
    remember(key, view);
    [window.contentView addSubview:view];
}

void oil_mac_v1_window(const char *name, CGFloat width, CGFloat height) {
    require(!title && width >= 200 && height >= 120 && width <= 8192 && height <= 8192,
            "call mac_window once, with a size from 200x120 to 8192x8192 points");
    title = string(name);
    initial = NSMakeSize(width, height);
}

void oil_mac_v1_label(uint64_t key, const char *text, CGFloat size, bool bold) {
    require(size >= 6 && size <= 256, "font size outside 6..256");
    NSTextField *label = [NSTextField labelWithString:string(text)];
    label.font = [NSFont monospacedDigitSystemFontOfSize:size
                                                weight:bold ? NSFontWeightSemibold : NSFontWeightRegular];
    label.alignment = NSTextAlignmentCenter;
    label.lineBreakMode = NSLineBreakByTruncatingTail;
    add(key, label);
}

void oil_mac_v1_button(uint64_t key, const char *text, const char *shortcut) {
    NSButton *button = [NSButton buttonWithTitle:string(text) target:NSApp.delegate
                                         action:@selector(pressed:)];
    button.identifier = [@(key) stringValue];
    button.keyEquivalent = string(shortcut);
    require(button.keyEquivalent.length <= 1, "expected an empty or one-character shortcut");
    bool plain = [button.keyEquivalent isEqual:@" "] || [button.keyEquivalent isEqual:@"\r"];
    button.keyEquivalentModifierMask = plain ? 0 : NSEventModifierFlagCommand;
    add(key, button);
}

void oil_mac_v1_field(uint64_t key, const char *placeholder) {
    NSTextField *field = [NSTextField textFieldWithString:@""];
    field.placeholderString = string(placeholder);
    field.accessibilityLabel = field.placeholderString;
    field.target = NSApp.delegate;
    field.action = @selector(submitted:);
    field.cell.sendsActionOnEndEditing = NO;
    add(key, field);
}

void oil_mac_v1_slider(uint64_t key, const char *label, uint64_t first, uint64_t last, uint64_t value) {
    require(first < last && last <= UINT32_MAX && first <= value && value <= last,
            "slider needs an increasing u32 range and an in-range initial value");
    NSSlider *slider = [NSSlider sliderWithValue:value minValue:first maxValue:last
                                               target:NSApp.delegate action:@selector(changed:)];
    slider.accessibilityLabel = string(label);
    slider.continuous = YES;
    add(key, slider);
}

uint64_t oil_mac_v1_value(uint64_t key) {
    return llround(((NSSlider *)lookup(key, NSSlider.class)).doubleValue);
}

void oil_mac_v1_set_value(uint64_t key, uint64_t value) {
    NSSlider *slider = (NSSlider *)lookup(key, NSSlider.class);
    require(value >= slider.minValue && value <= slider.maxValue, "slider value outside range");
    slider.doubleValue = value;
}

static NSData *input(uint64_t key) {
    NSTextField *field = (NSTextField *)lookup(key, NSTextField.class);
    require(field.editable, "expected a text field");
    NSData *data = [field.stringValue dataUsingEncoding:NSUTF8StringEncoding];
    require(data && (!data.length || !memchr(data.bytes, 0, data.length)),
            "expected UTF-8 text without embedded NUL");
    return data;
}

uint64_t oil_mac_v1_input_size(uint64_t key) { return input(key).length; }

const char *oil_mac_v1_input(uint64_t key, uint64_t *arena) {
    // Share bytes_from_cells' append-only snapshot arena. The new bytes
    // outlive the field, the Objective-C autorelease pool and this event.
    NSData *data = input(key);
    const uint64_t capacity = 8388608;
    require(*arena < capacity && data.length < capacity - *arena, "Oil snapshot arena full");
    char *result = (char *)(arena + 1) + *arena;
    if (data.length) memcpy(result, data.bytes, data.length);
    result[data.length] = 0;
    *arena += data.length + 1;
    return result;
}

static NSView *container(uint64_t key, CGFloat width, CGFloat height) {
    require(width >= 96 && width <= 2048 && height >= 40 && height <= 2048,
            "expected a panel or popover from 96x40 to 2048x2048 points");
    NSView *root = [[OilContent alloc] initWithFrame:NSMakeRect(0, 0, width, height)];
    remember(key, root);
    return root;
}

void oil_mac_v1_panel(uint64_t key, const char *name, CGFloat width, CGFloat height) {
    require(!panel, "only one floating panel is supported");
    NSView *root = container(key, width, height);
    panel = [[NSPanel alloc] initWithContentRect:root.bounds
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskUtilityWindow
        backing:NSBackingStoreBuffered defer:NO];
    panel.releasedWhenClosed = NO;
    panel.floatingPanel = YES;
    panel.hidesOnDeactivate = NO;
    panel.title = string(name);
    panel.contentView = root;
    [panel center];
}

void oil_mac_v1_status(uint64_t key, const char *text, CGFloat width, CGFloat height) {
    require(!status, "only one menu bar item is supported");
    NSViewController *controller = [NSViewController new];
    controller.view = container(key, width, height);
    popover = [NSPopover new];
    popover.behavior = NSPopoverBehaviorTransient;
    popover.contentViewController = controller;
    popover.contentSize = controller.view.bounds.size;
    status = [NSStatusBar.systemStatusBar statusItemWithLength:NSVariableStatusItemLength];
    statusKey = key;
    if (OMAC_PROBE) status.visible = NO;
    require(status.button != nil, "no menu bar button available");
    status.button.title = string(text);
    status.button.target = NSApp.delegate;
    status.button.action = @selector(togglePopover:);
}

void oil_mac_v1_attach(uint64_t key, uint64_t parent) {
    NSView *view = lookup(key, NSView.class);
    require(![view isKindOfClass:OilContent.class], "cannot attach a content root");
    [lookup(parent, OilContent.class) addSubview:view];
}

bool oil_mac_v1_visible(uint64_t key) {
    NSView *view = lookup(key, OilContent.class);
    return key == statusKey && status ? popover.shown : view.window.visible;
}

void oil_mac_v1_show(uint64_t key, bool visible) {
    NSView *view = lookup(key, OilContent.class);
    if (status && key == statusKey) {
        if (!visible) [popover close];
        else if (!popover.shown && status.visible) {
            [popover showRelativeToRect:status.button.bounds ofView:status.button preferredEdge:NSRectEdgeMinY];
        }
    } else if (!visible) {
        [view.window orderOut:nil];
    } else if (!OMAC_PROBE) {
        if (view.window == window) {
            [window makeKeyAndOrderFront:nil];
            if (@available(macOS 14.0, *)) [NSApp activate];
        } else [view.window orderFront:nil];
    }
}

void oil_mac_v1_text(uint64_t key, const char *text) {
    if (status && key == statusKey) {
        status.button.title = string(text);
        return;
    }
    NSView *view = lookup(key, NSControl.class);
    if ([view isKindOfClass:NSButton.class]) {
        ((NSButton *)view).title = string(text);
    } else {
        require([view isKindOfClass:NSTextField.class], "expected a label, field or button");
        ((NSTextField *)view).stringValue = string(text);
    }
}

void oil_mac_v1_clock(uint64_t key, uint64_t seconds) {
    NSString *value = [NSString stringWithFormat:@"%02llu:%02llu", seconds / 60, seconds % 60];
    if (status && key == statusKey) status.button.title = value;
    else ((NSTextField *)lookup(key, NSTextField.class)).stringValue = value;
}

void oil_mac_v1_enable(uint64_t key, bool enabled) {
    ((NSControl *)lookup(key, NSControl.class)).enabled = enabled;
}

bool oil_mac_v1_focus(uint64_t key) {
    NSView *view = lookup(key, NSControl.class);
    return [view.window makeFirstResponder:view];
}

void oil_mac_v1_place(uint64_t key, NSRect rect) {
    require(key && fabs(rect.origin.x) <= 1048576 && fabs(rect.origin.y) <= 1048576 &&
            rect.size.width >= 0 && rect.size.width <= 32768 &&
            rect.size.height >= 0 && rect.size.height <= 32768, "invalid control frame");
    NSView *view = lookup(key, NSView.class);
    require(![view isKindOfClass:OilContent.class], "cannot place a content root");
    view.frame = rect;
}

NSRect oil_mac_v1_frame(uint64_t key) {
    NSView *view = lookup(key, NSView.class);
    return [view isKindOfClass:OilContent.class] ? view.bounds : view.frame;
}

CGFloat oil_mac_v1_scale(void) {
    require(ready, "no window");
    return window.backingScaleFactor;
}

void oil_mac_v1_timer(uint64_t ms) {
    require(ready && (!ms || (ms >= 10 && ms <= 86400000)), "expected 0 or 10..86400000 ms");
    [timer invalidate];
    timer = nil;
    if (!ms) return;
    timer = [NSTimer timerWithTimeInterval:ms / 1000.0 repeats:YES block:^(NSTimer *source) {
        if (source == timer) event(3, 0, 0, 0);
    }];
    [NSRunLoop.mainRunLoop addTimer:timer forMode:NSRunLoopCommonModes];
}

void oil_mac_v1_canvas(uint64_t key, const char *label) {
    OilCanvas *view = [[OilCanvas alloc] initWithFrame:NSZeroRect];
    view.control = key;
    view.accessibilityElement = YES;
    view.accessibilityRole = NSAccessibilityImageRole;
    view.accessibilityLabel = string(label);
    add(key, view);
}

bool oil_mac_v1_pixels(uint64_t key, uint64_t start, uint64_t w, uint64_t h,
                       const uint64_t *cells) {
    OilCanvas *view = (OilCanvas *)lookup(key, OilCanvas.class);
    if (!w || !h || w > 4096 || h > 4096 || start >= 4194304 || w * h > 4194304 - start) {
        return false;
    }
    NSBitmapImageRep *image = view.bitmap;
    if (!image || image.pixelsWide != (NSInteger)w || image.pixelsHigh != (NSInteger)h) {
        image = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:w pixelsHigh:h
            bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
            colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:w * 4 bitsPerPixel:32];
        if (!image.bitmapData) return false;
        view.bitmap = image;
#if OMAC_PROBE
        allocations++;
#endif
    }
    unsigned char *bits = image.bitmapData;
    for (size_t i = 0; i < w * h; ++i) {
        uint64_t rgb = cells[start + i];
        *bits++ = rgb >> 16; *bits++ = rgb >> 8; *bits++ = rgb; *bits++ = 255;
    }
    view.needsDisplay = YES;
#if OMAC_PROBE
    frames++;
#endif
    return true;
}

void oil_mac_v1_close(void) {
    require(ready, "no window");
    dispatch_async(dispatch_get_main_queue(), ^{ [NSApp terminate:nil]; });
}

void oil_mac_v1_keep_alive(bool enabled) {
    require(ready && (status || !enabled), "create a status item before enabling background mode");
    keepAlive = enabled;
}

#if OMAC_PROBE
static void probeWindow(void);
#endif

@implementation OilDelegate
- (void)changed:(NSSlider *)sender {
    NSNumber *key = [views allKeysForObject:sender].firstObject;
    require(key != nil, "unregistered slider");
    sender.doubleValue = llround(sender.doubleValue);
    event(10, key.unsignedLongLongValue, sender.integerValue, 0);
}
- (void)willSleep:(NSNotification *)notification { event(11, 0, 0, 0); }
- (void)didWake:(NSNotification *)notification { event(12, 0, 0, 0); }
- (void)togglePopover:(NSStatusBarButton *)sender {
    require(status && sender == status.button, "unregistered status item");
    oil_mac_v1_show(statusKey, !popover.shown);
}
- (void)submitted:(NSTextField *)sender {
    NSNumber *key = [views allKeysForObject:sender].firstObject;
    require(key != nil, "unregistered text field");
    event(9, key.unsignedLongLongValue, 0, 0);
}
- (void)pressed:(NSButton *)sender {
    NSNumber *key = [views allKeysForObject:sender].firstObject;
    require(key != nil, "unregistered button");
    event(2, key.unsignedLongLongValue, 0, 0);
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    window = [[NSWindow alloc] initWithContentRect:(NSRect){NSZeroPoint, initial}
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                  NSWindowStyleMaskResizable | NSWindowStyleMaskMiniaturizable
        backing:NSBackingStoreBuffered defer:NO];
    window.releasedWhenClosed = NO;
    window.title = title;
    window.contentMinSize = initial;
    window.contentView = [[OilContent alloc] initWithFrame:(NSRect){NSZeroPoint, initial}];
    window.delegate = self;
    [window center];
    views = [@{ @0 : window.contentView } mutableCopy];
    NSMenu *menu = [NSMenu new];
    NSMenuItem *item = [menu addItemWithTitle:@"" action:NULL keyEquivalent:@""];
    NSMenu *app = [NSMenu new];
    item.submenu = app;
#if OMAC_SPARKLE
    self.updates = [[SPUStandardUpdaterController alloc] initWithStartingUpdater:YES
                                                   updaterDelegate:nil userDriverDelegate:nil];
    [app addItemWithTitle:@"Check for Updates…" action:@selector(checkForUpdates:)
             keyEquivalent:@""].target = self.updates;
    [app addItem:NSMenuItem.separatorItem];
#endif
    [app addItemWithTitle:[@"Quit " stringByAppendingString:title]
                   action:@selector(terminate:) keyEquivalent:@"q"];
    NSApp.mainMenu = menu;
    NSNotificationCenter *center = NSWorkspace.sharedWorkspace.notificationCenter;
    [center addObserver:self selector:@selector(willSleep:) name:NSWorkspaceWillSleepNotification object:nil];
    [center addObserver:self selector:@selector(didWake:) name:NSWorkspaceDidWakeNotification object:nil];
    ready = true;
    event(1, 0, initial.width, initial.height);
#if OMAC_PROBE
    probeWindow();
#else
    [window makeKeyAndOrderFront:nil];
    if (@available(macOS 14.0, *)) [NSApp activate];
#endif
}
- (void)windowDidResize:(NSNotification *)note {
    NSSize size = window.contentView.bounds.size;
    event(4, 0, llround(size.width), llround(size.height));
}
- (BOOL)windowShouldClose:(NSWindow *)sender {
    if (sender == window && keepAlive) {
        [sender orderOut:nil];
        return NO;
    }
    return YES;
}
- (void)windowWillClose:(NSNotification *)note {
    if (note.object == window) {
        [panel orderOut:nil];
        [popover close];
    }
}
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    if (ready && !window.visible && !OMAC_PROBE) [window makeKeyAndOrderFront:nil];
    return YES;
}
- (void)applicationDidBecomeActive:(NSNotification *)note { event(5, 0, 0, 0); }
- (void)applicationDidResignActive:(NSNotification *)note { event(6, 0, 0, 0); }
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app { return !keepAlive; }
- (void)applicationWillTerminate:(NSNotification *)note {
    [NSWorkspace.sharedWorkspace.notificationCenter removeObserver:self];
    [timer invalidate];
    timer = nil;
    event(7, 0, 0, 0);
    ready = false;
    if (status) [NSStatusBar.systemStatusBar removeStatusItem:status];
}
@end

void oil_mac_v1_run(void) {
    @autoreleasepool {
        require(title != nil, "configure mac_window in main");
        NSApplication *app = NSApplication.sharedApplication;
        __attribute__((objc_precise_lifetime)) OilDelegate *delegate = [OilDelegate new];
        app.delegate = delegate;
        [app setActivationPolicy:OMAC_PROBE ? NSApplicationActivationPolicyAccessory :
                                             NSApplicationActivationPolicyRegular];
        [app run];
        app.delegate = nil;
    }
}
