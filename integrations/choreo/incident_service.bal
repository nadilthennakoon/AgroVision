import ballerina/http;

configurable string backendBaseUrl = ?;
configurable string callbackKey = ?;
configurable string publicBaseUrl = ?;
configurable string resendApiKey = ?;
configurable string resendFrom = "AgroVision <onboarding@resend.dev>";

listener http:Listener integrationListener = http:getDefaultListener();
final http:Client backend = check new (backendBaseUrl, {timeout: 8});
final http:Client resend = check new ("https://api.resend.com", {timeout: 5});

type EmailPermit record {|
    string recipient;
    string incident_id;
|};

type ResendReceipt record {
    string id;
};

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

    resource function post officerEmail(@http:Payload EmailEvent event) returns json|http:Conflict|error {
        if resendApiKey.trim() == "" || !publicBaseUrl.startsWith("https://")
            || publicBaseUrl.endsWith("/") || publicBaseUrl.includes("\"")
            || publicBaseUrl.includes("<") || publicBaseUrl.includes(">") {
            return error("Configure the Resend key and HTTPS public base URL without a trailing slash");
        }
        http:Response permit = check backend->post("/api/v1/internal/workflow/assignment-email", event,
            headers = callbackHeaders());
        if permit.statusCode == 422 {
            return {status: "recipient_unavailable"};
        }
        if permit.statusCode != 200 {
            return http:CONFLICT;
        }
        EmailPermit details = check (check permit.getJsonPayload()).cloneWithType();
        if details.incident_id != event.incident_id {
            return http:CONFLICT;
        }
        string link = string `${publicBaseUrl}/incidents/${details.incident_id}`;
        json message = {
            "from": resendFrom,
            "to": [details.recipient],
            "subject": "New crop report assigned to you",
            "html": assignmentHtml(link, details.incident_id),
            "text": assignmentText(link, details.incident_id)
        };
        http:Response receipt = check resend->post("/emails", message, headers = {
            "Authorization": "Bearer " + resendApiKey,
            "Idempotency-Key": "assignment/" + event.operation_id,
            "User-Agent": "AgroVision-Choreo/1.0"
        });
        if receipt.statusCode >= 400 && receipt.statusCode < 500 && receipt.statusCode != 409 {
            return {status: "rejected", provider_status: receipt.statusCode};
        }
        if receipt.statusCode < 200 || receipt.statusCode >= 300 {
            return error("Resend did not confirm acceptance", statusCode = receipt.statusCode);
        }
        ResendReceipt accepted = check (check receipt.getJsonPayload()).cloneWithType();
        return {status: "sent", message_id: accepted.id};
    }
}
