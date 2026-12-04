import SwiftUI
import UIKit

/// Legacy theme names kept for the preserved advanced/legacy screens.
/// Values now come from the EVision design system (DesignSystem.swift).
enum AppTheme {
    static let background = DS.Palette.background
    static let surface = DS.Palette.surface
    static let elevated = DS.Palette.surfaceMuted

    static let primary = DS.Palette.teal
    static let primaryDark = DS.Palette.tealDeep
    static let green = DS.Palette.emerald
    static let purple = DS.Palette.local

    static let text = DS.Palette.ink
    static let muted = DS.Palette.inkSecondary
    static let border = DS.Palette.border
    static let warning = DS.Palette.amber
    static let danger = DS.Palette.red

    static let radius: CGFloat = DS.Radius.card
    static let compactRadius: CGFloat = DS.Radius.control
}

extension View {
    func cardStyle() -> some View {
        modifier(CardSurface(padding: DS.Spacing.m))
    }

    func softCardStyle() -> some View {
        self
            .padding(DS.Spacing.m)
            .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }
}
