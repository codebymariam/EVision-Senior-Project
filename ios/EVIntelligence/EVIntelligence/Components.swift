import SwiftUI

struct MetricCard: View {
    let title: String
    let value: String
    let subtitle: String
    var symbol: String? = nil
    var accent: Color = AppTheme.primary
    var progress: Double? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(title.uppercased())
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(AppTheme.muted)
                    .tracking(0.6)

                Spacer()

                if let symbol {
                    Image(systemName: symbol)
                        .font(.subheadline.bold())
                        .foregroundStyle(accent)
                        .frame(width: 32, height: 32)
                        .background(accent.opacity(0.11))
                        .clipShape(RoundedRectangle(cornerRadius: 9, style: .continuous))
                }
            }

            Text(value)
                .font(.title2.bold())
                .foregroundStyle(AppTheme.text)
                .lineLimit(1)
                .minimumScaleFactor(0.7)

            Text(subtitle)
                .font(.caption)
                .foregroundStyle(AppTheme.muted)
                .lineLimit(2)

            if let progress {
                ProgressView(value: max(0, min(progress, 1)))
                    .tint(accent)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }
}

struct StatusPill: View {
    let text: String
    let kind: Kind

    enum Kind {
        case good, warning, danger, neutral
    }

    private var color: Color {
        switch kind {
        case .good: return AppTheme.primary
        case .warning: return .orange
        case .danger: return .red
        case .neutral: return .gray
        }
    }

    var body: some View {
        Text(text)
            .font(.caption.bold())
            .foregroundStyle(color)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(color.opacity(0.12))
            .clipShape(Capsule())
    }
}

struct DecisionHero: View {
    let decision: String
    let reason: String
    let current: Int?
    let recommended: Int?

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("RECOMMENDED ACTION")
                .font(.caption2.bold())
                .tracking(1.1)
                .foregroundStyle(.white.opacity(0.76))

            Text(decision)
                .font(.system(size: 34, weight: .heavy, design: .rounded))
                .foregroundStyle(.white)

            Text(reason)
                .font(.subheadline)
                .foregroundStyle(.white.opacity(0.86))

            if let current, let recommended {
                HStack(spacing: 12) {
                    SmallHeroMetric(title: "Current", value: "\(current)")
                    SmallHeroMetric(title: "Recommended", value: "\(recommended)")
                }
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            LinearGradient(
                colors: [AppTheme.primary, AppTheme.primaryDark],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
        )
        .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
    }
}

private struct SmallHeroMetric: View {
    let title: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title)
                .font(.caption2)
                .foregroundStyle(.white.opacity(0.70))
            Text(value)
                .font(.headline.bold())
                .foregroundStyle(.white)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.white.opacity(0.12))
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
    }
}

struct EmptyState: View {
    let title: String
    let message: String
    let symbol: String

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: symbol)
                .font(.system(size: 34))
                .foregroundStyle(AppTheme.muted)
            Text(title)
                .font(.headline)
            Text(message)
                .font(.subheadline)
                .foregroundStyle(AppTheme.muted)
                .multilineTextAlignment(.center)
        }
        .padding(32)
        .frame(maxWidth: .infinity)
        .cardStyle()
    }
}

struct AlertPopupCard: View {
    let alert: DashboardAlert
    let onView: () -> Void
    let onDismiss: () -> Void

    private var severityColor: Color {
        switch alert.severity {
        case "CRITICAL", "HIGH": return AppTheme.danger
        case "MEDIUM": return .orange
        default: return AppTheme.primary
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: alert.symbol)
                    .font(.title2.bold())
                    .foregroundStyle(severityColor)
                    .frame(width: 44, height: 44)
                    .background(severityColor.opacity(0.11))
                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))

                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 8) {
                        Text(alert.severity)
                            .font(.caption2.bold())
                            .foregroundStyle(severityColor)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 4)
                            .background(severityColor.opacity(0.11))
                            .clipShape(Capsule())
                        Text("SYSTEM ALERT")
                            .font(.caption2.bold())
                            .foregroundStyle(AppTheme.muted)
                    }
                    Text(alert.title)
                        .font(.headline.bold())
                        .foregroundStyle(AppTheme.text)
                }

                Spacer()

                Button(action: onDismiss) {
                    Image(systemName: "xmark")
                        .font(.caption.bold())
                        .foregroundStyle(AppTheme.muted)
                        .frame(width: 28, height: 28)
                        .background(AppTheme.background)
                        .clipShape(Circle())
                }
                .buttonStyle(.plain)
            }

            Divider()

            alertDetail("Location", alert.chargerOrSite, "ev.charger.fill")
            alertDetail("Detected", formattedTimestamp, "clock.fill")

            VStack(alignment: .leading, spacing: 5) {
                Text("REASON")
                    .font(.caption2.bold())
                    .foregroundStyle(AppTheme.muted)
                Text(alert.reason)
                    .font(.subheadline)
                    .foregroundStyle(AppTheme.text)
            }

            VStack(alignment: .leading, spacing: 5) {
                Text("RECOMMENDED ACTION")
                    .font(.caption2.bold())
                    .foregroundStyle(AppTheme.muted)
                Text(alert.recommendedAction)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(AppTheme.text)
            }
            .padding(11)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(severityColor.opacity(0.07))
            .clipShape(RoundedRectangle(cornerRadius: 11, style: .continuous))

            HStack {
                Button("Dismiss", action: onDismiss)
                    .buttonStyle(.bordered)
                Spacer()
                Button(action: onView) {
                    Label("View Security", systemImage: "arrow.right")
                }
                .buttonStyle(.borderedProminent)
                .tint(severityColor)
            }
        }
        .padding(17)
        .background(.ultraThickMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .stroke(severityColor.opacity(0.24), lineWidth: 1)
        }
        .shadow(color: Color.black.opacity(0.17), radius: 25, y: 10)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("\(alert.severity) alert: \(alert.title)")
    }

    private var formattedTimestamp: String {
        guard let date = ISO8601DateFormatter().date(from: alert.timestamp) else {
            return alert.timestamp
        }
        return date.formatted(date: .abbreviated, time: .shortened)
    }

    private func alertDetail(_ label: String, _ value: String, _ symbol: String) -> some View {
        HStack(spacing: 8) {
            Image(systemName: symbol)
                .foregroundStyle(severityColor)
                .frame(width: 18)
            Text(label)
                .font(.caption)
                .foregroundStyle(AppTheme.muted)
            Spacer()
            Text(value)
                .font(.caption.bold())
                .foregroundStyle(AppTheme.text)
                .lineLimit(1)
        }
    }
}
