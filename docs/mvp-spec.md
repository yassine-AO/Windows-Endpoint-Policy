# MVP functional specification

## Goal and scope

Demonstrate application launch policy monitoring for one company on one authorized Windows test PC. The only activity type in the MVP is `application_launch`. Use a new Notepad (`notepad.exe`) process as the harmless test action. Browser activity, other Windows activity, and multiple companies are outside this first demo.

## Admin workflow

1. View recorded application launches from the test PC, including launches that matched no rule.
2. Create a rule for `application_launch` where `application_id` is `notepad.exe`, scoped to the test device, with an effective date.
3. Preview the proposed rule over a selected historical range. See matching past events as preview results, or `insufficient data` when the required activity was not collected or retained.
4. Publish the rule. For later matching launches, inspect a live alert linked to the original event and the exact published rule version.

## Employee workflow

1. See what application launch activity the system collects on the employee's device.
2. View only their own activity and alerts.
3. Ask why an alert was raised and receive an explanation grounded in the event and rule version, with a next step.

## Concrete demo scenario

1. Start the collector on the test PC and launch Notepad once. Confirm that the backend stores the event with no alert while no matching rule is active.
2. As an admin, create the Notepad rule and preview it against that earlier launch. Confirm the result is labeled a historical match, not a live alert.
3. Publish the rule and launch a fresh Notepad process. Confirm that a new event and live alert appear, with the device, time, application, and rule version.
4. As the employee, open the personal alert and ask the employee assistant why it was raised. As the admin, ask the admin assistant which device matched and when. Confirm that both answers cite authorized stored evidence.

## Step 1 acceptance

The workflows, test application, test device, expected preview result, expected live alert, and assistant questions above define the demo. Step 2 validates that the Windows collector can actually produce the required application identity, device ID, and timestamp before the event contract is finalized.
