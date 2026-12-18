/// F154 (docs/sprints/F154.md § 5): every model-setup string. No line holds a number (step 4: "not measured"
/// instead of any benchmark), a key, or untrusted text except through `sanitise` inside a fixed template.
extension AppText {
    // Menu.
    public static let modelSetup = "Model setup…"
    public static let modelNotSetUp = "Model: not set up — open Model setup…"
    public static let waitingForKeychain = "Waiting for the keychain…"
    public static let tryKeychainAgain = "Try the keychain again"
    public static let keychainDenied = "Keychain access was denied."
    public static let keychainLocked = "Your keychain is locked."
    public static let keyAmbiguousMenu = "More than one key is saved for this model's provider."
    public static let keyInvalidMenu = "The saved key doesn't look like an API key."

    public static func modelSaved(_ provider: String, _ model: String, customHost: String?) -> String {
        let base = "Model: \(sanitise(provider)) · \(sanitise(model))"
        return customHost.map { base + " · " + Self.customHost($0) } ?? base
    }

    public static func modelFromFile(_ provider: String, customHost: Bool) -> String {
        "Model: \(sanitise(provider)) (from your routing file)" + (customHost ? " · custom host" : "")
    }

    // Labels.
    public static func customHost(_ host: String) -> String { "custom host: \(sanitise(host, max: 253))" }
    public static func runsHere(_ host: String) -> String { "runs on this Mac (\(sanitise(host, max: 253)))" }
    public static let accessAPIKey = "API key"
    public static let accessLocal = "Runs locally"
    public static let decisionsLine = "Decisions: offline checks on this Mac"
    public static let speechLine = "Speech: on this Mac"
    public static let notMeasured = "Speed: not measured · Success rate: not measured"

    // Panel.
    public static let setupTitle = "Model setup"
    public static let providerLabel = "Provider"
    public static let modelLabel = "Model"
    public static let addressLabel = "Use another address (optional)"
    public static let keyLabel = "API key"
    public static let keyChecking = "Checking…"
    public static let keyPresent = "A key is saved (hidden). Paste a new one to replace it."
    public static let keyMissing = "No key is saved for this provider yet."
    public static let keyAmbiguous =
        "More than one key is saved for this provider. Paste the key to replace them."
    public static let keyError = "The keychain couldn't be checked."
    public static let keyNotNeeded = "No key needed: this model runs on a server you run."
    public static let save = "Save"
    public static let deleteKey = "Delete key"
    public static let tryAgain = "Try again"
    public static let replace = "Replace"
    public static let close = "Close"
    public static let confirmReplace =
        "Replace your current routing file? Any [decisions] or [stt] settings in it will be reset."

    // Reasons Save is off.
    public static let saveWhileWorking = "Stop the current task before changing the model."
    public static let notAKey = "That doesn't look like an API key."
    public static let needKey = "Paste an API key for this provider."
    public static let modelNotOffered = "Choose one of the listed models."
    public static let modelInvalid =
        "Type the model's name as your server lists it (letters, digits, . _ : / -)."
    public static let unknownProvider = "Choose a provider."

    public static func addressRefused(_ refusal: AddressRefusal) -> String {
        switch refusal {
        case .tooLong: "That address is too long."
        case .badCharacter: "That address has a character that isn't allowed (quotes, spaces or brackets)."
        case .percent: "Type the address without %-escapes."
        case .scheme: "The address must start with https:// (or http:// for this Mac)."
        case .host: "That address has no valid host."
        case .trailingDot: "Remove the dot at the end of the address."
        case .ipv6: "Use localhost for this Mac."
        case .port: "That port isn't valid."
        case .credentials: "Leave the user name and password out of the address."
        case .queryOrFragment: "Leave ? and # parts out of the address."
        case .httpRemote: "Use https:// for a server that isn't this Mac."
        }
    }

    // Notices after an action.
    public static let saved = "Saved. The agent restarts with this model."
    public static let savedUnsynced = "Saved, but the disk didn't confirm it."
    public static let savedRestartLater = "Saved. The agent switches models when the current task ends."
    public static let keySavedFileUnchanged = "Key saved; routing file unchanged."
    public static let keyNotSaved = "The key couldn't be saved in your Keychain. It's still in the field."
    public static let keyDeleted = "The key was deleted from your Keychain."
    public static let fileNotWritten = "The routing file couldn't be written. Nothing changed."
    public static let folderUnsafe = "The settings folder isn't safe to write (owner or permissions)."
    public static let fileNotOwned =
        "Your routing file isn't owned only by you, so it wasn't replaced. Check ~/Library/Application Support/handcuffs/routing.toml."
    public static let fileNotPlain = "Your routing file isn't a plain file, so it wasn't replaced."
    public static let fileTooLarge = "Your routing file is too large to replace safely."
    public static let writerBusy = "Another handcuffs is saving its setup. Try again."

    /// Every fixed setup line (the no-numbers test reads them all).
    public static let setupLines: [String] =
        [
            modelSetup, modelNotSetUp, waitingForKeychain, tryKeychainAgain, keychainDenied, keychainLocked,
            keyAmbiguousMenu, keyInvalidMenu, accessAPIKey, accessLocal, decisionsLine, speechLine,
            notMeasured,
            setupTitle, providerLabel, modelLabel, addressLabel, keyLabel, keyChecking, keyPresent,
            keyMissing,
            keyAmbiguous, keyError, keyNotNeeded, save, deleteKey, tryAgain, replace, close, confirmReplace,
            saveWhileWorking, notAKey, needKey, modelNotOffered, modelInvalid, unknownProvider, saved,
            savedUnsynced, savedRestartLater, keySavedFileUnchanged, keyNotSaved, keyDeleted, fileNotWritten,
            folderUnsafe, fileNotOwned, fileNotPlain,
            fileTooLarge, writerBusy,
        ]
        + [
            AddressRefusal.tooLong, .badCharacter, .percent, .scheme, .host, .trailingDot, .ipv6, .port,
            .credentials, .queryOrFragment, .httpRemote,
        ].map(addressRefused)
}
