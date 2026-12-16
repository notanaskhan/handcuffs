// swift-tools-version: 6.1
// handcuffs client (plan.md section 2.2). Targets are added with their features.
import PackageDescription

let package = Package(
    name: "handcuffs",
    platforms: [.macOS("26.0")],
    targets: [
        .target(name: "HCProtocol"),
        .testTarget(name: "HCProtocolTests", dependencies: ["HCProtocol"]),
    ]
)
