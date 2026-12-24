import ballerina/email;
import ballerina/http;

configurable string backendBaseUrl = ?;
configurable string callbackKey = ?;
configurable string publicSignInUrl = ?;
configurable string sandboxRecipient = ?;
configurable string smtpHost = "";
configurable string smtpUsername = "";
configurable string smtpPassword = "";
configurable int smtpPort = 465;
configurable boolean smtpImplicitTls = true;
configurable int mailtrapSandboxId = 0;
configurable string mailtrapApiToken = "";

listener http:Listener integrationListener = http:getDefaultListener();
final http:Client backend = check new (backendBaseUrl, {timeout: 8});
final http:Client mailtrapSandbox = check new ("https://sandbox.api.mailtrap.io", {timeout: 5});
const string ASSIGNMENT_SUBJECT = "AgroVision demo assignment";

type AssignmentEvent record {|
    string operation_id;
    string incident_id;
    string[] candidates;
|};

type EmailEvent record {|
    string operation_id;
    string incident_id;
    string lease_token;
|};

function callbackHeaders() returns map<string> {
    return {"Authorization": "Bearer " + callbackKey};
}

function sendMailtrapSandbox(string body) returns error? {
    json notice = {
        "from": {"email": "agrovision@example.com", "name": "AgroVision"},
        "to": [{"email": sandboxRecipient}],
        "subject": ASSIGNMENT_SUBJECT,
        "text": body
    };
    http:Response receipt = check mailtrapSandbox->post(string `/api/send/${mailtrapSandboxId}`,
        notice, headers = {
            "Authorization": "Bearer " + mailtrapApiToken,
            "User-Agent": "AgroVision-Choreo/0.1"
        });
    if receipt.statusCode < 200 || receipt.statusCode >= 300 {
        return error("Mailtrap Sandbox rejected the email", statusCode = receipt.statusCode);
    }
    json result = check receipt.getJsonPayload();
    if !(result is map<json>) || result["success"] != true {
        return error("Mailtrap Sandbox did not confirm the email");
    }
}

function sendSandboxSmtp(string body) returns error? {
    email:Security security = smtpImplicitTls ? email:SSL : email:START_TLS_ALWAYS;
    email:SmtpClient smtp = check new (smtpHost, smtpUsername, smtpPassword,
        port = smtpPort, security = security);
    check smtp->sendMessage({to: [sandboxRecipient], subject: ASSIGNMENT_SUBJECT, body});
}

service /agrovision on integrationListener {
    resource function post assignments(@http:Payload AssignmentEvent event) returns json|http:Conflict|error {
        if event.candidates.length() == 0 {
            return http:CONFLICT;
        }
        json assignment = {
            operation_id: event.operation_id,
            incident_id: event.incident_id,
            officer_id: event.candidates[0]
        };
        http:Response receipt = check backend->post("/api/v1/internal/workflow/assignment", assignment,
            headers = callbackHeaders());
        if receipt.statusCode != 200 {
            return http:CONFLICT;
        }
        return {status: "assigned"};
    }

    resource function post assignmentEmail(@http:Payload EmailEvent event) returns json|http:Conflict|error {
        boolean useMailtrapApi = mailtrapSandboxId != 0 || mailtrapApiToken != "";
        if useMailtrapApi && (mailtrapSandboxId < 1 || mailtrapApiToken == "") {
            return error("Set both mailtrapSandboxId and mailtrapApiToken");
        }
        if !useMailtrapApi && (smtpHost == "" || smtpUsername == "" || smtpPassword == "") {
            return error("Configure sandbox SMTP or the Mailtrap Sandbox API");
        }
        http:Response permit = check backend->post("/api/v1/internal/workflow/email-authorization", event,
            headers = callbackHeaders());
        if permit.statusCode != 200 {
            return http:CONFLICT;
        }
        string body = string `Synthetic case ${event.incident_id} has been assigned. Sign in at ${publicSignInUrl}`;
        if useMailtrapApi {
            check sendMailtrapSandbox(body);
        } else {
            check sendSandboxSmtp(body);
        }
        return {status: "sent"};
    }
}
