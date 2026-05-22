// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "RamoniaMacro",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(
            name: "RamoniaMacro",
            path: "Sources/RamoniaMacro"
        )
    ]
)
