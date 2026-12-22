# Incident triage and resolution on the voice desk
Policy ID: DESK-TRIAGE-2026. Owning team: Alder Quay Consulting, Employee Technology Services.
Effective 2026-07-01. Supersedes DESK-TRIAGE-2025 for calls on or after 2026-07-01, the start of the platform cutover.

## 1. Classify the contact
An incident is an interruption or degradation of something that worked before. A service request asks for a standard service, such as new access. A status follow-up concerns an existing ticket.

## 2. Establish scope and location
Ask how many people are affected and where the caller is working today. The caller's current location can differ from the office on the directory profile. Impact is shared when the caller and at least one other person at the same location see the same symptom. Count affected people including the caller.

## 3. Match a shared problem to an open incident
A report matches an open incident only when all of the following hold:
- The incident's component is one the caller's service depends on, directly or through other components, as recorded in the service catalog.
- The caller's current site is among the incident's affected sites.
- The incident describes the same symptom the caller reports.
- The incident was open at the time of the call: opened before the call and not yet resolved.
A similar service name does not establish a match. When a report matches, add it to the incident with the affected count. The incident's owning group is the next owner.

## 4. Shared impact with no matching incident
Open a new incident for the caller's service and site with the affected count. The owning group of the service is the next owner.

## 5. Isolated problems
For a problem that affects only the caller, use the current knowledge article for the service and symptom whose applicability conditions the caller's device meets. Check the device record for the device image. Do not give steps from an archived article or from an article whose conditions the device does not meet. Give one step at a time and ask the caller to test.
- When the caller confirms the original task works, record the resolution as a ticket resolved at first contact, assigned to the Service Desk group (GRP-DESK), with the article used.
- When the steps do not fix it, open an incident ticket assigned to the service's owning group with the article and the steps attempted.

## 6. Receipts
A write whose outcome is unknown, for example after a timeout, may already have been recorded. Look it up before trying again. Never create a second record for the same report.
