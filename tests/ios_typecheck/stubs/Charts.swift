// Swift Charts API stub for Linux type-checking (never shipped). iOS 17 SDK shapes.
import SwiftUI

public protocol Plottable {}
extension Date: Plottable {}
extension Double: Plottable {}
extension Float: Plottable {}
extension Int: Plottable {}
extension String: Plottable {}

public struct PlottableValue<Value: Plottable> {
    public static func value(_ label: LocalizedStringKey, _ value: Value) -> PlottableValue<Value> { fatalError() }
    @_disfavoredOverload public static func value<S: StringProtocol>(_ label: S, _ value: Value) -> PlottableValue<Value> { fatalError() }
    public static func value(_ label: Text, _ value: Value) -> PlottableValue<Value> { fatalError() }
    public static func value(_ label: LocalizedStringKey, _ value: Value, unit: Calendar.Component) -> PlottableValue<Value> where Value == Date { fatalError() }
    @_disfavoredOverload public static func value<S: StringProtocol>(_ label: S, _ value: Value, unit: Calendar.Component) -> PlottableValue<Value> where Value == Date { fatalError() }
}

public protocol ChartContent {
    associatedtype Body: ChartContent
    @ChartContentBuilder var body: Self.Body { get }
}
extension Never: ChartContent {}
public struct _ChartTuple<T>: ChartContent { public var body: Never { fatalError() } }
public struct _ChartConditional<T, F>: ChartContent { public var body: Never { fatalError() } }
public struct _ChartOptional<T>: ChartContent { public var body: Never { fatalError() } }
public struct _ChartModified<C>: ChartContent { public var body: Never { fatalError() } }

@resultBuilder
public struct ChartContentBuilder {
    public static func buildExpression<C: ChartContent>(_ c: C) -> C { c }
    public static func buildBlock() -> _ChartTuple<()> { fatalError() }
    public static func buildBlock<C: ChartContent>(_ c: C) -> C { c }
    public static func buildBlock<each C: ChartContent>(_ c: repeat each C) -> _ChartTuple<(repeat each C)> { fatalError() }
    public static func buildIf<C: ChartContent>(_ c: C?) -> _ChartOptional<C> { fatalError() }
    public static func buildEither<T: ChartContent, F: ChartContent>(first: T) -> _ChartConditional<T, F> { fatalError() }
    public static func buildEither<T: ChartContent, F: ChartContent>(second: F) -> _ChartConditional<T, F> { fatalError() }
    public static func buildLimitedAvailability<C: ChartContent>(_ c: C) -> _ChartOptional<C> { fatalError() }
}

extension ForEach: ChartContent where Content: ChartContent {}
extension ForEach where Data: RandomAccessCollection, Content: ChartContent {
    public init(_ data: Data, id: KeyPath<Data.Element, ID>, @ChartContentBuilder content: @escaping (Data.Element) -> Content) { fatalError() }
}
extension ForEach where Data: RandomAccessCollection, ID == Data.Element.ID, Content: ChartContent, Data.Element: Identifiable {
    public init(_ data: Data, @ChartContentBuilder content: @escaping (Data.Element) -> Content) { fatalError() }
}

public struct InterpolationMethod: Equatable {
    public static let linear = InterpolationMethod(), monotone = InterpolationMethod(), catmullRom = InterpolationMethod(), cardinal = InterpolationMethod()
    public static let stepStart = InterpolationMethod(), stepCenter = InterpolationMethod(), stepEnd = InterpolationMethod()
}
public protocol ChartSymbolShape: Shape {}
public struct BasicChartSymbolShape: ChartSymbolShape {
    public func path(in rect: CGRect) -> Path { Path() }
    public static let circle = BasicChartSymbolShape(), square = BasicChartSymbolShape(), triangle = BasicChartSymbolShape(), diamond = BasicChartSymbolShape()
    public static let pentagon = BasicChartSymbolShape(), plus = BasicChartSymbolShape(), cross = BasicChartSymbolShape(), asterisk = BasicChartSymbolShape()
}
extension ChartSymbolShape where Self == BasicChartSymbolShape {
    public static var circle: BasicChartSymbolShape { .circle }; public static var square: BasicChartSymbolShape { .square }
    public static var triangle: BasicChartSymbolShape { .triangle }; public static var diamond: BasicChartSymbolShape { .diamond }
    public static var pentagon: BasicChartSymbolShape { .pentagon }; public static var plus: BasicChartSymbolShape { .plus }
    public static var cross: BasicChartSymbolShape { .cross }; public static var asterisk: BasicChartSymbolShape { .asterisk }
}
public struct AnnotationPosition {
    public static let automatic = AnnotationPosition(), overlay = AnnotationPosition(), top = AnnotationPosition(), bottom = AnnotationPosition()
    public static let leading = AnnotationPosition(), trailing = AnnotationPosition(), topLeading = AnnotationPosition(), topTrailing = AnnotationPosition()
    public static let bottomLeading = AnnotationPosition(), bottomTrailing = AnnotationPosition()
}
public struct AnnotationOverflowResolution {
    public init(x: Strategy = .automatic, y: Strategy = .automatic) {}
    public static let automatic = AnnotationOverflowResolution()
    public struct Strategy { public static let automatic = Strategy(), disabled = Strategy(), padScale = Strategy(); public static func fit(to: Boundary) -> Strategy { .init() } }
    public struct Boundary { public static let chart = Boundary(), plot = Boundary(), automatic = Boundary() }
}
public struct MarkStackingMethod { public static let standard = MarkStackingMethod(), normalized = MarkStackingMethod(), center = MarkStackingMethod(), unstacked = MarkStackingMethod() }
public struct MarkDimension: ExpressibleByFloatLiteral, ExpressibleByIntegerLiteral {
    public init(floatLiteral: Double) {}; public init(integerLiteral: Int) {}
    public static let automatic = MarkDimension(integerLiteral: 0)
    public static func fixed(_ v: CGFloat) -> MarkDimension { .init(integerLiteral: 0) }
    public static func ratio(_ v: CGFloat) -> MarkDimension { .init(integerLiteral: 0) }
    public static func inset(_ v: CGFloat) -> MarkDimension { .init(integerLiteral: 0) }
}

extension ChartContent {
    public func foregroundStyle<S: ShapeStyle>(_ style: S) -> _ChartModified<Self> { fatalError() }
    public func foregroundStyle<D: Plottable>(by value: PlottableValue<D>) -> _ChartModified<Self> { fatalError() }
    public func opacity(_ value: Double) -> _ChartModified<Self> { fatalError() }
    public func lineStyle(_ style: StrokeStyle) -> _ChartModified<Self> { fatalError() }
    public func interpolationMethod(_ method: InterpolationMethod) -> _ChartModified<Self> { fatalError() }
    public func symbol<S: ChartSymbolShape>(_ symbol: S) -> _ChartModified<Self> { fatalError() }
    public func symbol<V: View>(@ViewBuilder _ symbol: () -> V) -> _ChartModified<Self> { fatalError() }
    public func symbol<D: Plottable>(by value: PlottableValue<D>) -> _ChartModified<Self> { fatalError() }
    public func symbolSize(_ size: CGFloat) -> _ChartModified<Self> { fatalError() }
    public func symbolSize(_ size: CGSize) -> _ChartModified<Self> { fatalError() }
    public func position<D: Plottable>(by value: PlottableValue<D>, axis: Axis? = nil, span: MarkDimension = .automatic) -> _ChartModified<Self> { fatalError() }
    public func cornerRadius(_ radius: CGFloat, style: RoundedCornerStyle = .circular) -> _ChartModified<Self> { fatalError() }
    public func annotation<C: View>(position: AnnotationPosition = .automatic, alignment: Alignment = .center, spacing: CGFloat? = nil, overflowResolution: AnnotationOverflowResolution = .automatic, @ViewBuilder content: @escaping () -> C) -> _ChartModified<Self> { fatalError() }
    public func accessibilityLabel(_ label: Text) -> _ChartModified<Self> { fatalError() }
    @_disfavoredOverload public func accessibilityLabel<S: StringProtocol>(_ label: S) -> _ChartModified<Self> { fatalError() }
    public func accessibilityValue(_ value: Text) -> _ChartModified<Self> { fatalError() }
    @_disfavoredOverload public func accessibilityValue<S: StringProtocol>(_ value: S) -> _ChartModified<Self> { fatalError() }
    public func accessibilityHidden(_ hidden: Bool) -> _ChartModified<Self> { fatalError() }
    public func zIndex(_ value: Double) -> _ChartModified<Self> { fatalError() }
    public func alignsMarkStylesWithPlotArea(_ a: Bool = true) -> _ChartModified<Self> { fatalError() }
}

public struct LineMark: ChartContent {
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, y: PlottableValue<Y>) {}
    public init<X: Plottable, Y: Plottable, S: Plottable>(x: PlottableValue<X>, y: PlottableValue<Y>, series: PlottableValue<S>) {}
    public var body: Never { fatalError() }
}
public struct PointMark: ChartContent {
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, y: PlottableValue<Y>) {}
    public var body: Never { fatalError() }
}
public struct AreaMark: ChartContent {
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, y: PlottableValue<Y>, stacking: MarkStackingMethod = .standard) {}
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, yStart: PlottableValue<Y>, yEnd: PlottableValue<Y>) {}
    public init<X: Plottable, Y: Plottable, S: Plottable>(x: PlottableValue<X>, yStart: PlottableValue<Y>, yEnd: PlottableValue<Y>, series: PlottableValue<S>) {}
    public var body: Never { fatalError() }
}
public struct BarMark: ChartContent {
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, y: PlottableValue<Y>, width: MarkDimension = .automatic, height: MarkDimension = .automatic, stacking: MarkStackingMethod = .standard) {}
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, yStart: PlottableValue<Y>, yEnd: PlottableValue<Y>, width: MarkDimension = .automatic) {}
    public init<X: Plottable, Y: Plottable>(xStart: PlottableValue<X>, xEnd: PlottableValue<X>, y: PlottableValue<Y>, height: MarkDimension = .automatic) {}
    public var body: Never { fatalError() }
}
public struct RuleMark: ChartContent {
    public init<X: Plottable>(x: PlottableValue<X>) {}
    public init<Y: Plottable>(y: PlottableValue<Y>) {}
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, yStart: PlottableValue<Y>, yEnd: PlottableValue<Y>) {}
    public init<X: Plottable, Y: Plottable>(xStart: PlottableValue<X>, xEnd: PlottableValue<X>, y: PlottableValue<Y>) {}
    public var body: Never { fatalError() }
}
public struct RectangleMark: ChartContent {
    public init<X: Plottable>(xStart: PlottableValue<X>, xEnd: PlottableValue<X>) {}
    public init<Y: Plottable>(yStart: PlottableValue<Y>, yEnd: PlottableValue<Y>) {}
    public init<X: Plottable, Y: Plottable>(xStart: PlottableValue<X>, xEnd: PlottableValue<X>, yStart: PlottableValue<Y>, yEnd: PlottableValue<Y>) {}
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, y: PlottableValue<Y>, width: MarkDimension = .automatic, height: MarkDimension = .automatic) {}
    public init<X: Plottable, Y: Plottable>(x: PlottableValue<X>, yStart: PlottableValue<Y>, yEnd: PlottableValue<Y>, width: MarkDimension = .automatic) {}
    public init<X: Plottable, Y: Plottable>(xStart: PlottableValue<X>, xEnd: PlottableValue<X>, y: PlottableValue<Y>, height: MarkDimension = .automatic) {}
    public var body: Never { fatalError() }
}

public struct Chart<Content: View>: View { public var body: Never { fatalError() } }
public struct _ChartPlotContent<C>: View { public var body: Never { fatalError() } }
extension Chart {
    public init<C: ChartContent>(@ChartContentBuilder content: () -> C) where Content == _ChartPlotContent<C> {}
    public init<Data: RandomAccessCollection, C: ChartContent>(_ data: Data, @ChartContentBuilder content: @escaping (Data.Element) -> C) where Data.Element: Identifiable, Content == _ChartPlotContent<ForEach<Data, Data.Element.ID, C>> {}
    public init<Data: RandomAccessCollection, ID: Hashable, C: ChartContent>(_ data: Data, id: KeyPath<Data.Element, ID>, @ChartContentBuilder content: @escaping (Data.Element) -> C) where Content == _ChartPlotContent<ForEach<Data, ID, C>> {}
}

// Axes
public protocol AxisContent {}
public protocol AxisMark: AxisContent {}
public struct _AxisTuple: AxisContent, AxisMark {}
@resultBuilder public struct AxisContentBuilder {
    public static func buildExpression<C: AxisContent>(_ c: C) -> C { c }
    public static func buildBlock<C: AxisContent>(_ c: C) -> C { c }
    public static func buildBlock<each C: AxisContent>(_ c: repeat each C) -> _AxisTuple { fatalError() }
    public static func buildIf<C: AxisContent>(_ c: C?) -> _AxisTuple { fatalError() }
    public static func buildEither<C: AxisContent>(first: C) -> _AxisTuple { fatalError() }
    public static func buildEither<C: AxisContent>(second: C) -> _AxisTuple { fatalError() }
}
@resultBuilder public struct AxisMarkBuilder {
    public static func buildExpression<C: AxisMark>(_ c: C) -> C { c }
    public static func buildBlock() -> _AxisTuple { fatalError() }
    public static func buildBlock<C: AxisMark>(_ c: C) -> C { c }
    public static func buildBlock<each C: AxisMark>(_ c: repeat each C) -> _AxisTuple { fatalError() }
    public static func buildIf<C: AxisMark>(_ c: C?) -> _AxisTuple { fatalError() }
    public static func buildEither<C: AxisMark>(first: C) -> _AxisTuple { fatalError() }
    public static func buildEither<C: AxisMark>(second: C) -> _AxisTuple { fatalError() }
}
public struct AxisValue {
    public var index: Int { 0 }
    public var count: Int { 0 }
    public func `as`<P: Plottable>(_ type: P.Type) -> P? { nil }
}
public struct AxisMarkValues {
    public static func automatic(desiredCount: Int? = nil, roundLowerBound: Bool? = nil, roundUpperBound: Bool? = nil) -> AxisMarkValues { .init() }
    public static var automatic: AxisMarkValues { .init() }
    public static func stride(by component: Calendar.Component, count: Int = 1, roundLowerBound: Bool? = nil, roundUpperBound: Bool? = nil, calendar: Calendar? = nil) -> AxisMarkValues { .init() }
    public static func stride(by step: Double, roundLowerBound: Bool? = nil, roundUpperBound: Bool? = nil) -> AxisMarkValues { .init() }
}
public struct AxisMarkPosition { public static let automatic = AxisMarkPosition(), leading = AxisMarkPosition(), trailing = AxisMarkPosition(), top = AxisMarkPosition(), bottom = AxisMarkPosition() }
public struct AxisMarkPreset { public static let automatic = AxisMarkPreset(), extended = AxisMarkPreset(), aligned = AxisMarkPreset(), inset = AxisMarkPreset() }
public struct AxisMarks<Content>: AxisContent {
    public init(preset: AxisMarkPreset = .automatic, position: AxisMarkPosition = .automatic, values: AxisMarkValues = .automatic) where Content == _AxisTuple {}
    public init<C: AxisMark>(preset: AxisMarkPreset = .automatic, position: AxisMarkPosition = .automatic, values: AxisMarkValues = .automatic, @AxisMarkBuilder content: @escaping (AxisValue) -> C) where Content == C {}
    public init<V: Plottable, C: AxisMark>(preset: AxisMarkPreset = .automatic, position: AxisMarkPosition = .automatic, values: [V], @AxisMarkBuilder content: @escaping (AxisValue) -> C) where Content == C {}
}
public struct AxisGridLine: AxisMark {
    public init(centered: Bool? = nil, stroke: StrokeStyle? = nil) {}
    public func foregroundStyle<S: ShapeStyle>(_ style: S) -> AxisGridLine { self }
}
public struct AxisTick: AxisMark {
    public init(centered: Bool? = nil, length: CGFloat? = nil, stroke: StrokeStyle? = nil) {}
    public func foregroundStyle<S: ShapeStyle>(_ style: S) -> AxisTick { self }
}
public struct AxisValueLabel: AxisMark {
    public init(centered: Bool? = nil, anchor: UnitPoint? = nil, multiLabelAlignment: Alignment? = nil, collisionResolution: AxisValueLabelCollisionResolution = .automatic, offsetsMarks: Bool? = nil, orientation: AxisValueLabelOrientation = .automatic, horizontalSpacing: CGFloat? = nil, verticalSpacing: CGFloat? = nil) {}
    public init<F: FormatStyle>(format: F, centered: Bool? = nil) {}
    public init<C: View>(centered: Bool? = nil, anchor: UnitPoint? = nil, collisionResolution: AxisValueLabelCollisionResolution = .automatic, @ViewBuilder content: () -> C) {}
    public func font(_ font: Font?) -> AxisValueLabel { self }
    public func foregroundStyle<S: ShapeStyle>(_ style: S) -> AxisValueLabel { self }
}
public struct AxisValueLabelCollisionResolution { public static let automatic = AxisValueLabelCollisionResolution(), truncate = AxisValueLabelCollisionResolution(), disabled = AxisValueLabelCollisionResolution(); public static func greedy(priority: Double = 0, minimumSpacing: CGFloat? = nil) -> AxisValueLabelCollisionResolution { .init() } }
public struct AxisValueLabelOrientation { public static let automatic = AxisValueLabelOrientation(), horizontal = AxisValueLabelOrientation(), vertical = AxisValueLabelOrientation(), verticalReversed = AxisValueLabelOrientation() }
public struct ChartProxy {
    public func value<P: Plottable>(atX x: CGFloat, as: P.Type) -> P? { nil }
    public func position<P: Plottable>(forX value: P) -> CGFloat? { nil }
    public var plotFrame: Anchor<CGRect>? { nil }
    public var plotSize: CGSize { .zero }
}
public struct _ChartPlotProxy: View { public var body: Never { fatalError() } }
public struct ChartPlotContent: View { public var body: Never { fatalError() } }
public struct ScaleType { public static let linear = ScaleType(), log = ScaleType(), date = ScaleType(), category = ScaleType() }
public struct PlotDimensionScaleRange { public static func plotDimension(startPadding: CGFloat = 0, endPadding: CGFloat = 0) -> PlotDimensionScaleRange { .init() } }
public struct AxisLabelPosition { public static let automatic = AxisLabelPosition(), leading = AxisLabelPosition(), trailing = AxisLabelPosition(), top = AxisLabelPosition(), bottom = AxisLabelPosition(), overlay = AxisLabelPosition() }

extension View {
    public func chartXScale<D: Plottable>(domain: ClosedRange<D>, type: ScaleType? = nil) -> _Modified<Self> where D: Comparable { .init() }
    public func chartYScale<D: Plottable>(domain: ClosedRange<D>, type: ScaleType? = nil) -> _Modified<Self> where D: Comparable { .init() }
    public func chartXScale(range: PlotDimensionScaleRange) -> _Modified<Self> { .init() }
    public func chartXSelection<P: Plottable>(value: Binding<P?>) -> _Modified<Self> { .init() }
    public func chartXSelection<P: Plottable>(range: Binding<ClosedRange<P>?>) -> _Modified<Self> { .init() }
    public func chartYSelection<P: Plottable>(value: Binding<P?>) -> _Modified<Self> { .init() }
    public func chartLegend(_ visibility: Visibility) -> _Modified<Self> { .init() }
    public func chartLegend(position: AnnotationPosition = .automatic, alignment: Alignment? = nil, spacing: CGFloat? = nil) -> _Modified<Self> { .init() }
    public func chartYAxisLabel(_ labelKey: LocalizedStringKey, position: AxisLabelPosition = .automatic, alignment: Alignment? = nil, spacing: CGFloat? = nil) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func chartYAxisLabel<S: StringProtocol>(_ label: S, position: AxisLabelPosition = .automatic, alignment: Alignment? = nil, spacing: CGFloat? = nil) -> _Modified<Self> { .init() }
    public func chartXAxisLabel(_ labelKey: LocalizedStringKey, position: AxisLabelPosition = .automatic, alignment: Alignment? = nil, spacing: CGFloat? = nil) -> _Modified<Self> { .init() }
    @_disfavoredOverload public func chartXAxisLabel<S: StringProtocol>(_ label: S, position: AxisLabelPosition = .automatic, alignment: Alignment? = nil, spacing: CGFloat? = nil) -> _Modified<Self> { .init() }
    public func chartXAxis<C: AxisContent>(@AxisContentBuilder content: () -> C) -> _Modified<Self> { .init() }
    public func chartYAxis<C: AxisContent>(@AxisContentBuilder content: () -> C) -> _Modified<Self> { .init() }
    public func chartXAxis(_ visibility: Visibility) -> _Modified<Self> { .init() }
    public func chartYAxis(_ visibility: Visibility) -> _Modified<Self> { .init() }
    public func chartForegroundStyleScale<D: Plottable, S: ShapeStyle>(_ mapping: KeyValuePairs<D, S>) -> _Modified<Self> { .init() }
    public func chartOverlay<V: View>(alignment: Alignment = .center, @ViewBuilder content: @escaping (ChartProxy) -> V) -> _Modified<Self> { .init() }
    public func chartBackground<V: View>(alignment: Alignment = .center, @ViewBuilder content: @escaping (ChartProxy) -> V) -> _Modified<Self> { .init() }
    public func chartPlotStyle<C: View>(@ViewBuilder content: @escaping (ChartPlotContent) -> C) -> _Modified<Self> { .init() }
    public func chartScrollableAxes(_ axes: Axis.Set) -> _Modified<Self> { .init() }
    public func chartXVisibleDomain(length: Double) -> _Modified<Self> { .init() }
}
