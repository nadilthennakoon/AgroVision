// Choreo can retain obsolete entries in its generated Config.toml after an upgrade.
// Accept only the seven keys observed in Development, with their original types.
// Remove this file once the runtime configuration has been purged.
configurable int mailtrapSandboxId = 0;
configurable string publicSignInUrl = "";
configurable string sandboxRecipient = "";
configurable string smtpHost = "";
configurable boolean smtpImplicitTls = false;
configurable int smtpPort = 0;
configurable string smtpUsername = "";
