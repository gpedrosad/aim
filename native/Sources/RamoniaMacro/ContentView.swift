import SwiftUI

struct ContentView: View {
    @ObservedObject var viewModel: MacroViewModel

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Ramonia Macro")
                .font(.title.bold())

            Text(viewModel.statusText)
                .font(.headline)
                .foregroundStyle(viewModel.isActive ? .green : .secondary)
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(
                    RoundedRectangle(cornerRadius: 999)
                        .fill(viewModel.isActive ? Color.green.opacity(0.15) : Color.secondary.opacity(0.12))
                )

            if !viewModel.hasAccessibilityAccess {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Falta permiso de Accesibilidad")
                        .font(.subheadline.bold())
                        .foregroundStyle(.orange)
                    Text("Sin este permiso el macro no puede pulsar teclas en el juego.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Button("Abrir ajustes de Accesibilidad") {
                        viewModel.requestAccessibilityAccess()
                    }
                    .controlSize(.small)
                }
                .padding(12)
                .background(RoundedRectangle(cornerRadius: 10).fill(Color.orange.opacity(0.12)))
            }

            VStack(alignment: .leading, spacing: 8) {
                Text("Tecla del juego")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                Picker("Tecla", selection: $viewModel.selectedKey) {
                    ForEach(GameKey.allCases) { key in
                        Text(key.label).tag(key)
                    }
                }
                .pickerStyle(.menu)
                .disabled(viewModel.isActive)
            }

            VStack(alignment: .leading, spacing: 8) {
                Text("Intervalo (ms)")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                TextField("Intervalo", value: $viewModel.intervalMs, format: .number)
                    .textFieldStyle(.roundedBorder)
                    .disabled(viewModel.isActive)
            }

            HStack(spacing: 12) {
                Button("Iniciar") {
                    viewModel.start()
                }
                .keyboardShortcut(.defaultAction)
                .disabled(viewModel.isActive)

                Button("Detener") {
                    viewModel.stop()
                }
                .disabled(!viewModel.isActive)
            }
            .controlSize(.large)

            Text("Pulsaciones: \(viewModel.pressCount)")
                .font(.body)

            Divider()

            VStack(alignment: .leading, spacing: 6) {
                Text("1. Abre Ramonia y entra al juego.")
                Text("2. Enfoca la ventana del juego.")
                Text("3. Pulsa Iniciar aqui.")
            }
            .font(.caption)
            .foregroundStyle(.secondary)

            Spacer(minLength: 0)
        }
        .padding(20)
        .frame(minWidth: 380, minHeight: 480)
    }
}
