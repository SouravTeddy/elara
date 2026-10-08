import UIKit
import Capacitor

@UIApplicationMain
class AppDelegate: UIResponder, UIApplicationDelegate {

    var window: UIWindow?

    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        // WKWebView's on-disk storage (localStorage, where points/unlocked
        // cities/onboarding state all live) sits under Library/WebKit by
        // default, and iCloud/iTunes device backups include it unless
        // explicitly excluded. Without this, restoring this device (or a
        // new device) from a backup brings old localStorage back with it —
        // same class of bug as Android's Auto Backup restoring state on a
        // plain reinstall (fixed there via allowBackup="false"), just
        // triggered by a device restore instead of an ordinary reinstall.
        excludeWebKitStorageFromBackup()
        return true
    }

    // Library/WebKit is where WKWebView's default persistent store (incl.
    // localStorage) currently lives — undocumented by Apple and not
    // guaranteed stable across iOS versions, so this is best-effort: if the
    // path's moved, fileExists() is false and this silently no-ops rather
    // than crashing. Worth re-checking against a real device/simulator on
    // whatever iOS version is current when this ships.
    private func excludeWebKitStorageFromBackup() {
        guard var webKitURL = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first else { return }
        webKitURL.appendPathComponent("WebKit")
        guard FileManager.default.fileExists(atPath: webKitURL.path) else { return }
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        do {
            try webKitURL.setResourceValues(values)
        } catch {
            // Non-fatal — worst case this path's data gets backed up as before.
        }
    }

    func applicationWillResignActive(_ application: UIApplication) {
        // Sent when the application is about to move from active to inactive state. This can occur for certain types of temporary interruptions (such as an incoming phone call or SMS message) or when the user quits the application and it begins the transition to the background state.
        // Use this method to pause ongoing tasks, disable timers, and invalidate graphics rendering callbacks. Games should use this method to pause the game.
    }

    func applicationDidEnterBackground(_ application: UIApplication) {
        // Use this method to release shared resources, save user data, invalidate timers, and store enough application state information to restore your application to its current state in case it is terminated later.
        // If your application supports background execution, this method is called instead of applicationWillTerminate: when the user quits.
    }

    func applicationWillEnterForeground(_ application: UIApplication) {
        // Called as part of the transition from the background to the active state; here you can undo many of the changes made on entering the background.
    }

    func applicationDidBecomeActive(_ application: UIApplication) {
        // Restart any tasks that were paused (or not yet started) while the application was inactive. If the application was previously in the background, optionally refresh the user interface.
    }

    func applicationWillTerminate(_ application: UIApplication) {
        // Called when the application is about to terminate. Save data if appropriate. See also applicationDidEnterBackground:.
    }

    func application(_ application: UIApplication,
                     configurationForConnecting connectingSceneSession: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let config = UISceneConfiguration(name: "Default Configuration",
                                          sessionRole: connectingSceneSession.role)
        config.delegateClass = SceneDelegate.self
        return config
    }
}
