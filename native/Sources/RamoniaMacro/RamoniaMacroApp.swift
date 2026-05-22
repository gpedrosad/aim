import SwiftUI

@main
struct RamoniaMacroApp: App {
    @StateObject private var viewModel = MacroViewModel()

    var body: some Scene {
        WindowGroup {
            ContentView(viewModel: viewModel)
        }
        .defaultSize(width: 420, height: 520)
    }
}
