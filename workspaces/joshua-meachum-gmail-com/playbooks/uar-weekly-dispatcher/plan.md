# UAR Weekly Dispatcher
Status: approved
Workspace: joshua-meachum-gmail-com   Branch: draft only

Part of the User Access Review design in
[../uar-workflow-updated/plan.md](../uar-workflow-updated/plan.md) (one plan for both playbooks).

Runs weekly (schedule set in the Blink UI at publish). Each run:
1. `campaign_key` = input override, else the current quarter (`2026-Q4`).
2. S1 collects access data (mocked with `uar-workflow-updated/draft/uar_mock_data.json` until collectors exist).
3. `uar_dispatcher.refresh` builds records for the five UAR tables; bulk Create or Update in batches of 1,000.
   Decisions are never sent, so recorded answers survive.
4. Get Records: review keys with open items (`final_decision = Pending`) and this campaign's review rows.
5. `uar_dispatcher.select` drops reviews whose form is still waiting; each remaining review starts
   "UAR Workflow - Updated" as an async subflow (inputs `campaign_key`, `identity_key`).
