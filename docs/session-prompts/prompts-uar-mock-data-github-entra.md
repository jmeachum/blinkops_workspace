# Session prompts: UAR mock data for AWS, GitHub and Entra ID

This session built one mock-data file for the UAR workflow, [uar_mock_data.json](../../workspaces/joshua-meachum-gmail-com/playbooks/uar-workflow-updated/draft/uar_mock_data.json), with the keys `aws`, `github` and `entra`. The AWS block is the user's pasted data. The GitHub and Entra ID blocks were generated from the GitHub REST and Microsoft Graph OpenAPI specs. Salesforce was dropped because its docs returned HTTP 403, and Entra ID replaced it. The approved plan is in [uar-mock-data-aws-github-entra.md](../plans/uar-mock-data-aws-github-entra.md).
These are the prompts used in the Claude Code session (2026-12-10). They are listed in order and quoted verbatim, typos included. Answers to Claude's questions are included under the step they belong to.

Keywords: uar, mock-data, aws, github, entra-id, openapi, overprivileged, user-access-review

## 1. Ask for GitHub and Salesforce mocks next to the AWS data

> I've been given a set of permissions as a set of data to use for a user access review workflow. This one is aws, I need one that mocks github organizations and another for Salesforce. The output should be { "aws: {data posted velow}, "github": {generated data}, "salesforce":{generated data}}" The data shapes for the generated data should represent real openapi schemas of the api endpoints. if you cannot reach the api documentation say so and I can fix access and you can try again.

The AWS data was missing from the message. Claude found the GitHub OpenAPI spec reachable and the Salesforce docs not, then asked how to proceed. The user chose "I'll fix access" for Salesforce and "I'll paste it again" for the AWS data.

## 2. The AWS data

> <pasted AWS data: organization, user emma.wilson, iamPermissions, identityCenterAssignments, metadata; not repeated here>

Pasting had split some words and IDs across lines, and these were rejoined in the file. Salesforce docs now connected but returned 403. Asked again, the user answered "instead of salseforce, use EntraID". Claude confirmed the GitHub and Microsoft Graph specs were reachable and the plan was approved.

Claude then wrote `uar_mock_data.json` and validated the GitHub and Graph payloads against the official schemas.

### Answers to clarifying questions

| Question | Answer |
|---|---|
| How should I handle Salesforce? | I'll fix access |
| How do I get the AWS data? | I'll paste it again |
| Salesforce docs now return 403, how to proceed? | instead of salseforce, use EntraID |

## 3. Match the AWS shape and add findings

> I need the shape of the data closer to the original aws-mock data and give some findings the UAR should find, can use a similar overPrivileged true/false field.

Reshaped `github` and `entra` to the AWS layout (`user`, permission sections, `overPrivileged` and `reason`, `metadata`) using field names from the real schemas. Eight over-privileged findings are in the file, two from AWS, three from GitHub and three from Entra ID. One Entra finding, the GitHub Organization Owner app role, explains the GitHub org admin finding.

## 4. This file

> /capture-session-prompts and commit

Created this file, then committed it with the mock data and the plan on a new `feature/uar-workflow-updated` branch.
