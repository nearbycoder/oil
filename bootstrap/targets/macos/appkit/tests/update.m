// Integration test only. The production host uses Sparkle's own UI.
// Run the actual installer on a throwaway copy with a unique identifier.
#import <Sparkle/Sparkle.h>

static void failed(NSError *error) {
    fprintf(stderr, "Updater %s\n", error.description.UTF8String);
    exit(2);
}

@interface TestUpdater : NSObject <SPUUserDriver, SPUUpdaterDelegate>
@end

@implementation TestUpdater
- (NSString *)feedURLStringForUpdater:(SPUUpdater *)sender {
    return string(getenv("OMAC_TEST_FEED"));
}
- (void)showUpdatePermissionRequest:(SPUUpdatePermissionRequest *)request
                             reply:(void (^)(SUUpdatePermissionResponse *))reply { exit(3); }
- (void)showUserInitiatedUpdateCheckWithCancellation:(void (^)(void))cancellation {}
- (void)showUpdateFoundWithAppcastItem:(SUAppcastItem *)item state:(SPUUserUpdateState *)state
                                reply:(void (^)(SPUUserUpdateChoice))reply {
    require([item.versionString isEqual:@"2"], "unexpected update");
    puts("found"); fflush(stdout);
    reply(SPUUserUpdateChoiceInstall);
}
- (void)showUpdateReleaseNotesWithDownloadData:(SPUDownloadData *)data {}
- (void)showUpdateReleaseNotesFailedToDownloadWithError:(NSError *)error { failed(error); }
- (void)showUpdateNotFoundWithError:(NSError *)error acknowledgement:(void (^)(void))reply { failed(error); }
- (void)showUpdaterError:(NSError *)error acknowledgement:(void (^)(void))reply { failed(error); }
- (void)showDownloadInitiatedWithCancellation:(void (^)(void))cancellation {}
- (void)showDownloadDidReceiveExpectedContentLength:(uint64_t)length {}
- (void)showDownloadDidReceiveDataOfLength:(uint64_t)length {}
- (void)showDownloadDidStartExtractingUpdate {}
- (void)showExtractionReceivedProgress:(double)progress {}
- (void)showReadyToInstallAndRelaunch:(void (^)(SPUUserUpdateChoice))reply {
    puts("install"); fflush(stdout);
    reply(SPUUserUpdateChoiceInstall);
}
- (void)showInstallingUpdateWithApplicationTerminated:(BOOL)terminated
                         retryTerminatingApplication:(void (^)(void))retry {}
- (void)showUpdateInstalledAndRelaunched:(BOOL)relaunched acknowledgement:(void (^)(void))reply { reply(); }
- (void)dismissUpdateInstallation {}
@end

static void probeWindow(void) {
    static SPUUpdater *updater;
    static TestUpdater *test;
    test = [TestUpdater new];
    NSBundle *bundle = NSBundle.mainBundle;
    updater = [[SPUUpdater alloc] initWithHostBundle:bundle applicationBundle:bundle
                                        userDriver:test delegate:test];
    NSError *error = nil;
    if (![updater startUpdater:&error]) failed(error);
    [updater checkForUpdates];
}
