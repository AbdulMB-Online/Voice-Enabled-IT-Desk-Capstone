# Voice IT Service Desk

The words we use for a call to Alder Quay's IT service desk, so that code, tickets and discussion mean the same thing.

## Language

**Employee number**:
What a caller says or keys in to say who they are, such as `E38763`.
_Avoid_: employee ID, staff number

**Employee ID**:
The service's own key for an employee's record, such as `EMP-1002`. A caller doesn't know it, and it is not the **Employee number**.
_Avoid_: employee number, user ID

**Need**:
One thing a caller wants from a call. A call can raise more than one, but reports a single outcome.
_Avoid_: intent, request, issue

**Heard detail**:
A detail taken from speech that the caller has not yet agreed to.
_Avoid_: unverified value

**Confirmed detail**:
A detail the caller has agreed to after it was read back.
_Avoid_: verified value, since verification is about who the caller is

**Incident signal**:
One call's report of a problem, kept so that calls about the same problem can be compared. It only advises.
_Avoid_: alert, incident report

**Write journal**:
The desk's own record of each write it was about to make and what became of it.
_Avoid_: audit log, which is the service's

**Suspected secret**:
Something a caller said that may be a password or a code. It is never spoken, written or passed to a model.
_Avoid_: redacted text, which is what is left after it is removed

**Read-back**:
Saying a **Heard detail** to the caller so they can agree to it or correct it.
_Avoid_: confirmation, which is the caller's answer
