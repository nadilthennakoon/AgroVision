import ballerina/email;
import ballerina/http;

configurable string backendBaseUrl = ?;
configurable string callbackKey = ?;
configurable string publicSignInUrl = ?;
configurable string sandboxRecipient = ?;
configurable string smtpHost = ?;
configurable string smtpUsername = ?;
configurable string smtpPassword = ?;
configurable int smtpPort = 465;
configurable boolean smtpImplicitTls = true;

listener http:Listener integrationListener = http:getDefaultListener();
final http:Client backend = check new (backendBaseUrl, {timeout: 8});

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
        http:Response permit = check backend->post("/api/v1/internal/workflow/email-authorization", event,
            headers = callbackHeaders());
        if permit.statusCode != 200 {
            return http:CONFLICT;
        }
        email:Security security = smtpImplicitTls ? email:SSL : email:START_TLS_ALWAYS;
        email:SmtpClient smtp = check new (smtpHost, smtpUsername, smtpPassword,
            port = smtpPort, security = security);
        email:Message notice = {
            to: [sandboxRecipient],
            subject: "AgroVision demo assignment",
            body: string `Synthetic case ${event.incident_id} has been assigned. Sign in at ${publicSignInUrl}`
        };
        check smtp->sendMessage(notice);
        return {status: "sent"};
    }
}
