/// F154 (docs/sprints/F154.md § 0.1, § 0.5, § 0.8, § 5): what the model setup panel shows, as plain strings and
/// flags. Every string is fixed `AppText` or untrusted text through `AppText.sanitise` in a template; the key is
/// never shown (the field is a secure field the renderer owns). No number is shown: speed and success rate say
/// "not measured" until benchmarks exist (step 4).
public struct ModelSetupViewModel: Sendable, Equatable {
    public let title: String
    public let providerTitles: [String]
    public let selectedProvider: Int
    public let accessLine: String
    /// Pinned ids for a cloud provider (a pop-up); empty for a local one (a text field).
    public let modelChoices: [String]
    public let selectedModel: Int?
    public let modelField: String
    public let modelIsTyped: Bool
    public let address: String
    public let hostLabel: String?
    public let decisionsLine: String
    public let speechLine: String
    public let metricsLine: String
    public let keyFieldVisible: Bool
    public let keyLine: String?
    /// The secure field must be emptied (nothing typed, or the key was just saved).
    public let keyCleared: Bool
    public let saveEnabled: Bool
    public let reason: String?
    public let notice: String?
    public let confirmVisible: Bool
    public let confirmLine: String
    public let deleteEnabled: Bool
    public let tryAgainVisible: Bool

    public init(_ model: ModelSetupModel) {
        let provider = model.provider
        title = AppText.setupTitle
        providerTitles = ModelCatalog.providers.map {
            "\($0.title) — \($0.access == .apiKey ? AppText.accessAPIKey : AppText.accessLocal)"
        }
        selectedProvider = ModelCatalog.providers.firstIndex { $0.id == provider.id } ?? 0
        accessLine = provider.access == .apiKey ? AppText.accessAPIKey : AppText.accessLocal
        modelChoices = provider.models
        selectedModel = provider.models.firstIndex(of: model.model)
        modelField = provider.access == .local ? AppText.sanitise(model.model, max: 100) : ""
        modelIsTyped = provider.access == .local
        address = AppText.sanitise(model.address, max: SetupAddress.maxLength)
        if case .success(let choice) = model.choice { hostLabel = choice.hostLabel } else { hostLabel = nil }
        decisionsLine = AppText.decisionsLine
        speechLine = AppText.speechLine
        metricsLine = AppText.notMeasured
        keyFieldVisible = provider.access == .apiKey
        keyLine = Self.keyLine(model.presence)
        keyCleared = model.key.isEmpty
        let block = model.block
        saveEnabled = block == nil
        reason = block.flatMap(Self.reason)
        notice = model.notice.map(Self.notice)
        confirmVisible = model.confirming
        confirmLine = AppText.confirmReplace
        deleteEnabled =
            keyFieldVisible && model.presence != .missing && model.presence != .checking && !model.busy
        tryAgainVisible = model.snapshot.keyIssue == .denied
    }

    /// Every string the panel can show (tests scan them for numbers and keys).
    public var allText: [String] {
        [title, accessLine, modelField, address, decisionsLine, speechLine, metricsLine, confirmLine]
            + providerTitles + modelChoices + [hostLabel, keyLine, reason, notice].compactMap { $0 }
    }

    static func keyLine(_ presence: ModelSetupModel.Presence) -> String? {
        switch presence {
        case .notNeeded: AppText.keyNotNeeded
        case .checking: AppText.keyChecking
        case .present: AppText.keyPresent
        case .missing: AppText.keyMissing
        case .ambiguous: AppText.keyAmbiguous
        case .error: AppText.keyError
        }
    }

    static func reason(_ block: ModelSetupModel.Block) -> String? {
        switch block {
        case .busy, .checking: nil
        case .working: AppText.saveWhileWorking
        case .notAKey: AppText.notAKey
        case .needKey: AppText.needKey
        case .refusal(.unknownProvider): AppText.unknownProvider
        case .refusal(.modelNotOffered): AppText.modelNotOffered
        case .refusal(.modelInvalid): AppText.modelInvalid
        case .refusal(.address(let refusal)): AppText.addressRefused(refusal)
        }
    }

    static func notice(_ notice: ModelSetupModel.Notice) -> String {
        switch notice {
        case .saved: AppText.saved
        case .savedUnsynced: AppText.savedUnsynced
        case .savedRestartLater: AppText.savedRestartLater
        case .keySavedFileUnchanged: AppText.keySavedFileUnchanged
        case .keyNotSaved: AppText.keyNotSaved
        case .keyDeleted: AppText.keyDeleted
        case .write(.folderUnsafe): AppText.folderUnsafe
        case .write(.notOwned): AppText.fileNotOwned
        case .write(.notPlainFile): AppText.fileNotPlain
        case .write(.tooLarge): AppText.fileTooLarge
        case .write(.busy): AppText.writerBusy
        case .write(.failed): AppText.fileNotWritten
        }
    }
}
