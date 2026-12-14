// Appended to the shipped runtime only for the integration test. Exercise
// genuine AppKit actions without accessibility permissions or input events
// directed at the user's active application.
static void signature(Class cls, SEL selector, const char *result, const char *argument) {
    NSMethodSignature *sig = [cls instanceMethodSignatureForSelector:selector];
    require(sig && !strcmp(sig.methodReturnType, result) &&
            sig.numberOfArguments == (argument ? 3 : 2) &&
            !strcmp([sig getArgumentTypeAtIndex:0], @encode(id)) &&
            !strcmp([sig getArgumentTypeAtIndex:1], @encode(SEL)) &&
            (!argument || !strcmp([sig getArgumentTypeAtIndex:2], argument)), "selector mismatch");
}

static void key(NSButton *button, NSString *value, NSEventModifierFlags flags, unsigned short keyCode) {
    NSEvent *event = [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint
        modifierFlags:flags timestamp:NSProcessInfo.processInfo.systemUptime
        windowNumber:window.windowNumber context:nil characters:value
        charactersIgnoringModifiers:value isARepeat:NO keyCode:keyCode];
    require([button performKeyEquivalent:event], "keyboard shortcut was not handled");
}

static void probeWindow(void) {
    dispatch_async(dispatch_get_main_queue(), ^{
        Class cls = NSClassFromString(@"OilDelegate");
        require(cls == [NSApp.delegate class] && (id)window.delegate == (id)NSApp.delegate &&
                NSClassFromString(@"OilContent") == [window.contentView class], "delegate registration");
        signature(cls, @selector(pressed:), @encode(void), @encode(id));
        signature(cls, @selector(submitted:), @encode(void), @encode(id));
        signature(cls, @selector(changed:), @encode(void), @encode(id));
        signature(cls, @selector(togglePopover:), @encode(void), @encode(id));
        signature(cls, @selector(windowDidResize:), @encode(void), @encode(id));
        signature(cls, @selector(applicationShouldTerminateAfterLastWindowClosed:), @encode(BOOL), @encode(id));
        signature(OilContent.class, @selector(isFlipped), @encode(BOOL), NULL);
        NSButton *start = (NSButton *)lookup(2, NSButton.class);
        NSButton *reset = (NSButton *)lookup(3, NSButton.class);
        NSTextField *clock = (NSTextField *)lookup(1, NSTextField.class);
        NSTextField *statusLabel = (NSTextField *)lookup(4, NSTextField.class);
        require(start.target == NSApp.delegate && start.action == @selector(pressed:) &&
                [clock.stringValue isEqual:@"25:00"] && [start.title isEqual:@"Start"] &&
                !timer && window.contentView.isFlipped, "initial state");
        require((window.styleMask & NSWindowStyleMaskResizable) &&
                NSEqualRects(start.frame, NSMakeRect(82, 190, 124, 36)), "initial layout");
        [window setContentSize:NSMakeSize(500, 300)];
        [window display];
        require(NSEqualRects(start.frame, NSMakeRect(122, 204, 124, 36)), "live resize");
        oil_mac_v1_place(4, NSMakeRect(-15, -23, 400, 24));
        require(NSEqualRects(oil_mac_v1_frame(4), NSMakeRect(-15, -23, 400, 24)), "signed origin");
        [window setContentSize:NSMakeSize(420, 272)];
        require(NSEqualRects(start.frame, NSMakeRect(82, 190, 124, 36)), "restored layout");
        oil_mac_v1_enable(2, false);
        [start performClick:nil];
        require(!start.enabled && !timer, "disabled control performed an action");
        oil_mac_v1_enable(2, true);
        OilCanvas *canvas = (OilCanvas *)views[@5];
        NSBitmapImageRep *initial = canvas.bitmap;
        if (getenv("OMAC_CRUDE")) {
            require([canvas isKindOfClass:OilCanvas.class] && canvas.isAccessibilityElement &&
                    [canvas.accessibilityLabel isEqual:@"Time remaining"], "accessible Crude surface");
            require(initial && initial.pixelsWide == 496 && initial.pixelsHigh == 12 &&
                    !memcmp(initial.bitmapData, "\x22\x69\xe6\xff", 4), "Crude RGB");
            require(!oil_mac_v1_pixels(5, UINT64_MAX, 1, 1, NULL) &&
                    !oil_mac_v1_pixels(5, 4194303, 2, 1, NULL) &&
                    !oil_mac_v1_pixels(5, 0, UINT64_MAX, 9, NULL) &&
                    !oil_mac_v1_pixels(5, 0, 0, 1, NULL) && canvas.bitmap == initial, "bounded RGB copy");
        } else {
            require(!canvas, "unexpected canvas");
        }
        if (getenv("OMAC_MENU")) {
            NSView *popup = popover.contentViewController.view;
            NSButton *popupStart = (NSButton *)lookup(12, NSButton.class);
            NSButton *miniStart = (NSButton *)lookup(23, NSButton.class);
            NSTextField *input = (NSTextField *)lookup(13, NSTextField.class);
            NSTextField *task = (NSTextField *)lookup(21, NSTextField.class);
            require([status.button.title isEqual:@"25:00"] && status.button.target == NSApp.delegate &&
                    status.button.action == @selector(togglePopover:) && !status.visible,
                    "menu bar item and target");
            require(popover.behavior == NSPopoverBehaviorTransient && popup.isFlipped &&
                    popupStart.superview == popup && input.superview == popup &&
                    NSEqualSizes(popup.bounds.size, NSMakeSize(256, 212)), "popover layout");
            require(panel.floatingPanel && !panel.hidesOnDeactivate && !panel.visible &&
                    miniStart.window == panel && task.window == panel, "floating panel layout");
            require(input.editable && input.target == NSApp.delegate && input.action == @selector(submitted:),
                    "text field action");
            require(keepAlive && ![(OilDelegate *)NSApp.delegate windowShouldClose:window],
                    "menu bar app closed with the main window");
            NSSlider *duration = (NSSlider *)lookup(15, NSSlider.class);
            require([duration.accessibilityLabel isEqual:@"Duration in minutes"] && duration.minValue == 1 &&
                    duration.maxValue == 60 && oil_mac_v1_value(15) == 25, "duration control");
            duration.doubleValue = 4.7;
            require([duration sendAction:duration.action to:duration.target] &&
                    [clock.stringValue isEqual:@"05:00"] && [status.button.title isEqual:@"05:00"],
                    "duration change did not update the window and status item");
            oil_mac_v1_set_value(15, 25);
            [reset performClick:nil];
            require([clock.stringValue isEqual:@"25:00"], "reset lost the current slider value");
            input.stringValue = @"Café 🕓";
            require([input sendAction:input.action to:input.target] && [task.stringValue isEqual:input.stringValue],
                    "field submission did not copy UTF-8");
            input.stringValue = [@"é" stringByPaddingToLength:129 withString:@"é" startingAtIndex:0];
            require([input sendAction:input.action to:input.target] && [task.stringValue isEqual:@"Café 🕓"],
                    "oversized text changed the model");
            input.stringValue = @"";
            require([input sendAction:input.action to:input.target] && [task.stringValue isEqual:@"Focus session"],
                    "field clearing");
            [popupStart performClick:nil];
            require(timer.valid && [miniStart.title isEqual:@"Pause"] && [start.title isEqual:@"Pause"],
                    "menu did not start all views");
            [miniStart performClick:nil];
            require(!timer && [popupStart.title isEqual:@"Start"] && [start.title isEqual:@"Start"],
                    "panel did not pause all views");
            [reset performClick:nil];
        } else {
            require(!panel && !popover && !status, "unexpected accessories");
        }
        [start performClick:nil];
        require(timer.valid && [start.title isEqual:@"Pause"] &&
                [statusLabel.stringValue isEqual:@"Focusing"], "click delivery");
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 1400000000), dispatch_get_main_queue(), ^{
            require(![clock.stringValue isEqual:@"25:00"], "live timer");
            if (status) {
                require([clock.stringValue isEqual:status.button.title] &&
                        [clock.stringValue isEqual:((NSTextField *)views[@22]).stringValue] &&
                        [clock.stringValue isEqual:((NSTextField *)views[@11]).stringValue],
                        "views lost the shared clock");
            }
            key(start, @" ", 0, 49);
            require(!timer && [start.title isEqual:@"Start"] && [statusLabel.stringValue isEqual:@"Paused"],
                    "pause via Space");
            key(reset, @"r", NSEventModifierFlagCommand, 15);
            require(!timer && [clock.stringValue isEqual:@"25:00"] &&
                    [statusLabel.stringValue isEqual:@"Focus session"], "reset via Command-R");
            if (canvas) {
                for (int i = 0; i < 100; i++) event(2, 3, 0, 0);
                require(canvas.bitmap == initial, "unexpected bitmap allocation");
            }
            [start performClick:nil];
            [NSApp.delegate applicationDidResignActive:
                [NSNotification notificationWithName:NSApplicationDidResignActiveNotification object:NSApp]];
            [NSApp.delegate applicationDidBecomeActive:
                [NSNotification notificationWithName:NSApplicationDidBecomeActiveNotification object:NSApp]];
            require(timer.valid && [start.title isEqual:@"Pause"], "reactivation");
            NSNotificationCenter *center = NSWorkspace.sharedWorkspace.notificationCenter;
            [center postNotificationName:NSWorkspaceWillSleepNotification object:NSWorkspace.sharedWorkspace];
            require(!timer, "timer remained scheduled after sleep notification");
            [center postNotificationName:NSWorkspaceDidWakeNotification object:NSWorkspace.sharedWorkspace];
            require(timer.valid && [start.title isEqual:@"Pause"], "timer stopped after wake notification");
            puts("AppKit controls passed");
            fflush(stdout);
            [NSApp terminate:nil];
        });
    });
}
