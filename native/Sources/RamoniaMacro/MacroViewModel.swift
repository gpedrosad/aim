import Combine
import Foundation

@MainActor
final class MacroViewModel: ObservableObject {
    @Published var isActive = false
    @Published var pressCount = 0
    @Published var selectedKey: GameKey = .f1
    @Published var intervalMs = 1000

    private var timer: Timer?

    var statusText: String {
        isActive ? "Estado: ACTIVO" : "Estado: PAUSADO"
    }

    var hasAccessibilityAccess: Bool {
        KeySimulator.isTrusted
    }

    func requestAccessibilityAccess() {
        KeySimulator.requestAccess()
    }

    func start() {
        guard !isActive else { return }

        let clampedInterval = max(intervalMs, 50)
        intervalMs = clampedInterval

        isActive = true
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: Double(clampedInterval) / 1000.0, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.fireKey()
            }
        }
        if let timer {
            RunLoop.main.add(timer, forMode: .common)
        }
    }

    func stop() {
        isActive = false
        timer?.invalidate()
        timer = nil
    }

    private func fireKey() {
        KeySimulator.press(selectedKey)
        pressCount += 1
    }
}
