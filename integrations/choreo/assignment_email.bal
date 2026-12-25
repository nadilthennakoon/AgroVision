function assignmentText(string link, string reference) returns string {
    return string `AgroVision | Officer assignments

A new crop report is ready for your review.

Open the report to inspect the photo and the farmer's observations. You can ask a follow-up question or record your decision in AgroVision.

Review report: ${link}
Reference: ${reference}

Sign in with your assigned officer account to access the report.
AgroVision`;
}

function assignmentHtml(string link, string reference) returns string {
    return string `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>New crop report assigned to you</title>
</head>
<body style="margin:0;background:#f2f6f3;color:#19382b;font-family:Arial,sans-serif">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
    <tr><td align="center" style="padding:32px 16px">
      <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0"
        style="max-width:560px;background:#ffffff;border:1px solid #d9e5dc;border-radius:12px">
        <tr><td style="padding:24px 32px;background:#124732;color:#ffffff;font-size:22px;font-weight:bold">
          AgroVision
        </td></tr>
        <tr><td style="padding:32px">
          <p style="margin:0;font-size:14px;color:#416456">Officer assignments</p>
          <h1 style="margin:12px 0;font-size:25px;line-height:1.3">A new crop report is ready for your review</h1>
          <p style="font-size:16px;line-height:1.6;margin:0 0 24px">
            Open the report to inspect the photo and the farmer's observations. You can ask a
            follow-up question or record your decision in AgroVision.
          </p>
          <a href="${link}" style="display:inline-block;background:#14633f;color:#ffffff;
            font-weight:bold;text-decoration:none;border-radius:6px;padding:14px 22px">Review report</a>
          <p style="font-size:14px;line-height:1.5;color:#416456;margin:24px 0 0">
            Sign in with your assigned officer account to access the report.
          </p>
        </td></tr>
        <tr><td style="border-top:1px solid #d9e5dc;padding:20px 32px;color:#416456;font-size:13px;line-height:1.6">
          Report reference<br><span style="overflow-wrap:anywhere">${reference}</span>
          <p style="margin:12px 0 0">If the button doesn't open, copy this link into your browser:<br>
            <a href="${link}" style="color:#14633f;overflow-wrap:anywhere">${link}</a>
          </p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>`;
}
