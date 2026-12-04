"""Non-Xcode source contract checks for the integrated v21.4 SwiftUI navigation (updated for v21.5 wording and the
Decisions hub in Screens/DecisionSupportViews.swift).

These checks protect against reintroducing the global mode selector or losing the
module-specific entry points. They are NOT a substitute for an Xcode UI build.
"""
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / 'ios' / 'EVIntelligence' / 'EVIntelligence'
MOD = (SRC / 'Screens' / 'PlatformModules.swift').read_text()
COMP = (SRC / 'Screens' / 'PlatformComponents.swift').read_text()
OPS = (SRC / 'Screens' / 'OperationsViews.swift').read_text()
DEC = (SRC / 'Screens' / 'DecisionSupportViews.swift').read_text()
STORE = (SRC / 'PlatformStore.swift').read_text()
MODELS = (SRC / 'PlatformModels.swift').read_text()


def test_global_picker_removed():
    assert 'struct PlatModeBar' not in COMP
    assert 'ModeStatement()' not in COMP
    assert 'Picker("View", selection: $platform.mode)' not in COMP
    assert '$platform.mode' not in (MOD + COMP + OPS)


def test_recorded_and_replay_owned_by_activity():
    section = MOD.split('struct PlatformActivityView: View {')[1].split('private struct ReplayPanel: View {')[0]
    assert 'OpsActivityPanel(wide: wide)' in section
    assert 'Recorded charging history' in section
    assert 'Historical replay' in section
    assert 'ReplayPanel(wide: wide)' in section


def test_scenarios_owned_by_decisions():
    section = DEC.split('struct PlatformDecisionsView: View {')[1].split('struct OccupancyBar: View {')[0]
    assert 'What-if scenarios and comparisons' in section
    assert 'SimulationPanel(wide: wide)' in section
    assert 'New what-if scenario' in MOD
    assert 'Future Simulation' not in MOD + MODELS


def test_forecasting_keeps_per_charger_and_recorded_evaluation():
    section = MOD.split('struct PlatformForecastingView: View {')[1].split('private struct ForecastBody: View {')[0]
    assert 'Forecast scope' in section
    assert 'Recorded-data forecasts, per-charger analysis and backtesting' in section
    assert 'recordedCharger' in section
    assert 'refreshRecordedForecast' in STORE


def test_finance_stays_in_same_module():
    assert 'platform.mode = .historical' not in OPS
    assert 'DisclosureGroup(isExpanded: $platform.showHistoricalFinance)' in MOD
    assert 'Recorded payments and tariff scenarios' in MOD


def test_sustainability_and_alerts_show_historical_with_operations():
    assert 'Recorded energy and emissions' in MOD
    assert 'platform.historicalSustainability' in MOD
    assert 'Notices about the recorded data' in MOD
    assert 'platform.historicalAlerts' in MOD


def test_source_provenance_and_backend_mode_preserved():
    assert 'DataSourceButton()' in COMP
    assert 'OpsStatusPill(snapshot: liveSnapshot)' in COMP     # Home passes its own snapshot so the pill matches the page
    assert 'mode = .operations' in STORE
    assert 'PlatMode:' in MODELS


def test_v21_5_decision_support_is_connected_both_ways():
    assert 'case .decisions: PlatformDecisionsView()' in (SRC / 'RootView.swift').read_text()      # Decisions stays in the sidebar
    for module in ('activity', 'insights', 'forecasting', 'infrastructure', 'tariffs', 'finance', 'sustainability'):
        assert f'RecommendationsStrip(module: "{module}"' in (MOD + (SRC / 'Screens' / 'TariffViews.swift').read_text())
    assert 'RecommendationsStrip(module: "security"' in (SRC / 'Screens' / 'SecurityCenterView.swift').read_text()
    assert 'func openInDecisions' in STORE and 'decisionsReturnTab' in DEC and 'Back to' in DEC


def test_v21_5_tariff_fields_are_prefilled():
    t = (SRC / 'Screens' / 'TariffViews.swift').read_text()
    assert 'PlatTariffDraft.from(form: form)' in t
    assert 'Restore imported schedule' in t and 'FREE OF CHARGE' in t
    assert 'Use imported source tariff' not in MOD + t
