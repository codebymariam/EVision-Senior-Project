// Minimal UIKit stub for Linux type-checking (never shipped).
@_exported import Foundation
public enum UIUserInterfaceStyle: Int { case unspecified, light, dark }
public enum UIAccessibilityContrast: Int { case unspecified, normal, high }
open class UITraitCollection { public var userInterfaceStyle: UIUserInterfaceStyle { .light }; public var accessibilityContrast: UIAccessibilityContrast { .normal } }
open class UIColor {
    public init(red: CGFloat, green: CGFloat, blue: CGFloat, alpha: CGFloat) {}
    public init(white: CGFloat, alpha: CGFloat) {}
    public init(dynamicProvider: @escaping (UITraitCollection) -> UIColor) {}
    public static var systemBackground: UIColor { fatalError() }
    public static var secondarySystemBackground: UIColor { fatalError() }
    public static var label: UIColor { fatalError() }
    public static var secondaryLabel: UIColor { fatalError() }
    public static var separator: UIColor { fatalError() }
    public func withAlphaComponent(_ alpha: CGFloat) -> UIColor { self }
}
public enum UIKeyboardType: Int { case `default`, asciiCapable, numbersAndPunctuation, URL, numberPad, phonePad, namePhonePad, emailAddress, decimalPad, twitter, webSearch, asciiCapableNumberPad }
public struct UITextContentType: Hashable { public static let username = UITextContentType(), password = UITextContentType(), emailAddress = UITextContentType(), URL = UITextContentType(), newPassword = UITextContentType(), oneTimeCode = UITextContentType() }
@MainActor open class UIApplication { public static var shared: UIApplication { fatalError() }; public func open(_ url: URL) {}; public static let openSettingsURLString = "app-settings:" }
@MainActor open class UIPasteboard { public static var general: UIPasteboard { fatalError() }; public var string: String? }
