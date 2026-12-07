# Session prompts: capturing Blink mock data in the sync repo

These are the prompts used in the Claude Code session (2026-12-07) that added mock output support to the `blink-sync` skill.
Blink keeps a step's mock output behind an undocumented endpoint, so `mock pull` and `mock push` now store it in `draft/mock_outputs.json`. The design is under "Mock outputs" in [CLAUDE.md](../../CLAUDE.md).
The prompts are listed in order and quoted verbatim, typos included. Each is followed by a short note of what it led to.

## 1. Find the mock data API

> use chrome-devtools to connect to the only tab that is opened. There are some undocumented api end points that are useful, one of those is the ability to add mock data and enable it for an action. Idealy this data is stored within the sync repo along with the draft playbook

Connected to the open Blink editor tab and looked for the mock output calls.

## 2. Capture the UI calls

> I can add the mock data if you capture what I'm doing in the ui

> should see the calls now

Read the editor's network calls. The mock output endpoint is `POST .../playbooks/<pb>/<step>/mock_output` with `{state, output, action_name}`, and `GET .../<step>/mock_output/<action>/<state>` reads it back.

## 3. The three states

> There are three states, Failed, Completed, Time out

Valid states are `completed`, `failed` and `timeout`.

## 4. Pull existing mock data

> I want the mock data pulled from the existing playbooks if they exist.

Added `mock pull`. It reads the output of every step that has the mock enabled and saves it to `draft/mock_outputs.json` as `{step: {action: {state: output}}}`. Added `mock push` for the reverse direction.

## 5. Full pull on a new branch

> create a new branch and then do a full pull

Created `sync/initial-pull-with-mocks` and ran the full pull with the mock data.

## 6. Pull Hello World

> /blink-sync pull playbook named Hello World

Sent three times. The first pull committed draft v7 to v10, the second reported up to date, and the third committed v10 as an in-place update.

## 7. Push the mock to the draft

> /blink-sync push mock data from plabook hello-world to current draft

Set the S4 `completed` mock to "Testing".

> It added it but didn't save it

> I already saved it manually

The push only sets the output value, and the draft needs a save in the editor to become a version. Pulled the manual save as draft v11.

## 8. Push and save

> /blink-sync push mock data from plabook hello-world to current draft and save

> yes

Captured the editor's save call (`POST .../versions/<id>/save`) and added `mock push --save`. Blink rejects a manual version with no name, so it used a default name. This was later removed (see 12).

## 9. The Apply button

> there is an apply button when opening the mock data configuration panel, until that is done the value of the data doesn't show up in the action outputs. This is what the screen looks like. I can click the button so you can capture the apply call

> I clicked apply it now shows up in the output of the action and there was also a save event that occured

The DevTools log had stopped recording Blink calls, so the request was not captured. Apply produced a draft v14 autosave with an identical YAML.

## 10. The Apply request

> When clicking apply there is a mock_output endpoint used to save it.

> done

A second capture attempt, using a fetch and XHR hook, also caught nothing.

> This was the payload for the POST request {"state": "completed", "output": "Changed", "action_name": "core.pythonV2"}

The same endpoint and body shape that `mock push` already sends. `mock pull` then read the new value back.

## 11. Push without refreshing

> I remove the mock data, it's cleared out now but mock data is still enabled try to push it again, don't refresh the page, let me see how it looks

Pushed the file's value again without saving.

## 12. Remove --save

> Ok I think it's ok, if I click apply the value shows in the output of the action but if i run the action it alwo shows up. If mock push and mock push --save do the same thing then let's remove the new --save feature

Reverted the `--save` commit in `c3fae3e`.

## 13. Commit

> commit the changes

Committed the updated S4 mock value in `426013b`.

## 14. This file

> create a new document in docs/session-prompts and add all of the prompts from this session

> use a similar format for the name and structure of the other files in docs/session-prompts

Created this file, named and laid out like the other session prompt files.
