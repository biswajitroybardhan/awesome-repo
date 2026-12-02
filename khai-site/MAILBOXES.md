# Mailbox runbook — NOT YET PROVISIONED OR MONITORED

The site links to `biswajjitroybardhan@gmail.com` only. The address exists as a public contact,
but **monitoring is not confirmed**. The site says so explicitly:

- `privacy.html` §10: "Mailbox monitoring is unconfirmed, so no response time is promised."
- `security.html` §11: "Mailbox monitoring is unconfirmed, so no response time is promised;
  until monitoring is established, treat this as a disclosure process to establish, not a live SLA."
- `index.html` FAQ lists a monitored privacy mailbox as a remaining pre-release gate.

Do not change those sentences until the checklist below is genuinely complete.

## 1. Provision

- [ ] Confirm `biswajjitroybardhan@gmail.com` is the intended public contact (double "j" after "biswaj").
- [ ] Enable MFA on the account.
- [ ] Forward or delegate access to at least two named humans, not to a single person.
- [ ] Record the named owners and their backup in the release ticket.
- [ ] Add a delivery test from an external address and confirm receipt.

## 2. Monitor

- [ ] Check the mailbox at least once per working day.
- [ ] Keep an acknowledgement log with received timestamp, ticket ID and owner.
- [ ] Acknowledge a privacy request within the period stated in `privacy.html`.
- [ ] Acknowledge a security report within the period stated in `security.html`.
- [ ] Define escalation for a report that mentions participant data or a key leak.
- [ ] Test the escalation path with a harmless drill before launch.

A shared calendar reminder or a ticketing rule is acceptable; an unread inbox is not.

## 3. Acknowledgement templates

Privacy:

```text
Received. We have logged your request and will respond with the next steps
within the period stated in the privacy notice. Please do not send clinical
details or other people's data by email.
```

Security:

```text
Thank you for the report. We have recorded it and will investigate.
Please do not include participant data. We will follow up with findings
and a remediation timeline.
```

## 4. Public claim rule

Only after sections 1 and 2 are complete and evidenced may the unconfirmed-monitoring wording
be removed from `privacy.html`, `security.html` and `index.html`. Until then the honest position
is "process to establish", which is what the site currently says.
