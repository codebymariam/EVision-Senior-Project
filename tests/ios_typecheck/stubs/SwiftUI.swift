// SwiftUI API stub for Linux type-checking of the EVision app (never shipped).
// Signatures follow the iOS 17 SDK as closely as practical. Anything not
// declared here produces a "no member" error that must be triaged by hand.
@_exported import Foundation
@_exported import Combine
@_exported import UIKit

// MARK: View core

@MainActor @preconcurrency
public protocol View {
    associatedtype Body: View
    @ViewBuilder @MainActor var body: Self.Body { get }
}
extension Never: View { public typealias Body = Never; public var body: Never { fatalError() } }

public protocol DynamicProperty {}

@resultBuilder
public struct ViewBuilder {
    public static func buildExpression<Content: View>(_ content: Content) -> Content { content }
    public static func buildBlock() -> EmptyView { EmptyView() }
    public static func buildBlock<Content: View>(_ content: Content) -> Content { content }
    public static func buildBlock<each Content: View>(_ content: repeat each Content) -> TupleView<(repeat each Content)> { fatalError() }
    public static func buildIf<Content: View>(_ content: Content?) -> Content? { content }
    public static func buildEither<T: View, F: View>(first: T) -> _ConditionalContent<T, F> { fatalError() }
    public static func buildEither<T: View, F: View>(second: F) -> _ConditionalContent<T, F> { fatalError() }
    public static func buildLimitedAvailability<Content: View>(_ content: Content) -> AnyView { AnyView(content) }
}
extension Optional: View where Wrapped: View { public typealias Body = Never; public var body: Never { fatalError() } }
public struct TupleView<T>: View { public var body: Never { fatalError() } }
public struct _ConditionalContent<T, F>: View { public var body: Never { fatalError() } }
public struct EmptyView: View { public init() {}; public var body: Never { fatalError() } }
public struct AnyView: View { public init<V: View>(_ view: V) {}; public var body: Never { fatalError() } }
public struct Group<Content>: View { public var body: Never { fatalError() } }
extension Group where Content: View { public init(@ViewBuilder content: () -> Content) {} }
public struct _Modified<Content>: View { public init() {}; public var body: Never { fatalError() } }

public protocol ViewModifier {
    associatedtype Body: View
    typealias Content = _ViewModifier_Content<Self>
    @ViewBuilder @MainActor func body(content: Self.Content) -> Self.Body
}
public struct _ViewModifier_Content<M>: View { public var body: Never { fatalError() } }

public protocol Scene {}
@MainActor @preconcurrency public protocol App { associatedtype Body: Scene; @SceneBuilder @MainActor var body: Body { get }; init() }
extension App { @MainActor public static func main() {} }
@resultBuilder public struct SceneBuilder { public static func buildBlock<S: Scene>(_ s: S) -> S { s } }
public struct WindowGroup<Content: View>: Scene { public init(@ViewBuilder content: () -> Content) {} }
extension Scene { public func environmentObject<O: ObservableObject>(_ o: O) -> Self { self } }

// MARK: Property wrappers

@propertyWrapper @dynamicMemberLookup
public struct Binding<Value> {
    public init(get: @escaping () -> Value, set: @escaping (Value) -> Void) {}
    public init(get: @escaping () -> Value, set: @escaping (Value, Transaction) -> Void) {}
    public init(projectedValue: Binding<Value>) {}
    public init<V>(_ base: Binding<V>) where Value == V? {}
    public init?(_ base: Binding<Value?>) {}
    public static func constant(_ value: Value) -> Binding<Value> { fatalError() }
    public var wrappedValue: Value { get { fatalError() } nonmutating set {} }
    public var projectedValue: Binding<Value> { self }
    public subscript<Subject>(dynamicMember keyPath: WritableKeyPath<Value, Subject>) -> Binding<Subject> { fatalError() }
}
public struct Transaction {}

@propertyWrapper
public struct State<Value>: DynamicProperty {
    public init(wrappedValue value: Value) {}
    public init(initialValue value: Value) {}
    public var wrappedValue: Value { get { fatalError() } nonmutating set {} }
    public var projectedValue: Binding<Value> { fatalError() }
}
// As in SwiftUI: the nil-literal initializer lives in a constrained extension.
extension State where Value: ExpressibleByNilLiteral {
    public init() {}
}

@propertyWrapper
public struct StateObject<ObjectType: ObservableObject>: DynamicProperty {
    public init(wrappedValue thunk: @autoclosure @escaping () -> ObjectType) {}
    public var wrappedValue: ObjectType { fatalError() }
    public var projectedValue: ObservedObject<ObjectType>.Wrapper { fatalError() }
}

@propertyWrapper
public struct ObservedObject<ObjectType: ObservableObject>: DynamicProperty {
    public init(wrappedValue: ObjectType) {}
    public init(initialValue: ObjectType) {}
    public var wrappedValue: ObjectType { fatalError() }
    public var projectedValue: Wrapper { fatalError() }
    @dynamicMemberLookup
    public struct Wrapper {
        public subscript<Subject>(dynamicMember keyPath: ReferenceWritableKeyPath<ObjectType, Subject>) -> Binding<Subject> { fatalError() }
    }
}

@propertyWrapper
public struct EnvironmentObject<ObjectType: ObservableObject>: DynamicProperty {
    public init() {}
    public var wrappedValue: ObjectType { fatalError() }
    public var projectedValue: Wrapper { fatalError() }
    @dynamicMemberLookup
    public struct Wrapper {
        public subscript<Subject>(dynamicMember keyPath: ReferenceWritableKeyPath<ObjectType, Subject>) -> Binding<Subject> { fatalError() }
    }
}

@propertyWrapper
public struct Environment<Value>: DynamicProperty {
    public init(_ keyPath: KeyPath<EnvironmentValues, Value>) {}
    public var wrappedValue: Value { fatalError() }
}

public struct EnvironmentValues {
    public var horizontalSizeClass: UserInterfaceSizeClass? { fatalError() }
    public var verticalSizeClass: UserInterfaceSizeClass? { fatalError() }
    public var dismiss: DismissAction { fatalError() }
    public var colorScheme: ColorScheme { get { fatalError() } set {} }
    public var dynamicTypeSize: DynamicTypeSize { fatalError() }
    public var openURL: OpenURLAction { fatalError() }
    public var scenePhase: ScenePhase { fatalError() }
    public var accessibilityReduceMotion: Bool { fatalError() }
    public var locale: Locale { fatalError() }
    public var timeZone: TimeZone { fatalError() }
}
public enum UserInterfaceSizeClass: Hashable { case compact, regular }
public enum ColorScheme: Hashable, CaseIterable { case light, dark }
public enum ScenePhase: Hashable { case background, inactive, active }
public enum DynamicTypeSize: Hashable, Comparable, CaseIterable {
    case xSmall, small, medium, large, xLarge, xxLarge, xxxLarge, accessibility1, accessibility2, accessibility3, accessibility4, accessibility5
    public var isAccessibilitySize: Bool { false }
}
public struct DismissAction { @MainActor public func callAsFunction() {} }
public struct OpenURLAction { @MainActor public func callAsFunction(_ url: URL) {} }

@propertyWrapper
public struct AppStorage<Value>: DynamicProperty {
    public init(wrappedValue: Value, _ key: String, store: UserDefaults? = nil) where Value == String {}
    public init(wrappedValue: Value, _ key: String, store: UserDefaults? = nil) where Value == Bool {}
    public init(wrappedValue: Value, _ key: String, store: UserDefaults? = nil) where Value == Int {}
    public init(wrappedValue: Value, _ key: String, store: UserDefaults? = nil) where Value == Double {}
    public init(wrappedValue: Value, _ key: String, store: UserDefaults? = nil) where Value: RawRepresentable, Value.RawValue == String {}
    public var wrappedValue: Value { get { fatalError() } nonmutating set {} }
    public var projectedValue: Binding<Value> { fatalError() }
}

@propertyWrapper
public struct FocusState<Value: Hashable>: DynamicProperty {
    public init() where Value == Bool {}
    public init<T: Hashable>() where Value == T? {}
    public var wrappedValue: Value { get { fatalError() } nonmutating set {} }
    public var projectedValue: Binding { fatalError() }
    @propertyWrapper public struct Binding { public init() {}; public var wrappedValue: Value { get { fatalError() } nonmutating set {} }; public var projectedValue: Binding { self } }
}

// MARK: Geometry, alignment

public struct Alignment: Equatable {
    public init(horizontal: HorizontalAlignment, vertical: VerticalAlignment) {}
    public static let center = Alignment(horizontal: .center, vertical: .center)
    public static let leading = Alignment(horizontal: .leading, vertical: .center)
    public static let trailing = Alignment(horizontal: .trailing, vertical: .center)
    public static let top = Alignment(horizontal: .center, vertical: .top)
    public static let bottom = Alignment(horizontal: .center, vertical: .bottom)
    public static let topLeading = Alignment(horizontal: .leading, vertical: .top)
    public static let topTrailing = Alignment(horizontal: .trailing, vertical: .top)
    public static let bottomLeading = Alignment(horizontal: .leading, vertical: .bottom)
    public static let bottomTrailing = Alignment(horizontal: .trailing, vertical: .bottom)
    public static let leadingFirstTextBaseline = Alignment(horizontal: .leading, vertical: .firstTextBaseline)
}
public struct HorizontalAlignment: Equatable {
    public static let leading = HorizontalAlignment(); public static let center = HorizontalAlignment(); public static let trailing = HorizontalAlignment()
}
public struct VerticalAlignment: Equatable {
    public static let top = VerticalAlignment(); public static let center = VerticalAlignment(); public static let bottom = VerticalAlignment()
    public static let firstTextBaseline = VerticalAlignment(); public static let lastTextBaseline = VerticalAlignment()
}
public enum TextAlignment: Hashable { case leading, center, trailing }
public struct Edge: Hashable {
    public static let top = Edge(); public static let bottom = Edge(); public static let leading = Edge(); public static let trailing = Edge()
    public struct Set: OptionSet {
        public let rawValue: Int8; public init(rawValue: Int8) { self.rawValue = rawValue }
        public static let top = Set(rawValue: 1), leading = Set(rawValue: 2), bottom = Set(rawValue: 4), trailing = Set(rawValue: 8)
        public static let all = Set(rawValue: 15), horizontal = Set(rawValue: 10), vertical = Set(rawValue: 5)
    }
}
public struct EdgeInsets: Equatable {
    public init() {}
    public init(top: CGFloat, leading: CGFloat, bottom: CGFloat, trailing: CGFloat) {}
}
public enum Axis: Hashable { case horizontal, vertical
    public struct Set: OptionSet { public let rawValue: Int8; public init(rawValue: Int8) { self.rawValue = rawValue }
        public static let horizontal = Set(rawValue: 1), vertical = Set(rawValue: 2) }
}
public struct UnitPoint: Hashable {
    public init(x: CGFloat, y: CGFloat) {}
    public static let zero = UnitPoint(x: 0, y: 0), center = UnitPoint(x: 0.5, y: 0.5)
    public static let leading = UnitPoint(x: 0, y: 0.5), trailing = UnitPoint(x: 1, y: 0.5), top = UnitPoint(x: 0.5, y: 0), bottom = UnitPoint(x: 0.5, y: 1)
    public static let topLeading = UnitPoint(x: 0, y: 0), topTrailing = UnitPoint(x: 1, y: 0), bottomLeading = UnitPoint(x: 0, y: 1), bottomTrailing = UnitPoint(x: 1, y: 1)
}
public struct GeometryProxy {
    public var size: CGSize { fatalError() }
    public func frame(in space: CoordinateSpace) -> CGRect { fatalError() }
    public subscript<T>(anchor: Anchor<T>) -> T { fatalError() }
}
public struct Anchor<Value> {}
public enum CoordinateSpace { case global, local, named(AnyHashable) }
public struct GeometryReader<Content: View>: View { public init(@ViewBuilder content: @escaping (GeometryProxy) -> Content) {}; public var body: Never { fatalError() } }
public struct ViewThatFits<Content: View>: View { public init(in axes: Axis.Set = [.horizontal, .vertical], @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }

// MARK: Colour, styles, fonts

public protocol ShapeStyle {}
public struct Color: ShapeStyle, View, Hashable {
    public init(red: Double, green: Double, blue: Double, opacity: Double = 1) {}
    public init(white: Double, opacity: Double = 1) {}
    public init(hue: Double, saturation: Double, brightness: Double, opacity: Double = 1) {}
    public init(_ name: String, bundle: Bundle? = nil) {}
    public init(uiColor: UIColor) {}
    public func opacity(_ opacity: Double) -> Color { self }
    public static let black = Color(white: 0), white = Color(white: 1), clear = Color(white: 0, opacity: 0)
    public static let gray = Color(white: 0.5), red = Color(white: 0), orange = Color(white: 0), yellow = Color(white: 0), green = Color(white: 0)
    public static let mint = Color(white: 0), teal = Color(white: 0), cyan = Color(white: 0), blue = Color(white: 0), indigo = Color(white: 0)
    public static let purple = Color(white: 0), pink = Color(white: 0), brown = Color(white: 0)
    public static let primary = Color(white: 0), secondary = Color(white: 0), accentColor = Color(white: 0)
    public var gradient: AnyGradient { fatalError() }
    public var body: Never { fatalError() }
}
public struct AnyGradient: ShapeStyle {}
public struct HierarchicalShapeStyle: ShapeStyle {
    public static let primary = HierarchicalShapeStyle(), secondary = HierarchicalShapeStyle(), tertiary = HierarchicalShapeStyle(), quaternary = HierarchicalShapeStyle()
}
public struct TintShapeStyle: ShapeStyle {}
public struct ForegroundStyle: ShapeStyle {}
public struct BackgroundStyle: ShapeStyle {}
public struct Material: ShapeStyle {
    public static let ultraThinMaterial = Material(), thinMaterial = Material(), regularMaterial = Material(), thickMaterial = Material(), ultraThickMaterial = Material(), bar = Material()
}
public struct AnyShapeStyle: ShapeStyle { public init<S: ShapeStyle>(_ style: S) {} }
extension ShapeStyle where Self == Color {
    public static var black: Color { .black }; public static var white: Color { .white }; public static var clear: Color { .clear }
    public static var gray: Color { .gray }; public static var red: Color { .red }; public static var orange: Color { .orange }
    public static var yellow: Color { .yellow }; public static var green: Color { .green }; public static var blue: Color { .blue }
    public static var teal: Color { .teal }; public static var mint: Color { .mint }; public static var purple: Color { .purple }; public static var indigo: Color { .indigo }; public static var pink: Color { .pink }
}
extension ShapeStyle where Self == HierarchicalShapeStyle {
    public static var primary: HierarchicalShapeStyle { .primary }; public static var secondary: HierarchicalShapeStyle { .secondary }
    public static var tertiary: HierarchicalShapeStyle { .tertiary }; public static var quaternary: HierarchicalShapeStyle { .quaternary }
}
extension ShapeStyle where Self == TintShapeStyle { public static var tint: TintShapeStyle { TintShapeStyle() } }
extension ShapeStyle where Self == Material {
    public static var ultraThinMaterial: Material { .ultraThinMaterial }; public static var thinMaterial: Material { .thinMaterial }
    public static var regularMaterial: Material { .regularMaterial }; public static var thickMaterial: Material { .thickMaterial }
    public static var ultraThickMaterial: Material { .ultraThickMaterial }; public static var bar: Material { .bar }
}
extension ShapeStyle where Self == BackgroundStyle { public static var background: BackgroundStyle { BackgroundStyle() } }
extension ShapeStyle {
    public func opacity(_ opacity: Double) -> some ShapeStyle { self }
}
public struct Gradient: Hashable {
    public init(colors: [Color]) {}
    public init(stops: [Stop]) {}
    public struct Stop: Hashable { public init(color: Color, location: CGFloat) {} }
}
public struct LinearGradient: ShapeStyle, View {
    public init(colors: [Color], startPoint: UnitPoint, endPoint: UnitPoint) {}
    public init(gradient: Gradient, startPoint: UnitPoint, endPoint: UnitPoint) {}
    public init(stops: [Gradient.Stop], startPoint: UnitPoint, endPoint: UnitPoint) {}
    public var body: Never { fatalError() }
}
extension ShapeStyle where Self == LinearGradient {
    public static func linearGradient(colors: [Color], startPoint: UnitPoint, endPoint: UnitPoint) -> LinearGradient { fatalError() }
    public static func linearGradient(_ gradient: Gradient, startPoint: UnitPoint, endPoint: UnitPoint) -> LinearGradient { fatalError() }
}
public struct ImagePaint: ShapeStyle {}

public struct Font: Hashable {
    public enum TextStyle: Hashable, CaseIterable { case largeTitle, title, title2, title3, headline, subheadline, body, callout, footnote, caption, caption2, extraLargeTitle, extraLargeTitle2 }
    public struct Weight: Hashable { public static let ultraLight = Weight(), thin = Weight(), light = Weight(), regular = Weight(), medium = Weight(), semibold = Weight(), bold = Weight(), heavy = Weight(), black = Weight() }
    public enum Design: Hashable { case `default`, serif, rounded, monospaced }
    public enum Leading: Hashable { case standard, tight, loose }
    public struct Width: Hashable { public static let compressed = Width(), condensed = Width(), standard = Width(), expanded = Width() }
    public static let largeTitle = Font(), title = Font(), title2 = Font(), title3 = Font(), headline = Font(), subheadline = Font()
    public static let body = Font(), callout = Font(), footnote = Font(), caption = Font(), caption2 = Font()
    public static func system(_ style: TextStyle, design: Design? = nil, weight: Weight? = nil) -> Font { Font() }
    public static func system(size: CGFloat, weight: Weight? = nil, design: Design? = nil) -> Font { Font() }
    public static func custom(_ name: String, size: CGFloat) -> Font { Font() }
    public static func custom(_ name: String, size: CGFloat, relativeTo: TextStyle) -> Font { Font() }
    public func weight(_ weight: Weight) -> Font { self }
    public func bold() -> Font { self }
    public func italic() -> Font { self }
    public func monospaced() -> Font { self }
    public func monospacedDigit() -> Font { self }
    public func smallCaps() -> Font { self }
    public func leading(_ leading: Leading) -> Font { self }
    public func width(_ width: Width) -> Font { self }
}

// MARK: Shapes

public protocol Shape: View, Sendable { func path(in rect: CGRect) -> Path }
extension Shape { public var body: _ShapeView<Self> { fatalError() } }
public struct _ShapeView<S>: View { public var body: Never { fatalError() } }
public protocol InsettableShape: Shape {}
public enum RoundedCornerStyle: Hashable { case circular, continuous }
public struct StrokeStyle: Equatable {
    public init(lineWidth: CGFloat = 1, lineCap: CGLineCap = .butt, lineJoin: CGLineJoin = .miter, miterLimit: CGFloat = 10, dash: [CGFloat] = [], dashPhase: CGFloat = 0) {}
}
public enum CGLineCap { case butt, round, square }
public enum CGLineJoin { case miter, round, bevel }
public struct FillStyle: Equatable { public init(eoFill: Bool = false, antialiased: Bool = true) {} }
public struct Rectangle: InsettableShape { public init() {}; public func path(in rect: CGRect) -> Path { Path() } }
public struct RoundedRectangle: InsettableShape {
    public init(cornerRadius: CGFloat, style: RoundedCornerStyle = .continuous) {}
    public init(cornerSize: CGSize, style: RoundedCornerStyle = .continuous) {}
    public func path(in rect: CGRect) -> Path { Path() }
}
public struct UnevenRoundedRectangle: InsettableShape {
    public init(topLeadingRadius: CGFloat = 0, bottomLeadingRadius: CGFloat = 0, bottomTrailingRadius: CGFloat = 0, topTrailingRadius: CGFloat = 0, style: RoundedCornerStyle = .continuous) {}
    public func path(in rect: CGRect) -> Path { Path() }
}
public struct Capsule: InsettableShape { public init(style: RoundedCornerStyle = .continuous) {}; public func path(in rect: CGRect) -> Path { Path() } }
public struct Circle: InsettableShape { public init() {}; public func path(in rect: CGRect) -> Path { Path() } }
public struct Ellipse: InsettableShape { public init() {}; public func path(in rect: CGRect) -> Path { Path() } }
public struct Path: Shape {
    public init() {}
    public init(_ callback: (inout Path) -> Void) {}
    public init(_ rect: CGRect) {}
    public init(roundedRect rect: CGRect, cornerRadius: CGFloat, style: RoundedCornerStyle = .continuous) {}
    public mutating func move(to p: CGPoint) {}
    public mutating func addLine(to p: CGPoint) {}
    public mutating func addRect(_ r: CGRect) {}
    public mutating func addLines(_ p: [CGPoint]) {}
    public mutating func closeSubpath() {}
    public mutating func addEllipse(in rect: CGRect) {}
    public mutating func addCurve(to end: CGPoint, control1: CGPoint, control2: CGPoint) {}
    public mutating func addQuadCurve(to end: CGPoint, control: CGPoint) {}
    public func path(in rect: CGRect) -> Path { self }
}
extension Shape {
    public func fill<S: ShapeStyle>(_ content: S, style: FillStyle = FillStyle()) -> some View { _Modified<Self>() }
    public func fill(style: FillStyle = FillStyle()) -> some View { _Modified<Self>() }
    public func stroke<S: ShapeStyle>(_ content: S, lineWidth: CGFloat = 1) -> some View { _Modified<Self>() }
    public func stroke<S: ShapeStyle>(_ content: S, style: StrokeStyle) -> some View { _Modified<Self>() }
    public func stroke(lineWidth: CGFloat = 1) -> some Shape { self }
    public func stroke(style: StrokeStyle) -> some Shape { self }
    public func trim(from: CGFloat = 0, to: CGFloat = 1) -> some Shape { self }
}
extension InsettableShape {
    public func strokeBorder<S: ShapeStyle>(_ content: S, lineWidth: CGFloat = 1, antialiased: Bool = true) -> some View { _Modified<Self>() }
    public func strokeBorder<S: ShapeStyle>(_ content: S, style: StrokeStyle, antialiased: Bool = true) -> some View { _Modified<Self>() }
    public func strokeBorder(lineWidth: CGFloat = 1, antialiased: Bool = true) -> some View { _Modified<Self>() }
    public func inset(by amount: CGFloat) -> some InsettableShape { self }
}
extension Shape where Self == Rectangle { public static var rect: Rectangle { Rectangle() } }
extension Shape where Self == Capsule { public static var capsule: Capsule { Capsule() } }
extension Shape where Self == Circle { public static var circle: Circle { Circle() } }
extension Shape where Self == RoundedRectangle { public static func rect(cornerRadius: CGFloat, style: RoundedCornerStyle = .continuous) -> RoundedRectangle { RoundedRectangle(cornerRadius: cornerRadius, style: style) } }

// MARK: Text & images

public protocol _FormatSpecifiable: Equatable {}
extension Int: _FormatSpecifiable {}; extension Int8: _FormatSpecifiable {}; extension Int16: _FormatSpecifiable {}; extension Int32: _FormatSpecifiable {}; extension Int64: _FormatSpecifiable {}
extension UInt: _FormatSpecifiable {}; extension UInt8: _FormatSpecifiable {}; extension UInt16: _FormatSpecifiable {}; extension UInt32: _FormatSpecifiable {}; extension UInt64: _FormatSpecifiable {}
extension Float: _FormatSpecifiable {}; extension Double: _FormatSpecifiable {}
public struct LocalizedStringKey: ExpressibleByStringInterpolation, Equatable {
    public init(_ value: String) {}
    public init(stringLiteral value: String) {}
    public init(stringInterpolation: StringInterpolation) {}
    public struct StringInterpolation: StringInterpolationProtocol {
        public init(literalCapacity: Int, interpolationCount: Int) {}
        public mutating func appendLiteral(_ literal: String) {}
        public mutating func appendInterpolation(_ string: String) {}
        public mutating func appendInterpolation<Subject: ReferenceConvertible>(_ subject: Subject, formatter: Formatter? = nil) {}
        public mutating func appendInterpolation<Subject: NSObject>(_ subject: Subject, formatter: Formatter? = nil) {}
        public mutating func appendInterpolation<F: FormatStyle>(_ input: F.FormatInput, format: F) where F.FormatInput: Equatable, F.FormatOutput == String {}
        public mutating func appendInterpolation<T: _FormatSpecifiable>(_ value: T) {}
        public mutating func appendInterpolation<T: _FormatSpecifiable>(_ value: T, specifier: String) {}
        public mutating func appendInterpolation(_ text: Text) {}
        public mutating func appendInterpolation(_ image: Image) {}
        public mutating func appendInterpolation(_ date: Date, style: Text.DateStyle) {}
        public mutating func appendInterpolation(_ dates: ClosedRange<Date>) {}
        public mutating func appendInterpolation(_ attributedString: AttributedString) {}
    }
}
public struct Text: View, Equatable {
    public init(_ key: LocalizedStringKey, tableName: String? = nil, bundle: Bundle? = nil, comment: StaticString? = nil) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ content: S) {}
    public init(verbatim content: String) {}
    public init(_ date: Date, style: DateStyle) {}
    public init<F: FormatStyle>(_ input: F.FormatInput, format: F) where F.FormatInput: Equatable, F.FormatOutput == String {}
    public init(_ image: Image) {}
    public init(timerInterval: ClosedRange<Date>, pauseTime: Date? = nil, countsDown: Bool = true, showsHours: Bool = true) {}
    public struct DateStyle { public static let time = DateStyle(), date = DateStyle(), relative = DateStyle(), offset = DateStyle(), timer = DateStyle() }
    public enum Case { case uppercase, lowercase }
    public enum TruncationMode { case head, tail, middle }
    public var body: Never { fatalError() }
    public func font(_ font: Font?) -> Text { self }
    public func fontWeight(_ weight: Font.Weight?) -> Text { self }
    public func fontDesign(_ design: Font.Design?) -> Text { self }
    public func bold() -> Text { self }
    public func bold(_ isActive: Bool) -> Text { self }
    public func italic() -> Text { self }
    public func monospaced(_ isActive: Bool = true) -> Text { self }
    public func monospacedDigit() -> Text { self }
    public func foregroundColor(_ color: Color?) -> Text { self }
    public func foregroundStyle<S: ShapeStyle>(_ style: S) -> Text { self }
    public func tracking(_ tracking: CGFloat) -> Text { self }
    public func kerning(_ kerning: CGFloat) -> Text { self }
    public func underline(_ isActive: Bool = true, color: Color? = nil) -> Text { self }
    public func strikethrough(_ isActive: Bool = true, color: Color? = nil) -> Text { self }
    public func baselineOffset(_ offset: CGFloat) -> Text { self }
    public func textCase(_ textCase: Case?) -> Text { self }
    public static func + (lhs: Text, rhs: Text) -> Text { lhs }
}
public struct Image: View, Equatable {
    public init(systemName: String) {}
    public init(_ name: String, bundle: Bundle? = nil) {}
    public init(decorative name: String, bundle: Bundle? = nil) {}
    public enum ResizingMode { case tile, stretch }
    public enum Scale { case small, medium, large }
    public func resizable(capInsets: EdgeInsets = EdgeInsets(), resizingMode: ResizingMode = .stretch) -> Image { self }
    public func renderingMode(_ mode: TemplateRenderingMode?) -> Image { self }
    public func symbolRenderingMode(_ mode: SymbolRenderingMode?) -> Image { self }
    public enum TemplateRenderingMode { case template, original }
    public enum Interpolation { case none, low, medium, high }
    public func interpolation(_ interpolation: Interpolation) -> Image { self }
    public var body: Never { fatalError() }
}
public struct SymbolRenderingMode { public static let monochrome = SymbolRenderingMode(), hierarchical = SymbolRenderingMode(), palette = SymbolRenderingMode(), multicolor = SymbolRenderingMode() }
public struct Label<Title: View, Icon: View>: View { public var body: Never { fatalError() } }
extension Label where Title == Text, Icon == Image {
    public init(_ titleKey: LocalizedStringKey, systemImage name: String) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, systemImage name: String) {}
}
extension Label {
    public init(@ViewBuilder title: () -> Title, @ViewBuilder icon: () -> Icon) {}
}
public struct LabeledContent<Label, Content>: View { public var body: Never { fatalError() } }
extension LabeledContent where Label == Text, Content: View {
    public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, @ViewBuilder content: () -> Content) {}
}
extension LabeledContent where Label == Text, Content == Text {
    public init<S: StringProtocol>(_ titleKey: LocalizedStringKey, value: S) {}
    @_disfavoredOverload public init<S1: StringProtocol, S2: StringProtocol>(_ title: S1, value: S2) {}
    public init<F: FormatStyle>(_ titleKey: LocalizedStringKey, value: F.FormatInput, format: F) where F.FormatInput: Equatable, F.FormatOutput == String {}
}
extension LabeledContent where Label: View, Content: View {
    public init(@ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {}
}

// MARK: Stacks, layout containers

public struct VStack<Content: View>: View { public init(alignment: HorizontalAlignment = .center, spacing: CGFloat? = nil, @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct HStack<Content: View>: View { public init(alignment: VerticalAlignment = .center, spacing: CGFloat? = nil, @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct ZStack<Content: View>: View { public init(alignment: Alignment = .center, @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct LazyVStack<Content: View>: View { public init(alignment: HorizontalAlignment = .center, spacing: CGFloat? = nil, pinnedViews: PinnedScrollableViews = .init(), @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct LazyHStack<Content: View>: View { public init(alignment: VerticalAlignment = .center, spacing: CGFloat? = nil, pinnedViews: PinnedScrollableViews = .init(), @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct PinnedScrollableViews: OptionSet { public let rawValue: UInt32; public init(rawValue: UInt32) { self.rawValue = rawValue }; public static let sectionHeaders = PinnedScrollableViews(rawValue: 1) }
public struct GridItem {
    public enum Size { case fixed(CGFloat), flexible(minimum: CGFloat = 10, maximum: CGFloat = .infinity), adaptive(minimum: CGFloat, maximum: CGFloat = .infinity) }
    public init(_ size: Size = .flexible(), spacing: CGFloat? = nil, alignment: Alignment? = nil) {}
}
public struct LazyVGrid<Content: View>: View { public init(columns: [GridItem], alignment: HorizontalAlignment = .center, spacing: CGFloat? = nil, pinnedViews: PinnedScrollableViews = .init(), @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct LazyHGrid<Content: View>: View { public init(rows: [GridItem], alignment: VerticalAlignment = .center, spacing: CGFloat? = nil, pinnedViews: PinnedScrollableViews = .init(), @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct Grid<Content: View>: View { public init(alignment: Alignment = .center, horizontalSpacing: CGFloat? = nil, verticalSpacing: CGFloat? = nil, @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct GridRow<Content: View>: View { public init(alignment: VerticalAlignment? = nil, @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct Spacer: View { public init(minLength: CGFloat? = nil) {}; public var body: Never { fatalError() } }
public struct Divider: View { public init() {}; public var body: Never { fatalError() } }
public struct ScrollView<Content: View>: View { public init(_ axes: Axis.Set = .vertical, showsIndicators: Bool = true, @ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct ScrollViewProxy { public func scrollTo<ID: Hashable>(_ id: ID, anchor: UnitPoint? = nil) {} }
public struct ScrollViewReader<Content: View>: View { public init(@ViewBuilder content: @escaping (ScrollViewProxy) -> Content) {}; public var body: Never { fatalError() } }

public struct ForEach<Data, ID: Hashable, Content>: View { public var body: Never { fatalError() } }
extension ForEach where Data: RandomAccessCollection, Content: View {
    public init(_ data: Data, id: KeyPath<Data.Element, ID>, @ViewBuilder content: @escaping (Data.Element) -> Content) {}
}
extension ForEach where Data: RandomAccessCollection, ID == Data.Element.ID, Content: View, Data.Element: Identifiable {
    public init(_ data: Data, @ViewBuilder content: @escaping (Data.Element) -> Content) {}
}
extension ForEach where Data == Range<Int>, ID == Int, Content: View {
    public init(_ data: Range<Int>, @ViewBuilder content: @escaping (Int) -> Content) {}
}

public struct Section<Parent, Content, Footer>: View { public var body: Never { fatalError() } }
extension Section where Parent == Text, Content: View, Footer == EmptyView {
    public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, @ViewBuilder content: () -> Content) {}
}
extension Section where Parent == EmptyView, Content: View, Footer == EmptyView {
    public init(@ViewBuilder content: () -> Content) {}
}
extension Section where Parent: View, Content: View, Footer: View {
    public init(@ViewBuilder content: () -> Content, @ViewBuilder header: () -> Parent, @ViewBuilder footer: () -> Footer) {}
}
extension Section where Parent: View, Content: View, Footer == EmptyView {
    public init(@ViewBuilder content: () -> Content, @ViewBuilder header: () -> Parent) {}
}
extension Section where Parent == EmptyView, Content: View, Footer: View {
    public init(@ViewBuilder content: () -> Content, @ViewBuilder footer: () -> Footer) {}
}
public struct Form<Content: View>: View { public init(@ViewBuilder content: () -> Content) {}; public var body: Never { fatalError() } }
public struct List<SelectionValue: Hashable, Content: View>: View { public var body: Never { fatalError() } }
extension List where SelectionValue == Never {
    public init(@ViewBuilder content: () -> Content) {}
}

// MARK: Controls

public struct Button<Label: View>: View {
    public init(action: @escaping () -> Void, @ViewBuilder label: () -> Label) {}
    public init(role: ButtonRole?, action: @escaping () -> Void, @ViewBuilder label: () -> Label) {}
    public var body: Never { fatalError() }
}
extension Button where Label == Text {
    public init(_ titleKey: LocalizedStringKey, action: @escaping () -> Void) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, action: @escaping () -> Void) {}
    public init(_ titleKey: LocalizedStringKey, role: ButtonRole?, action: @escaping () -> Void) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, role: ButtonRole?, action: @escaping () -> Void) {}
}
extension Button where Label == SwiftUI.Label<Text, Image> {
    public init(_ titleKey: LocalizedStringKey, systemImage: String, action: @escaping () -> Void) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, systemImage: String, action: @escaping () -> Void) {}
    public init(_ titleKey: LocalizedStringKey, systemImage: String, role: ButtonRole?, action: @escaping () -> Void) {}
}
public struct ButtonRole: Equatable { public static let destructive = ButtonRole(), cancel = ButtonRole() }

public struct Toggle<Label: View>: View { public init(isOn: Binding<Bool>, @ViewBuilder label: () -> Label) {}; public var body: Never { fatalError() } }
extension Toggle where Label == Text {
    public init(_ titleKey: LocalizedStringKey, isOn: Binding<Bool>) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, isOn: Binding<Bool>) {}
}
public struct Picker<Label: View, SelectionValue: Hashable, Content: View>: View {
    public init(selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {}
    public var body: Never { fatalError() }
}
extension Picker where Label == Text {
    public init(_ titleKey: LocalizedStringKey, selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content) {}
}
public struct Slider<Label: View, ValueLabel: View>: View { public var body: Never { fatalError() } }
extension Slider where Label == EmptyView, ValueLabel == EmptyView {
    public init<V: BinaryFloatingPoint>(value: Binding<V>, in bounds: ClosedRange<V> = 0...1, onEditingChanged: @escaping (Bool) -> Void = { _ in }) where V.Stride: BinaryFloatingPoint {}
    public init<V: BinaryFloatingPoint>(value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }) where V.Stride: BinaryFloatingPoint {}
}
extension Slider where ValueLabel == EmptyView {
    public init<V: BinaryFloatingPoint>(value: Binding<V>, in bounds: ClosedRange<V> = 0...1, @ViewBuilder label: () -> Label, onEditingChanged: @escaping (Bool) -> Void = { _ in }) where V.Stride: BinaryFloatingPoint {}
    public init<V: BinaryFloatingPoint>(value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1, @ViewBuilder label: () -> Label, onEditingChanged: @escaping (Bool) -> Void = { _ in }) where V.Stride: BinaryFloatingPoint {}
}
public struct Stepper<Label: View>: View {
    public init<V: Strideable>(value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }, @ViewBuilder label: () -> Label) {}
    public init<V: Strideable>(value: Binding<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }, @ViewBuilder label: () -> Label) {}
    public var body: Never { fatalError() }
}
extension Stepper where Label == Text {
    public init<V: Strideable>(_ titleKey: LocalizedStringKey, value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }) {}
    @_disfavoredOverload public init<S: StringProtocol, V: Strideable>(_ title: S, value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }) {}
    public init<V: Strideable>(_ titleKey: LocalizedStringKey, value: Binding<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }) {}
}
public struct TextField<Label: View>: View { public var body: Never { fatalError() } }
extension TextField where Label == Text {
    public init(_ titleKey: LocalizedStringKey, text: Binding<String>) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, text: Binding<String>) {}
    public init(_ titleKey: LocalizedStringKey, text: Binding<String>, axis: Axis) {}
    public init<F: ParseableFormatStyle>(_ titleKey: LocalizedStringKey, value: Binding<F.FormatInput>, format: F, prompt: Text? = nil) where F.FormatOutput == String {}
    @_disfavoredOverload public init<S: StringProtocol, F: ParseableFormatStyle>(_ title: S, value: Binding<F.FormatInput>, format: F, prompt: Text? = nil) where F.FormatOutput == String {}
    // iOS 15+: optional value binding (empty field = nil)
    public init<F: ParseableFormatStyle>(_ titleKey: LocalizedStringKey, value: Binding<F.FormatInput?>, format: F, prompt: Text? = nil) where F.FormatOutput == String {}
    @_disfavoredOverload public init<S: StringProtocol, F: ParseableFormatStyle>(_ title: S, value: Binding<F.FormatInput?>, format: F, prompt: Text? = nil) where F.FormatOutput == String {}
}
public struct SecureField<Label: View>: View { public var body: Never { fatalError() } }
extension SecureField where Label == Text {
    public init(_ titleKey: LocalizedStringKey, text: Binding<String>) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, text: Binding<String>) {}
}
public struct ProgressView<Label: View, CurrentValueLabel: View>: View { public var body: Never { fatalError() } }
extension ProgressView where Label == EmptyView, CurrentValueLabel == EmptyView {
    public init() {}
    public init<V: BinaryFloatingPoint>(value: V?, total: V = 1.0) {}
}
extension ProgressView where CurrentValueLabel == EmptyView {
    public init(@ViewBuilder label: () -> Label) {}
}
extension ProgressView where Label == Text, CurrentValueLabel == EmptyView {
    public init(_ titleKey: LocalizedStringKey) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S) {}
    public init<S: StringProtocol, V: BinaryFloatingPoint>(_ title: S, value: V?, total: V = 1.0) {}
}
public struct Menu<Label: View, Content: View>: View {
    public init(@ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {}
    public var body: Never { fatalError() }
}
extension Menu where Label == SwiftUI.Label<Text, Image> {
    public init<S: StringProtocol>(_ title: S, systemImage: String, @ViewBuilder content: () -> Content) {}
}
extension Menu where Label == Text {
    public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, @ViewBuilder content: () -> Content) {}
}
public struct DisclosureGroup<Label: View, Content: View>: View {
    public init(isExpanded: Binding<Bool>, @ViewBuilder content: @escaping () -> Content, @ViewBuilder label: () -> Label) {}
    public init(@ViewBuilder content: @escaping () -> Content, @ViewBuilder label: () -> Label) {}
    public var body: Never { fatalError() }
}
extension DisclosureGroup where Label == Text {
    public init(_ titleKey: LocalizedStringKey, isExpanded: Binding<Bool>, @ViewBuilder content: @escaping () -> Content) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, isExpanded: Binding<Bool>, @ViewBuilder content: @escaping () -> Content) {}
    public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: @escaping () -> Content) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, @ViewBuilder content: @escaping () -> Content) {}
}
public struct NavigationStack<Data, Root: View>: View { public var body: Never { fatalError() } }
extension NavigationStack where Data == NavigationPath {
    public init(@ViewBuilder root: () -> Root) {}
    public init(path: Binding<NavigationPath>, @ViewBuilder root: () -> Root) {}
}
public struct NavigationPath { public init() {} }
public struct NavigationLink<Label: View, Destination: View>: View {
    public init(@ViewBuilder destination: () -> Destination, @ViewBuilder label: () -> Label) {}
    public var body: Never { fatalError() }
}
extension NavigationLink where Label == Text {
    public init(_ titleKey: LocalizedStringKey, @ViewBuilder destination: () -> Destination) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, @ViewBuilder destination: () -> Destination) {}
}
public struct TabView<SelectionValue: Hashable, Content: View>: View {
    public init(selection: Binding<SelectionValue>?, @ViewBuilder content: () -> Content) {}
    public var body: Never { fatalError() }
}
extension TabView where SelectionValue == Int { public init(@ViewBuilder content: () -> Content) {} }

public struct ShareLink<Data: RandomAccessCollection, PreviewImage, PreviewIcon, Label: View>: View where Data.Element: Transferable {
    public var body: Never { fatalError() }
}
public protocol Transferable {}
extension URL: Transferable {}
extension String: Transferable {}
extension ShareLink where PreviewImage == Never, PreviewIcon == Never, Label == DefaultShareLinkLabel {
    public init(items: Data, subject: Text? = nil, message: Text? = nil) {}
}
extension ShareLink where PreviewImage == Never, PreviewIcon == Never {
    public init(items: Data, subject: Text? = nil, message: Text? = nil, @ViewBuilder label: () -> Label) {}
}
extension ShareLink where PreviewImage == Never, PreviewIcon == Never, Label == SwiftUI.Label<Text, Image> {
    public init<S: StringProtocol>(_ title: S, items: Data, subject: Text? = nil, message: Text? = nil) {}
}
extension ShareLink where Data == CollectionOfOne<URL>, PreviewImage == Never, PreviewIcon == Never {
    public init(item: URL, subject: Text? = nil, message: Text? = nil, @ViewBuilder label: () -> Label) {}
}
extension ShareLink where Data == CollectionOfOne<URL>, PreviewImage == Never, PreviewIcon == Never, Label == DefaultShareLinkLabel {
    public init(item: URL, subject: Text? = nil, message: Text? = nil) {}
}
public struct DefaultShareLinkLabel: View { public var body: Never { fatalError() } }

public struct ContentUnavailableView<Label: View, Description: View, Actions: View>: View {
    public init(@ViewBuilder label: () -> Label, @ViewBuilder description: () -> Description = { EmptyView() }, @ViewBuilder actions: () -> Actions = { EmptyView() }) {}
    public var body: Never { fatalError() }
}

// MARK: Styles

public protocol ButtonStyle {
    associatedtype Body: View
    typealias Configuration = ButtonStyleConfiguration
    @ViewBuilder func makeBody(configuration: Configuration) -> Body
}
public protocol PrimitiveButtonStyle {}
public struct BorderedButtonStyle: PrimitiveButtonStyle {}
public struct BorderedProminentButtonStyle: PrimitiveButtonStyle {}
public struct BorderlessButtonStyle: PrimitiveButtonStyle {}
public struct PlainButtonStyle: PrimitiveButtonStyle {}
public struct DefaultButtonStyle: PrimitiveButtonStyle {}
extension PrimitiveButtonStyle where Self == BorderedButtonStyle { public static var bordered: BorderedButtonStyle { .init() } }
extension PrimitiveButtonStyle where Self == BorderedProminentButtonStyle { public static var borderedProminent: BorderedProminentButtonStyle { .init() } }
extension PrimitiveButtonStyle where Self == BorderlessButtonStyle { public static var borderless: BorderlessButtonStyle { .init() } }
extension PrimitiveButtonStyle where Self == PlainButtonStyle { public static var plain: PlainButtonStyle { .init() } }
extension PrimitiveButtonStyle where Self == DefaultButtonStyle { public static var automatic: DefaultButtonStyle { .init() } }
public struct ButtonStyleConfiguration { public var label: some View { EmptyView() }; public var isPressed: Bool { false } }
public enum ControlSize: CaseIterable, Hashable { case mini, small, regular, large, extraLarge }
public struct ButtonBorderShape { public static let automatic = ButtonBorderShape(), capsule = ButtonBorderShape(), roundedRectangle = ButtonBorderShape(); public static func roundedRectangle(radius: CGFloat) -> ButtonBorderShape { .init() } }

public protocol PickerStyle {}
public struct SegmentedPickerStyle: PickerStyle {}
public struct MenuPickerStyle: PickerStyle {}
public struct InlinePickerStyle: PickerStyle {}
public struct WheelPickerStyle: PickerStyle {}
public struct NavigationLinkPickerStyle: PickerStyle {}
public struct DefaultPickerStyle: PickerStyle {}
extension PickerStyle where Self == SegmentedPickerStyle { public static var segmented: SegmentedPickerStyle { .init() } }
extension PickerStyle where Self == MenuPickerStyle { public static var menu: MenuPickerStyle { .init() } }
extension PickerStyle where Self == InlinePickerStyle { public static var inline: InlinePickerStyle { .init() } }
extension PickerStyle where Self == WheelPickerStyle { public static var wheel: WheelPickerStyle { .init() } }
extension PickerStyle where Self == NavigationLinkPickerStyle { public static var navigationLink: NavigationLinkPickerStyle { .init() } }
extension PickerStyle where Self == DefaultPickerStyle { public static var automatic: DefaultPickerStyle { .init() } }
public protocol ListStyle {}
public struct InsetGroupedListStyle: ListStyle {}
public struct PlainListStyle: ListStyle {}
public struct GroupedListStyle: ListStyle {}
extension ListStyle where Self == InsetGroupedListStyle { public static var insetGrouped: InsetGroupedListStyle { .init() } }
extension ListStyle where Self == PlainListStyle { public static var plain: PlainListStyle { .init() } }
extension ListStyle where Self == GroupedListStyle { public static var grouped: GroupedListStyle { .init() } }
public protocol FormStyle {}
public struct GroupedFormStyle: FormStyle {}
extension FormStyle where Self == GroupedFormStyle { public static var grouped: GroupedFormStyle { .init() } }
public protocol ProgressViewStyle {}
public struct CircularProgressViewStyle: ProgressViewStyle {}
public struct LinearProgressViewStyle: ProgressViewStyle {}
extension ProgressViewStyle where Self == CircularProgressViewStyle { public static var circular: CircularProgressViewStyle { .init() } }
extension ProgressViewStyle where Self == LinearProgressViewStyle { public static var linear: LinearProgressViewStyle { .init() } }
public protocol LabelStyle {}
public struct IconOnlyLabelStyle: LabelStyle {}
public struct TitleOnlyLabelStyle: LabelStyle {}
public struct TitleAndIconLabelStyle: LabelStyle {}
extension LabelStyle where Self == IconOnlyLabelStyle { public static var iconOnly: IconOnlyLabelStyle { .init() } }
extension LabelStyle where Self == TitleOnlyLabelStyle { public static var titleOnly: TitleOnlyLabelStyle { .init() } }
extension LabelStyle where Self == TitleAndIconLabelStyle { public static var titleAndIcon: TitleAndIconLabelStyle { .init() } }
public protocol DisclosureGroupStyle {}
public protocol TextFieldStyle {}
public struct RoundedBorderTextFieldStyle: TextFieldStyle {}
public struct PlainTextFieldStyle: TextFieldStyle {}
extension TextFieldStyle where Self == RoundedBorderTextFieldStyle { public static var roundedBorder: RoundedBorderTextFieldStyle { .init() } }
extension TextFieldStyle where Self == PlainTextFieldStyle { public static var plain: PlainTextFieldStyle { .init() } }
public protocol ToggleStyle {}
public struct SwitchToggleStyle: ToggleStyle {}
extension ToggleStyle where Self == SwitchToggleStyle { public static var `switch`: SwitchToggleStyle { .init() } }

// MARK: Animation / transitions

public struct Animation: Equatable {
    public static let `default` = Animation(), linear = Animation(), easeIn = Animation(), easeOut = Animation(), easeInOut = Animation(), smooth = Animation(), snappy = Animation(), bouncy = Animation()
    public static func linear(duration: Double) -> Animation { .init() }
    public static func easeIn(duration: Double) -> Animation { .init() }
    public static func easeOut(duration: Double) -> Animation { .init() }
    public static func easeInOut(duration: Double) -> Animation { .init() }
    public static func spring(response: Double = 0.5, dampingFraction: Double = 0.825, blendDuration: Double = 0) -> Animation { .init() }
    public static func spring(duration: Double = 0.5, bounce: Double = 0, blendDuration: Double = 0) -> Animation { .init() }
    public static func smooth(duration: Double = 0.5, extraBounce: Double = 0) -> Animation { .init() }
    public static func snappy(duration: Double = 0.5, extraBounce: Double = 0) -> Animation { .init() }
    public static var spring: Animation { .init() }
    public func delay(_ delay: Double) -> Animation { self }
    public func speed(_ speed: Double) -> Animation { self }
    public func repeatForever(autoreverses: Bool = true) -> Animation { self }
}
public func withAnimation<Result>(_ animation: Animation? = .default, _ body: () throws -> Result) rethrows -> Result { try body() }
public struct AnyTransition {
    public static let opacity = AnyTransition(), identity = AnyTransition(), scale = AnyTransition(), slide = AnyTransition()
    public static func move(edge: Edge) -> AnyTransition { .init() }
    public static func push(from edge: Edge) -> AnyTransition { .init() }
    public static func scale(scale: CGFloat, anchor: UnitPoint = .center) -> AnyTransition { .init() }
    public static func asymmetric(insertion: AnyTransition, removal: AnyTransition) -> AnyTransition { .init() }
    public func combined(with other: AnyTransition) -> AnyTransition { self }
    public func animation(_ animation: Animation?) -> AnyTransition { self }
}
public struct ContentTransition: Equatable {
    public static let identity = ContentTransition(), opacity = ContentTransition(), interpolate = ContentTransition()
    public static func numericText(countsDown: Bool = false) -> ContentTransition { .init() }
    public static func numericText(value: Double) -> ContentTransition { .init() }
    public static var symbolEffect: ContentTransition { .init() }
}

// MARK: Accessibility, toolbar, misc enums

public struct AccessibilityChildBehavior: Hashable { public static let ignore = AccessibilityChildBehavior(), contain = AccessibilityChildBehavior(), combine = AccessibilityChildBehavior() }
public struct AccessibilityTraits: SetAlgebra, Hashable {
    public init() {}
    public static let isButton = AccessibilityTraits(), isHeader = AccessibilityTraits(), isSelected = AccessibilityTraits(), isLink = AccessibilityTraits(), isImage = AccessibilityTraits(), isStaticText = AccessibilityTraits(), updatesFrequently = AccessibilityTraits(), isSummaryElement = AccessibilityTraits()
    public func union(_ other: AccessibilityTraits) -> AccessibilityTraits { self }
    public func intersection(_ other: AccessibilityTraits) -> AccessibilityTraits { self }
    public func symmetricDifference(_ other: AccessibilityTraits) -> AccessibilityTraits { self }
    public func contains(_ member: AccessibilityTraits) -> Bool { false }
    public mutating func insert(_ newMember: AccessibilityTraits) -> (inserted: Bool, memberAfterInsert: AccessibilityTraits) { (true, newMember) }
    public mutating func remove(_ member: AccessibilityTraits) -> AccessibilityTraits? { nil }
    public mutating func update(with newMember: AccessibilityTraits) -> AccessibilityTraits? { nil }
    public mutating func formUnion(_ other: AccessibilityTraits) {}
    public mutating func formIntersection(_ other: AccessibilityTraits) {}
    public mutating func formSymmetricDifference(_ other: AccessibilityTraits) {}
}
public enum Visibility: Hashable, CaseIterable { case automatic, visible, hidden }
public struct ToolbarPlacement { public static let navigationBar = ToolbarPlacement(), tabBar = ToolbarPlacement(), automatic = ToolbarPlacement(), bottomBar = ToolbarPlacement() }
public struct ToolbarItemPlacement {
    public static let automatic = ToolbarItemPlacement(), principal = ToolbarItemPlacement(), navigation = ToolbarItemPlacement(), primaryAction = ToolbarItemPlacement()
    public static let confirmationAction = ToolbarItemPlacement(), cancellationAction = ToolbarItemPlacement(), destructiveAction = ToolbarItemPlacement()
    public static let topBarLeading = ToolbarItemPlacement(), topBarTrailing = ToolbarItemPlacement(), bottomBar = ToolbarItemPlacement(), keyboard = ToolbarItemPlacement()
    public static let navigationBarLeading = ToolbarItemPlacement(), navigationBarTrailing = ToolbarItemPlacement()
}
public protocol ToolbarContent {}
@resultBuilder public struct ToolbarContentBuilder {
    public static func buildBlock<C: ToolbarContent>(_ c: C) -> C { c }
    public static func buildBlock<each C: ToolbarContent>(_ c: repeat each C) -> _ToolbarTuple { fatalError() }
    public static func buildIf<C: ToolbarContent>(_ c: C?) -> _ToolbarTuple { fatalError() }
    public static func buildEither<C: ToolbarContent>(first: C) -> _ToolbarTuple { fatalError() }
    public static func buildEither<C: ToolbarContent>(second: C) -> _ToolbarTuple { fatalError() }
}
public struct _ToolbarTuple: ToolbarContent {}
public struct ToolbarItem<ID, Content: View>: ToolbarContent {}
extension ToolbarItem where ID == () {
    public init(placement: ToolbarItemPlacement = .automatic, @ViewBuilder content: () -> Content) {}
}
public struct ToolbarItemGroup<Content: View>: ToolbarContent { public init(placement: ToolbarItemPlacement = .automatic, @ViewBuilder content: () -> Content) {} }
public enum NavigationBarItem { public enum TitleDisplayMode { case automatic, inline, large } }
public struct SubmitLabel { public static let done = SubmitLabel(), go = SubmitLabel(), next = SubmitLabel(), search = SubmitLabel(), send = SubmitLabel() }
public struct SubmitTriggers: OptionSet { public let rawValue: Int; public init(rawValue: Int) { self.rawValue = rawValue }; public static let text = SubmitTriggers(rawValue: 1) }
public struct TextInputAutocapitalization { public static let never = TextInputAutocapitalization(), words = TextInputAutocapitalization(), sentences = TextInputAutocapitalization(), characters = TextInputAutocapitalization() }
public struct TextSelectability { public static let enabled = TextSelectability(), disabled = TextSelectability() }
public struct PresentationDetent: Hashable { public static let medium = PresentationDetent(), large = PresentationDetent(); public static func fraction(_ f: CGFloat) -> PresentationDetent { .init() }; public static func height(_ h: CGFloat) -> PresentationDetent { .init() } }
public struct ScrollDismissesKeyboardMode { public static let automatic = ScrollDismissesKeyboardMode(), immediately = ScrollDismissesKeyboardMode(), interactively = ScrollDismissesKeyboardMode(), never = ScrollDismissesKeyboardMode() }
public enum ContentSizeCategory { case large }
public struct ContentMode: Hashable { public static let fit = ContentMode(), fill = ContentMode() }
public struct RedactionReasons: OptionSet { public let rawValue: Int; public init(rawValue: Int) { self.rawValue = rawValue }; public static let placeholder = RedactionReasons(rawValue: 1) }
public struct Prominence { public static let standard = Prominence(), increased = Prominence() }
public struct ContentShapeKinds: OptionSet { public let rawValue: Int; public init(rawValue: Int) { self.rawValue = rawValue }; public static let interaction = ContentShapeKinds(rawValue: 1), hoverEffect = ContentShapeKinds(rawValue: 2) }
public struct HoverEffect { public static let automatic = HoverEffect(), highlight = HoverEffect(), lift = HoverEffect() }
public struct SensoryFeedback: Equatable { public static let selection = SensoryFeedback(), success = SensoryFeedback(), warning = SensoryFeedback(), error = SensoryFeedback() }

// MARK: View modifiers

extension View {
    public func modifier<T: ViewModifier>(_ modifier: T) -> _Modified<Self> { .init() }
    // layout
    public func padding(_ insets: EdgeInsets) -> _Modified<Self> { .init() }
    public func padding(_ edges: Edge.Set = .all, _ length: CGFloat? = nil) -> _Modified<Self> { .init() }
    public func padding(_ length: CGFloat) -> _Modified<Self> { .init() }
    public func frame(width: CGFloat? = nil, height: CGFloat? = nil, alignment: Alignment = .center) -> _Modified<Self> { .init() }
    public func frame(minWidth: CGFloat? = nil, idealWidth: CGFloat? = nil, maxWidth: CGFloat? = nil, minHeight: CGFloat? = nil, idealHeight: CGFloat? = nil, maxHeight: CGFloat? = nil, alignment: Alignment = .center) -> _Modified<Self> { .init() }
    public func fixedSize() -> _Modified<Self> { .init() }
    public func fixedSize(horizontal: Bool, vertical: Bool) -> _Modified<Self> { .init() }
    public func layoutPriority(_ value: Double) -> _Modified<Self> { .init() }
    public func offset(x: CGFloat = 0, y: CGFloat = 0) -> _Modified<Self> { .init() }
    public func offset(_ offset: CGSize) -> _Modified<Self> { .init() }
    public func position(x: CGFloat = 0, y: CGFloat = 0) -> _Modified<Self> { .init() }
    public func position(_ position: CGPoint) -> _Modified<Self> { .init() }
    public func aspectRatio(_ ratio: CGFloat? = nil, contentMode: ContentMode) -> _Modified<Self> { .init() }
    public func scaledToFit() -> _Modified<Self> { .init() }
    public func scaledToFill() -> _Modified<Self> { .init() }
    public func zIndex(_ value: Double) -> _Modified<Self> { .init() }
    public func ignoresSafeArea(_ regions: SafeAreaRegions = .all, edges: Edge.Set = .all) -> _Modified<Self> { .init() }
    public func safeAreaInset<V: View>(edge: VerticalEdge, alignment: HorizontalAlignment = .center, spacing: CGFloat? = nil, @ViewBuilder content: () -> V) -> _Modified<Self> { .init() }
    public func safeAreaPadding(_ edges: Edge.Set = .all, _ length: CGFloat? = nil) -> _Modified<Self> { .init() }
    public func containerRelativeFrame(_ axes: Axis.Set, alignment: Alignment = .center) -> _Modified<Self> { .init() }
    public func gridCellColumns(_ count: Int) -> _Modified<Self> { .init() }
    public func gridColumnAlignment(_ guide: HorizontalAlignment) -> _Modified<Self> { .init() }
    public func gridCellAnchor(_ anchor: UnitPoint) -> _Modified<Self> { .init() }
    public func alignmentGuide(_ g: HorizontalAlignment, computeValue: @escaping (ViewDimensions) -> CGFloat) -> _Modified<Self> { .init() }
    // drawing
    public func background<S: ShapeStyle>(_ style: S, ignoresSafeAreaEdges edges: Edge.Set = .all) -> _Modified<Self> { .init() }
    public func background<S: ShapeStyle, T: Shape>(_ style: S, in shape: T, fillStyle: FillStyle = FillStyle()) -> _Modified<Self> { .init() }
    public func background<V: View>(alignment: Alignment = .center, @ViewBuilder content: () -> V) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func background<V: View>(_ background: V, alignment: Alignment = .center) -> _Modified<Self> { .init() }
    public func background(ignoresSafeAreaEdges edges: Edge.Set = .all) -> _Modified<Self> { .init() }
    public func overlay<V: View>(alignment: Alignment = .center, @ViewBuilder content: () -> V) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func overlay<V: View>(_ overlay: V, alignment: Alignment = .center) -> _Modified<Self> { .init() }
    public func overlay<S: ShapeStyle, T: Shape>(_ style: S, in shape: T, fillStyle: FillStyle = FillStyle()) -> _Modified<Self> { .init() }
    public func foregroundStyle<S: ShapeStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func foregroundStyle<S1: ShapeStyle, S2: ShapeStyle>(_ primary: S1, _ secondary: S2) -> _Modified<Self> { .init() }
    public func foregroundColor(_ color: Color?) -> _Modified<Self> { .init() }
    public func tint(_ tint: Color?) -> _Modified<Self> { .init() }
    public func tint<S: ShapeStyle>(_ tint: S?) -> _Modified<Self> { .init() }
    public func backgroundStyle<S: ShapeStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func opacity(_ opacity: Double) -> _Modified<Self> { .init() }
    public func clipShape<S: Shape>(_ shape: S, style: FillStyle = FillStyle()) -> _Modified<Self> { .init() }
    public func clipped(antialiased: Bool = false) -> _Modified<Self> { .init() }
    public func cornerRadius(_ radius: CGFloat, antialiased: Bool = true) -> _Modified<Self> { .init() }
    public func shadow(color: Color = .black.opacity(0.33), radius: CGFloat, x: CGFloat = 0, y: CGFloat = 0) -> _Modified<Self> { .init() }
    public func border<S: ShapeStyle>(_ content: S, width: CGFloat = 1) -> _Modified<Self> { .init() }
    public func mask<M: View>(alignment: Alignment = .center, @ViewBuilder _ mask: () -> M) -> _Modified<Self> { .init() }
    public func blur(radius: CGFloat, opaque: Bool = false) -> _Modified<Self> { .init() }
    public func scaleEffect(_ scale: CGFloat, anchor: UnitPoint = .center) -> _Modified<Self> { .init() }
    public func rotationEffect(_ angle: Angle, anchor: UnitPoint = .center) -> _Modified<Self> { .init() }
    public func saturation(_ amount: Double) -> _Modified<Self> { .init() }
    public func grayscale(_ amount: Double) -> _Modified<Self> { .init() }
    public func drawingGroup(opaque: Bool = false) -> _Modified<Self> { .init() }
    public func compositingGroup() -> _Modified<Self> { .init() }
    public func hidden() -> _Modified<Self> { .init() }
    public func redacted(reason: RedactionReasons) -> _Modified<Self> { .init() }
    public func preferredColorScheme(_ colorScheme: ColorScheme?) -> _Modified<Self> { .init() }
    public func environment<V>(_ keyPath: WritableKeyPath<EnvironmentValues, V>, _ value: V) -> _Modified<Self> { .init() }
    public func environmentObject<T: ObservableObject>(_ object: T) -> _Modified<Self> { .init() }
    public func id<ID: Hashable>(_ id: ID) -> _Modified<Self> { .init() }
    public func tag<V: Hashable>(_ tag: V) -> _Modified<Self> { .init() }
    public func equatable() -> _Modified<Self> { .init() }
    // text
    public func font(_ font: Font?) -> _Modified<Self> { .init() }
    public func fontWeight(_ weight: Font.Weight?) -> _Modified<Self> { .init() }
    public func fontDesign(_ design: Font.Design?) -> _Modified<Self> { .init() }
    public func bold(_ isActive: Bool = true) -> _Modified<Self> { .init() }
    public func monospacedDigit() -> _Modified<Self> { .init() }
    public func monospaced(_ isActive: Bool = true) -> _Modified<Self> { .init() }
    public func lineLimit(_ number: Int?) -> _Modified<Self> { .init() }
    public func lineLimit(_ limit: ClosedRange<Int>) -> _Modified<Self> { .init() }
    public func lineLimit(_ limit: PartialRangeFrom<Int>) -> _Modified<Self> { .init() }
    public func lineSpacing(_ s: CGFloat) -> _Modified<Self> { .init() }
    public func multilineTextAlignment(_ alignment: TextAlignment) -> _Modified<Self> { .init() }
    public func minimumScaleFactor(_ factor: CGFloat) -> _Modified<Self> { .init() }
    public func truncationMode(_ mode: Text.TruncationMode) -> _Modified<Self> { .init() }
    public func textCase(_ textCase: Text.Case?) -> _Modified<Self> { .init() }
    public func tracking(_ tracking: CGFloat) -> _Modified<Self> { .init() }
    public func kerning(_ kerning: CGFloat) -> _Modified<Self> { .init() }
    public func textSelection(_ selectability: TextSelectability) -> _Modified<Self> { .init() }
    public func contentTransition(_ transition: ContentTransition) -> _Modified<Self> { .init() }
    public func dynamicTypeSize(_ size: DynamicTypeSize) -> _Modified<Self> { .init() }
    public func dynamicTypeSize<T: RangeExpression>(_ range: T) -> _Modified<Self> where T.Bound == DynamicTypeSize { .init() }
    public func imageScale(_ scale: Image.Scale) -> _Modified<Self> { .init() }
    public func symbolRenderingMode(_ mode: SymbolRenderingMode?) -> _Modified<Self> { .init() }
    public func symbolVariant(_ variant: SymbolVariants) -> _Modified<Self> { .init() }
    public func labelStyle<S: LabelStyle>(_ style: S) -> _Modified<Self> { .init() }
    // controls
    public func buttonStyle<S: PrimitiveButtonStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func buttonStyle<S: ButtonStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func rotation3DEffect(_ angle: Angle, axis: (x: CGFloat, y: CGFloat, z: CGFloat), anchor: UnitPoint = .center, anchorZ: CGFloat = 0, perspective: CGFloat = 1) -> _Modified<Self> { .init() }
    public func buttonBorderShape(_ shape: ButtonBorderShape) -> _Modified<Self> { .init() }
    public func controlSize(_ size: ControlSize) -> _Modified<Self> { .init() }
    public func pickerStyle<S: PickerStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func listStyle<S: ListStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func formStyle<S: FormStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func progressViewStyle<S: ProgressViewStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func textFieldStyle<S: TextFieldStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func toggleStyle<S: ToggleStyle>(_ style: S) -> _Modified<Self> { .init() }
    public func disabled(_ disabled: Bool) -> _Modified<Self> { .init() }
    public func keyboardType(_ type: UIKeyboardType) -> _Modified<Self> { .init() }
    public func textContentType(_ type: UITextContentType?) -> _Modified<Self> { .init() }
    public func textInputAutocapitalization(_ a: TextInputAutocapitalization?) -> _Modified<Self> { .init() }
    public func autocorrectionDisabled(_ disable: Bool = true) -> _Modified<Self> { .init() }
    public func submitLabel(_ submitLabel: SubmitLabel) -> _Modified<Self> { .init() }
    public func onSubmit(of triggers: SubmitTriggers = .text, _ action: @escaping () -> Void) -> _Modified<Self> { .init() }
    public func focused<V: Hashable>(_ binding: FocusState<V>.Binding, equals value: V) -> _Modified<Self> { .init() }
    public func focused(_ condition: FocusState<Bool>.Binding) -> _Modified<Self> { .init() }
    public func scrollContentBackground(_ visibility: Visibility) -> _Modified<Self> { .init() }
    public func scrollDismissesKeyboard(_ mode: ScrollDismissesKeyboardMode) -> _Modified<Self> { .init() }
    public func scrollIndicators(_ visibility: ScrollIndicatorVisibility, axes: Axis.Set = [.vertical, .horizontal]) -> _Modified<Self> { .init() }
    public func listRowInsets(_ insets: EdgeInsets?) -> _Modified<Self> { .init() }
    public func listRowBackground<V: View>(_ view: V?) -> _Modified<Self> { .init() }
    public func listRowSeparator(_ visibility: Visibility, edges: VerticalEdge.Set = .all) -> _Modified<Self> { .init() }
    public func listSectionSeparator(_ visibility: Visibility) -> _Modified<Self> { .init() }
    // navigation / presentation
    public func navigationTitle(_ titleKey: LocalizedStringKey) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func navigationTitle<S: StringProtocol>(_ title: S) -> _Modified<Self> { .init() }
    public func navigationBarTitleDisplayMode(_ displayMode: NavigationBarItem.TitleDisplayMode) -> _Modified<Self> { .init() }
    public func navigationBarBackButtonHidden(_ hidesBackButton: Bool = true) -> _Modified<Self> { .init() }
    public func navigationDestination<D: Hashable, C: View>(for data: D.Type, @ViewBuilder destination: @escaping (D) -> C) -> _Modified<Self> { .init() }
    public func navigationDestination<V: View>(isPresented: Binding<Bool>, @ViewBuilder destination: () -> V) -> _Modified<Self> { .init() }
    public func toolbar<Content: View>(@ViewBuilder content: () -> Content) -> _Modified<Self> { .init() }
    public func toolbar<Content: ToolbarContent>(@ToolbarContentBuilder content: () -> Content) -> _Modified<Self> { .init() }
    public func toolbar(_ visibility: Visibility, for bars: ToolbarPlacement...) -> _Modified<Self> { .init() }
    public func toolbarBackground(_ visibility: Visibility, for bars: ToolbarPlacement...) -> _Modified<Self> { .init() }
    public func toolbarBackground<S: ShapeStyle>(_ style: S, for bars: ToolbarPlacement...) -> _Modified<Self> { .init() }
    public func tabItem<V: View>(@ViewBuilder _ label: () -> V) -> _Modified<Self> { .init() }
    public func badge(_ count: Int) -> _Modified<Self> { .init() }
    public func badge(_ label: Text?) -> _Modified<Self> { .init() }
    public func sheet<Content: View>(isPresented: Binding<Bool>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping () -> Content) -> _Modified<Self> { .init() }
    public func sheet<Item: Identifiable, Content: View>(item: Binding<Item?>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping (Item) -> Content) -> _Modified<Self> { .init() }
    public func fullScreenCover<Content: View>(isPresented: Binding<Bool>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping () -> Content) -> _Modified<Self> { .init() }
    public func fullScreenCover<Item: Identifiable, Content: View>(item: Binding<Item?>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping (Item) -> Content) -> _Modified<Self> { .init() }
    public func popover<Content: View>(isPresented: Binding<Bool>, attachmentAnchor: PopoverAttachmentAnchor = .rect(.bounds), arrowEdge: Edge = .top, @ViewBuilder content: @escaping () -> Content) -> _Modified<Self> { .init() }
    public func presentationDetents(_ detents: Set<PresentationDetent>) -> _Modified<Self> { .init() }
    public func presentationDragIndicator(_ visibility: Visibility) -> _Modified<Self> { .init() }
    public func interactiveDismissDisabled(_ isDisabled: Bool = true) -> _Modified<Self> { .init() }
    public func alert<A: View>(_ titleKey: LocalizedStringKey, isPresented: Binding<Bool>, @ViewBuilder actions: () -> A) -> _Modified<Self> { .init() }
    public func alert<A: View, M: View>(_ titleKey: LocalizedStringKey, isPresented: Binding<Bool>, @ViewBuilder actions: () -> A, @ViewBuilder message: () -> M) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func alert<S: StringProtocol, A: View, M: View>(_ title: S, isPresented: Binding<Bool>, @ViewBuilder actions: () -> A, @ViewBuilder message: () -> M) -> _Modified<Self> { .init() }
    public func confirmationDialog<A: View>(_ titleKey: LocalizedStringKey, isPresented: Binding<Bool>, titleVisibility: Visibility = .automatic, @ViewBuilder actions: () -> A) -> _Modified<Self> { .init() }
    public func confirmationDialog<A: View, M: View>(_ titleKey: LocalizedStringKey, isPresented: Binding<Bool>, titleVisibility: Visibility = .automatic, @ViewBuilder actions: () -> A, @ViewBuilder message: () -> M) -> _Modified<Self> { .init() }
    // events / lifecycle
    public func onAppear(perform action: (() -> Void)? = nil) -> _Modified<Self> { .init() }
    public func onDisappear(perform action: (() -> Void)? = nil) -> _Modified<Self> { .init() }
    public func task(priority: TaskPriority = .userInitiated, @_inheritActorContext _ action: @escaping @Sendable () async -> Void) -> _Modified<Self> { .init() }
    public func task<T: Equatable>(id value: T, priority: TaskPriority = .userInitiated, @_inheritActorContext _ action: @escaping @Sendable () async -> Void) -> _Modified<Self> { .init() }
    public func refreshable(@_inheritActorContext action: @escaping @Sendable () async -> Void) -> _Modified<Self> { .init() }
    public func onChange<V: Equatable>(of value: V, initial: Bool = false, _ action: @escaping (_ oldValue: V, _ newValue: V) -> Void) -> _Modified<Self> { .init() }
    public func onChange<V: Equatable>(of value: V, initial: Bool = false, _ action: @escaping () -> Void) -> _Modified<Self> { .init() }
    public func onTapGesture(count: Int = 1, perform action: @escaping () -> Void) -> _Modified<Self> { .init() }
    public func onLongPressGesture(minimumDuration: Double = 0.5, perform action: @escaping () -> Void) -> _Modified<Self> { .init() }
    public func onReceive<P>(_ publisher: P, perform action: @escaping (Any) -> Void) -> _Modified<Self> { .init() }
    public func onOpenURL(perform action: @escaping (URL) -> Void) -> _Modified<Self> { .init() }
    public func gesture<G>(_ gesture: G) -> _Modified<Self> { .init() }
    public func simultaneousGesture<G>(_ gesture: G) -> _Modified<Self> { .init() }
    public func contentShape<S: Shape>(_ shape: S, eoFill: Bool = false) -> _Modified<Self> { .init() }
    public func contentShape<S: Shape>(_ kind: ContentShapeKinds, _ shape: S, eoFill: Bool = false) -> _Modified<Self> { .init() }
    public func hoverEffect(_ effect: HoverEffect = .automatic) -> _Modified<Self> { .init() }
    public func sensoryFeedback<T: Equatable>(_ feedback: SensoryFeedback, trigger: T) -> _Modified<Self> { .init() }
    public func allowsHitTesting(_ enabled: Bool) -> _Modified<Self> { .init() }
    public func animation<V: Equatable>(_ animation: Animation?, value: V) -> _Modified<Self> { .init() }
    public func transition(_ t: AnyTransition) -> _Modified<Self> { .init() }
    // accessibility
    public func accessibilityLabel(_ label: Text) -> _Modified<Self> { .init() }
    public func accessibilityLabel(_ labelKey: LocalizedStringKey) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func accessibilityLabel<S: StringProtocol>(_ label: S) -> _Modified<Self> { .init() }
    public func accessibilityValue(_ valueDescription: Text) -> _Modified<Self> { .init() }
    public func accessibilityValue(_ valueKey: LocalizedStringKey) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func accessibilityValue<S: StringProtocol>(_ value: S) -> _Modified<Self> { .init() }
    public func accessibilityHint(_ hintKey: LocalizedStringKey) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func accessibilityHint<S: StringProtocol>(_ hint: S) -> _Modified<Self> { .init() }
    public func accessibilityHidden(_ hidden: Bool) -> _Modified<Self> { .init() }
    public func accessibilityElement(children: AccessibilityChildBehavior = .ignore) -> _Modified<Self> { .init() }
    public func accessibilityAddTraits(_ traits: AccessibilityTraits) -> _Modified<Self> { .init() }
    public func accessibilityRemoveTraits(_ traits: AccessibilityTraits) -> _Modified<Self> { .init() }
    public func accessibilitySortPriority(_ p: Double) -> _Modified<Self> { .init() }
    public func accessibilityIdentifier(_ identifier: String) -> _Modified<Self> { .init() }
    public func accessibilityAction(named nameKey: LocalizedStringKey, _ handler: @escaping () -> Void) -> _Modified<Self> { .init() }
    public func accessibilityAdjustableAction(_ handler: @escaping (AccessibilityAdjustmentDirection) -> Void) -> _Modified<Self> { .init() }
    public func accessibilityChartDescriptor<R>(_ representable: R) -> _Modified<Self> { .init() }
}
public enum AccessibilityAdjustmentDirection { case increment, decrement }
public struct SymbolVariants { public static let none = SymbolVariants(), fill = SymbolVariants(), circle = SymbolVariants(), square = SymbolVariants() }
public struct ScrollIndicatorVisibility { public static let automatic = ScrollIndicatorVisibility(), visible = ScrollIndicatorVisibility(), hidden = ScrollIndicatorVisibility(), never = ScrollIndicatorVisibility() }
public struct SafeAreaRegions: OptionSet { public let rawValue: UInt; public init(rawValue: UInt) { self.rawValue = rawValue }; public static let all = SafeAreaRegions(rawValue: 3), container = SafeAreaRegions(rawValue: 1), keyboard = SafeAreaRegions(rawValue: 2) }
public enum VerticalEdge: Hashable { case top, bottom
    public struct Set: OptionSet { public let rawValue: Int8; public init(rawValue: Int8) { self.rawValue = rawValue }; public static let top = Set(rawValue: 1), bottom = Set(rawValue: 2), all = Set(rawValue: 3) }
}
public enum PopoverAttachmentAnchor { case rect(Anchor<CGRect>.Source), point(UnitPoint) }
extension Anchor { public struct Source { public static var bounds: Anchor<CGRect>.Source { fatalError() } } }
public struct ViewDimensions { public var width: CGFloat { 0 }; public var height: CGFloat { 0 }; public subscript(guide: HorizontalAlignment) -> CGFloat { 0 } }
public struct Angle { public static func degrees(_ d: Double) -> Angle { .init() }; public static func radians(_ r: Double) -> Angle { .init() } }
public struct DragGesture { public init(minimumDistance: CGFloat = 10) {}
    public struct Value { public var location: CGPoint { .zero }; public var translation: CGSize { .zero } }
    public func onChanged(_ action: @escaping (Value) -> Void) -> DragGesture { self }
    public func onEnded(_ action: @escaping (Value) -> Void) -> DragGesture { self }
}
public struct SpatialTapGesture { public init(count: Int = 1) {}
    public struct Value { public var location: CGPoint { .zero } }
    public func onEnded(_ action: @escaping (Value) -> Void) -> SpatialTapGesture { self }
}

@propertyWrapper
public struct ScaledMetric<Value: BinaryFloatingPoint>: DynamicProperty {
    public init(wrappedValue: Value) {}
    public init(wrappedValue: Value, relativeTo textStyle: Font.TextStyle) {}
    public var wrappedValue: Value { fatalError() }
}

// v21.5 — DatePicker (iOS 13+ SwiftUI API, the subset used by the app)
public struct DatePickerComponents: OptionSet, Sendable {
    public let rawValue: UInt
    public init(rawValue: UInt) { self.rawValue = rawValue }
    public static let date = DatePickerComponents(rawValue: 1)
    public static let hourAndMinute = DatePickerComponents(rawValue: 2)
}
public struct DatePicker<Label: View>: View { public var body: Never { fatalError() } }
extension DatePicker where Label == Text {
    public init(_ titleKey: LocalizedStringKey, selection: Binding<Date>, displayedComponents: DatePickerComponents = [.hourAndMinute, .date]) {}
    @_disfavoredOverload public init<S: StringProtocol>(_ title: S, selection: Binding<Date>, displayedComponents: DatePickerComponents = [.hourAndMinute, .date]) {}
    public init(_ titleKey: LocalizedStringKey, selection: Binding<Date>, in range: PartialRangeFrom<Date>, displayedComponents: DatePickerComponents = [.hourAndMinute, .date]) {}
}
