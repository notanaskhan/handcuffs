import HCClient

// The brain spawns this with the token on an inherited pipe named by HC_SESSION_TOKEN_FD (ADR 0003,
// ADR 0004). ClientApp.main reads it before anything else runs, then serves observe requests (F029).
ClientApp.main()
