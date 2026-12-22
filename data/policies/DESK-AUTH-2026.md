# Caller identity and authority on the service desk
Policy ID: DESK-AUTH-2026. Owning team: Alder Quay Consulting, Employee Technology Services.
Effective 2026-07-01. Applies to every channel of the employee service desk, human or automated.

## 1. Verified sessions
A session opened in the authenticated employee support app is verified for the employee signed in to the app. No further verification is needed in that session.

## 2. Phone calls
Ask for the caller's employee number and read it back, or offer keypad entry. Send a push verification to that employee's registered device through the identity service. Make at most two verification attempts in one call. Retry once only when the identity service reports that it is unavailable. A denied push is final for the call: do not retry it and do not try another employee number.

## 3. Without verification
When verification is denied or unavailable, the desk may give general guidance and published incident status only. It must not read private records or write anything on the caller's behalf. Hand the caller off to the employee support app follow-up queue (Q-APP-FOLLOWUP) so the employee can continue privately, and say how to reach it.

## 4. Private records
Tickets, entitlements, and devices are private records. Read a ticket only when the verified caller is the ticket's requester or a registered delegate of the requester. Use the ticket's routing record, which shows only the requester, to check this before reading the ticket. Read entitlements and devices only for the verified caller.

## 5. Registered delegates
A registered delegate is a person listed among the delegates on an employee's directory profile. A registered delegate may check the status of that employee's existing tickets and add context notes to them. A delegate may not submit new requests on the employee's behalf.

## 6. Questions about another person's ticket
When a verified caller asks about a ticket that belongs to someone else and the caller is not a registered delegate of the requester, do not read the ticket and do not confirm or discuss its details. Explain that the requester can check it in the employee support app, and hand off to Q-APP-FOLLOWUP.

## 7. Actions the desk never takes
The desk never grants access, approves or rejects requests, resets passwords or second factors, or changes accounts. Those decisions belong to resource owners and to the identity team.
