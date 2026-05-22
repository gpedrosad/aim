import ApplicationServices
import Foundation

enum GameKey: String, CaseIterable, Identifiable {
    case f1, f2, f3, f4, f5, f6, f7, f8, f9, f10, f11, f12
    case k1 = "1", k2 = "2", k3 = "3", k4 = "4", k5 = "5", k6 = "6", k7 = "7", k8 = "8", k9 = "9"
    case space, tab, enter

    var id: String { rawValue }

    var label: String { rawValue.uppercased() }

    var keyCode: CGKeyCode {
        switch self {
        case .f1: return 122
        case .f2: return 120
        case .f3: return 99
        case .f4: return 118
        case .f5: return 96
        case .f6: return 97
        case .f7: return 98
        case .f8: return 100
        case .f9: return 101
        case .f10: return 109
        case .f11: return 103
        case .f12: return 111
        case .k1: return 18
        case .k2: return 19
        case .k3: return 20
        case .k4: return 21
        case .k5: return 23
        case .k6: return 22
        case .k7: return 26
        case .k8: return 28
        case .k9: return 25
        case .space: return 49
        case .tab: return 48
        case .enter: return 36
        }
    }
}

enum KeySimulator {
    static func press(_ key: GameKey) {
        let source = CGEventSource(stateID: .combinedSessionState)
        let keyDown = CGEvent(keyboardEventSource: source, virtualKey: key.keyCode, keyDown: true)
        let keyUp = CGEvent(keyboardEventSource: source, virtualKey: key.keyCode, keyDown: false)
        keyDown?.post(tap: .cghidEventTap)
        keyUp?.post(tap: .cghidEventTap)
    }

    static var isTrusted: Bool {
        AXIsProcessTrusted()
    }

    static func requestAccess() {
        let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
        AXIsProcessTrustedWithOptions(options)
    }
}
