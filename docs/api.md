# Addresses of the server (API)

Made by `scripts/make_reference.py` from the running app. The full description, with every field, is at `/openapi.json` of a server.

394 operations in 62 parts.

- **Signing in:** the browser gets a cookie after the sign-in. A program sends `Authorization: Bearer <token>`. Sensors send `X-Connector-Key`.
- **Institution:** `{target_tenant_id}` is the id of the institution. Somebody else's gives `403`.
- **Answers:** JSON. A refusal has a `detail` in plain words. `400` wrong input, `401` not signed in, `403` not allowed, `404` not there, `409` something changed meanwhile, `422` a field is wrong, `429` too many requests.
- **Saving:** a request that ends with 400 or more has changed nothing.

## Analytics

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/analytics/right-sizing` | Get Right Sizing |
| `POST` | `/api/v1/analytics/space-hoarding` | Run Hoarding |

## Assets

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/assets` | Add Asset |
| `POST` | `/api/v1/assets/runtime-tick` | Trigger Runtime Tick |
| `DELETE` | `/api/v1/assets/{asset_id}` | Delete Asset |
| `POST` | `/api/v1/assets/{asset_id}/serviced` | Asset Serviced |

## Attendance

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/attendance/{target_tenant_id}/alerts` | The line at the top of the page: courses in which a student is short, or questions of students that wait for a teacher. |
| `GET` | `/api/v1/attendance/{target_tenant_id}/classes/{event_id}` | Show Class |
| `PUT` | `/api/v1/attendance/{target_tenant_id}/classes/{event_id}` | Take Attendance |
| `GET` | `/api/v1/attendance/{target_tenant_id}/classes/{event_id}/code` | Code Of This Moment |
| `PUT` | `/api/v1/attendance/{target_tenant_id}/classes/{event_id}/code` | Show Or Hide The Code |
| `GET` | `/api/v1/attendance/{target_tenant_id}/compare` | Compare |
| `GET` | `/api/v1/attendance/{target_tenant_id}/compare.csv` | Compare File |
| `DELETE` | `/api/v1/attendance/{target_tenant_id}/everything` | Delete Everything |
| `GET` | `/api/v1/attendance/{target_tenant_id}/exam-needs` | Who needs more time or a step-free room in exams. |
| `PUT` | `/api/v1/attendance/{target_tenant_id}/exam-needs` | Change Exam Need |
| `GET` | `/api/v1/attendance/{target_tenant_id}/exam-seats/{plan_id}` | Who Sits Where |
| `GET` | `/api/v1/attendance/{target_tenant_id}/groups` | List Groups |
| `POST` | `/api/v1/attendance/{target_tenant_id}/groups` | Add Group |
| `PUT` | `/api/v1/attendance/{target_tenant_id}/groups/{group_id}` | Change Group |
| `DELETE` | `/api/v1/attendance/{target_tenant_id}/groups/{group_id}` | Delete Group |
| `GET` | `/api/v1/attendance/{target_tenant_id}/groups/{group_id}/insights` | Who has begun to stay away, which class was unusually empty, and where the machine and the teacher disagree. |
| `GET` | `/api/v1/attendance/{target_tenant_id}/groups/{group_id}/register.csv` | Group Register File |
| `GET` | `/api/v1/attendance/{target_tenant_id}/groups/{group_id}/report` | Group Report |
| `GET` | `/api/v1/attendance/{target_tenant_id}/groups/{group_id}/report.csv` | Group Report File |
| `POST` | `/api/v1/attendance/{target_tenant_id}/groups/{group_id}/student` | Change Student |
| `GET` | `/api/v1/attendance/{target_tenant_id}/groups/{group_id}/students` | List Students |
| `GET` | `/api/v1/attendance/{target_tenant_id}/mine` | My Attendance |
| `POST` | `/api/v1/attendance/{target_tenant_id}/mine/ask` | Ask For A Correction |
| `POST` | `/api/v1/attendance/{target_tenant_id}/mine/scan` | Check In With The Code |
| `GET` | `/api/v1/attendance/{target_tenant_id}/my-exams` | My Exams |
| `GET` | `/api/v1/attendance/{target_tenant_id}/over-time` | Over Time |
| `GET` | `/api/v1/attendance/{target_tenant_id}/over-time.csv` | Over Time File |
| `GET` | `/api/v1/attendance/{target_tenant_id}/reports` | Groups With Reports |
| `GET` | `/api/v1/attendance/{target_tenant_id}/requests` | Corrections Asked For |
| `POST` | `/api/v1/attendance/{target_tenant_id}/requests/{request_id}` | Decide A Correction |
| `GET` | `/api/v1/attendance/{target_tenant_id}/settings` | Get Settings |
| `PUT` | `/api/v1/attendance/{target_tenant_id}/settings` | Change Settings |
| `PUT` | `/api/v1/attendance/{target_tenant_id}/staff/day` | Correct Staff Day |
| `POST` | `/api/v1/attendance/{target_tenant_id}/staff/here` | Staff Here |
| `GET` | `/api/v1/attendance/{target_tenant_id}/staff/mine` | My Staff Days |
| `GET` | `/api/v1/attendance/{target_tenant_id}/staff/month.csv` | Staff Month File |
| `PUT` | `/api/v1/attendance/{target_tenant_id}/staff/numbers` | Set Staff Numbers |
| `GET` | `/api/v1/attendance/{target_tenant_id}/staff/today` | Staff Today |
| `POST` | `/api/v1/attendance/{target_tenant_id}/students` | A list of students from Excel or CSV, for one group or many. Without `apply` it only shows what would happen. |
| `GET` | `/api/v1/attendance/{target_tenant_id}/today` | Classes Today |
| `POST` | `/api/v1/connectors/{target_tenant_id}/attendance` | From a card, finger or face reader, with a key that this institution's admin made. |

## Audit

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/audit/{target_tenant_id}` | Who Changed What |
| `GET` | `/api/v1/audit/{target_tenant_id}/check` | Check The List |
| `GET` | `/api/v1/audit/{target_tenant_id}/list.csv` | List As Spreadsheet |

## Auth

| | Address | What it does |
|---|---|---|
| `GET` | `/api/auth/callback` | Auth Callback |
| `GET` | `/api/auth/directory` | Auth Org Directory |
| `GET` | `/api/auth/login` | Auth Login |
| `POST` | `/api/auth/logout` | Auth Logout |
| `GET` | `/api/auth/me` | Auth Me |
| `PATCH` | `/api/auth/me/role-switch` | Auth Toggle Role Switch |
| `PATCH` | `/api/auth/me/visibility` | Auth Update My Visibility |
| `POST` | `/api/auth/refresh` | Auth Refresh Session |
| `POST` | `/api/auth/revoke` | Auth Revoke Token |
| `GET` | `/api/auth/status` | Auth Status |
| `GET` | `/api/auth/users` | Auth List Users |
| `PATCH` | `/api/auth/users/{email}` | Auth Update User Role |
| `GET` | `/api/v1/auth/callback` | Auth Callback |
| `GET` | `/api/v1/auth/directory` | Auth Org Directory |
| `POST` | `/api/v1/auth/guest-tokens` | Create Guest Token |
| `POST` | `/api/v1/auth/kiosk-tokens` | Issue Kiosk Token |
| `GET` | `/api/v1/auth/kiosk-tokens` | List Kiosk Tokens |
| `DELETE` | `/api/v1/auth/kiosk-tokens/{token_id}` | Revoke Kiosk Token |
| `GET` | `/api/v1/auth/login` | Auth Login |
| `POST` | `/api/v1/auth/logout` | Auth Logout |
| `GET` | `/api/v1/auth/me` | Auth Me |
| `PATCH` | `/api/v1/auth/me/role-switch` | Auth Toggle Role Switch |
| `PATCH` | `/api/v1/auth/me/visibility` | Auth Update My Visibility |
| `POST` | `/api/v1/auth/password` | Only on an institution's own server. With a code from the admin the password becomes the new one. |
| `POST` | `/api/v1/auth/refresh` | Auth Refresh Session |
| `POST` | `/api/v1/auth/revoke` | Auth Revoke Token |
| `GET` | `/api/v1/auth/status` | Auth Status |
| `GET` | `/api/v1/auth/users` | Auth List Users |
| `PATCH` | `/api/v1/auth/users/{email}` | Auth Update User Role |
| `POST` | `/api/v1/auth/{target_tenant_id}/codes/{member_id}` | A code with which one person on the list chooses a password. Shown once, never again. |

## Bms

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/bms/evaluate` | Eval Bms |
| `POST` | `/api/v1/bms/lock` | Lock Bms |
| `PUT` | `/api/v1/bms/spaces/{space_id}/device` | Set Bms Device |
| `POST` | `/api/v1/bms/spaces/{space_id}/throttle` | Throttle Bms |
| `POST` | `/api/v1/bms/unlock` | Unlock Bms |

## Branches

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/branches/{target_tenant_id}` | All branches of the organisation with their local time, and what the person may do in each. |
| `POST` | `/api/v1/branches/{target_tenant_id}` | A new branch, empty, with the plan and the settings of the organisation. Whoever is named as its admin gets that role when they sign in. |
| `POST` | `/api/v1/branches/{target_tenant_id}/move-building` | A building of this branch, with its rooms and drawings, goes to another one. |
| `PATCH` | `/api/v1/branches/{target_tenant_id}/{branch_id}` | Where a branch is, its time zone, its free days, and who may look around. Its own admin can do that, and the admins of the main branch. |
| `POST` | `/api/v1/branches/{target_tenant_id}/{branch_id}/closed` | Nobody but the admins of the main branch gets into a closed branch. Nothing is deleted, and it can be opened again. |

## Building plans

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/building-plans/{target_tenant_id}` | All Plans |
| `POST` | `/api/v1/building-plans/{target_tenant_id}` | New Plan |
| `POST` | `/api/v1/building-plans/{target_tenant_id}/drawing` | A photo, scan, PDF, DXF or SVG of a floor plan becomes a plan that can be corrected. |
| `GET` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}` | One Plan |
| `DELETE` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}` | Delete Plan |
| `POST` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}/again` | Draw Again |
| `POST` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}/change` | Change Plan |
| `GET` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}/drawing.jpg` | Drawing |
| `POST` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}/go` | Go To Version |
| `POST` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}/names` | The next rooms of one floor are read from the picture by a language model. |
| `GET` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}/plan.{kind}` | Plan File |
| `POST` | `/api/v1/building-plans/{target_tenant_id}/{plan_id}/publish` | Publish Plan |

## Buildings

| | Address | What it does |
|---|---|---|
| `PUT` | `/api/v1/buildings/empty-rooms` | What happens to booked rooms that stay empty: in all buildings, and in those that are added later. |
| `PATCH` | `/api/v1/buildings/{building_id}/mode` | Set Building Mode |
| `GET` | `/api/v1/buildings/{building_id}/model` | The published plan of a building, flat and in 3D, for everybody of the institution. |
| `PUT` | `/api/v1/buildings/{building_id}/walking-times` | Set Walk Times |
| `GET` | `/api/v1/buildings/{building_id}/wayfinding` | Get Building Wayfinding |

## Buildings in 3D

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/interiors/{target_tenant_id}/buildings/{building_id}` | For everybody of the institution: what they see in this building. |
| `PUT` | `/api/v1/interiors/{target_tenant_id}/buildings/{building_id}` | Save |
| `GET` | `/api/v1/interiors/{target_tenant_id}/buildings/{building_id}/earlier` | The states before this one, or one of them as a draft. |
| `POST` | `/api/v1/interiors/{target_tenant_id}/buildings/{building_id}/wish` | What somebody would like, in their own words: a draft to look at. Nothing is saved by this. |
| `GET` | `/api/v1/interiors/{target_tenant_id}/files` | List Files |
| `POST` | `/api/v1/interiors/{target_tenant_id}/files` | Add File |
| `DELETE` | `/api/v1/interiors/{target_tenant_id}/files/{file_id}` | Delete File |
| `GET` | `/api/v1/interiors/{target_tenant_id}/files/{file_id}` | The file itself, for everybody of the institution. A player gets a video in parts. |
| `GET` | `/api/v1/interiors/{target_tenant_id}/lists` | What can be chosen from in the editor. |

## Calendar and animations

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/animations/{target_tenant_id}` | What is on now and in the next days. Each device draws it itself. |
| `GET` | `/api/v1/animations/{target_tenant_id}/all` | For whoever decides: all animations with their days, the own ones, and ideas for the coming year with the source of each date. |
| `POST` | `/api/v1/animations/{target_tenant_id}/own` | An animation of one's own: choices from lists, colours, words and small pictures. |
| `PUT` | `/api/v1/animations/{target_tenant_id}/own/{own_id}` | Change Own |
| `DELETE` | `/api/v1/animations/{target_tenant_id}/own/{own_id}` | Remove Own |
| `GET` | `/api/v1/animations/{target_tenant_id}/own/{own_id}` | One own animation with its pictures. Its address holds when it was changed, so a device keeps it and asks only once. |
| `POST` | `/api/v1/animations/{target_tenant_id}/runs` | An animation for some days, or one that follows an entry of the year calendar. |
| `PUT` | `/api/v1/animations/{target_tenant_id}/runs/{run_id}` | Change Run |
| `PATCH` | `/api/v1/animations/{target_tenant_id}/runs/{run_id}` | Off and on again, without losing what was chosen. |
| `DELETE` | `/api/v1/animations/{target_tenant_id}/runs/{run_id}` | Remove Run |
| `GET` | `/api/v1/kiosk/{target_tenant_id}/{space_id}/animations` | The same for the tablet at a door, with what an own animation needs. |
| `GET` | `/api/v1/site-animations/all` | For whoever decides: all animations with their days, the own ones, and ideas for the coming year with the source of each date. |
| `POST` | `/api/v1/site-animations/own` | An animation of one's own: choices from lists, colours, words and small pictures. |
| `PUT` | `/api/v1/site-animations/own/{own_id}` | Change Own Site |
| `DELETE` | `/api/v1/site-animations/own/{own_id}` | Remove Own Site |
| `POST` | `/api/v1/site-animations/runs` | An animation for some days, or one that follows an entry of the year calendar. |
| `PUT` | `/api/v1/site-animations/runs/{run_id}` | Change Run Site |
| `PATCH` | `/api/v1/site-animations/runs/{run_id}` | Off and on again, without losing what was chosen. |
| `DELETE` | `/api/v1/site-animations/runs/{run_id}` | Remove Run Site |
| `GET` | `/api/v1/year/{target_tenant_id}` | The year calendar: days without classes, extra working days, weekly days off and events. |
| `PUT` | `/api/v1/year/{target_tenant_id}` | In which month the year begins, and the days of the week without classes. |
| `POST` | `/api/v1/year/{target_tenant_id}/entries` | A holiday, a vacation, an extra working day or an event. |
| `PUT` | `/api/v1/year/{target_tenant_id}/entries/{day_id}` | Change Entry |
| `DELETE` | `/api/v1/year/{target_tenant_id}/entries/{day_id}` | Remove Entry |
| `POST` | `/api/v1/year/{target_tenant_id}/take` | Festivals and holidays from the list with checked dates, many at once. |

## Campus

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/campus/{target_tenant_id}/areas` | Create Campus Area |
| `POST` | `/api/v1/campus/{target_tenant_id}/buildings` | Create Campus Building |
| `PATCH` | `/api/v1/campus/{target_tenant_id}/buildings/{building_id}` | Edit Campus Building |
| `DELETE` | `/api/v1/campus/{target_tenant_id}/buildings/{building_id}` | Delete Campus Building |
| `POST` | `/api/v1/campus/{target_tenant_id}/coes` | Create Campus Coe |
| `POST` | `/api/v1/campus/{target_tenant_id}/disciplines` | Create Campus Discipline |
| `GET` | `/api/v1/campus/{target_tenant_id}/overview` | Get Campus Overview |
| `GET` | `/api/v1/campus/{target_tenant_id}/place-kinds` | What a campus can have besides buildings: a playground, parking, a cafe ... For the form that adds one. |

## Campus map

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/campus/{target_tenant_id}/map/add` | The places that were left in the list, each where it stands on the map. |
| `POST` | `/api/v1/campus/{target_tenant_id}/map/read` | What is on a picture of the campus map. Nothing is stored. |

## Computers of the institution

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/connectors/{target_tenant_id}/computers` | For the admin: which computers are there, what they can do, and what they have done since this server started. |
| `POST` | `/api/v1/connectors/{target_tenant_id}/jobs/take` | Is there something to do? The question is held for some seconds, so that work begins at once and few questions are needed. |
| `POST` | `/api/v1/connectors/{target_tenant_id}/jobs/{job_id}/done` | Job Done |

## Connectors

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/connectors/calendar/export.ics` | Export Calendar Ics |
| `POST` | `/api/v1/connectors/calendar/ics-import` | Import Calendar Ics |
| `GET` | `/api/v1/connectors/qr-plaque/{space_id}.png` | Get Qr Plaque Png |
| `GET` | `/api/v1/connectors/qr-plaque/{space_id}.svg` | Get Qr Plaque Svg |
| `GET` | `/api/v1/connectors/qr-plaques/sheet.html` | Get Qr Plaques Sheet |
| `POST` | `/api/v1/connectors/qr-scan` | Scan Qr Code |
| `GET` | `/api/v1/connectors/wifi-snmp/collector-script` | Download Snmp Collector Script |
| `POST` | `/api/v1/connectors/wifi-snmp/ingest` | Ingest Wifi Snmp |
| `GET` | `/api/v1/connectors/wifi-snmp/mappings` | List Wifi Snmp Mappings |
| `POST` | `/api/v1/connectors/wifi-snmp/mappings` | Upsert Wifi Snmp Mapping |
| `POST` | `/api/v1/connectors/{target_tenant_id}/keys` | A key for one device of this institution, good for one purpose: counts, attendance or lists. Shown once, never again. |
| `GET` | `/api/v1/connectors/{target_tenant_id}/keys` | List Sensor Keys |
| `DELETE` | `/api/v1/connectors/{target_tenant_id}/keys/{key_id}` | End Sensor Key |

## Copilot

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/copilot/chat` | Copilot Chat |

## Etl

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/etl/sanitize-csv` | Run Sanitized Etl |

## Exams

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/exams/{target_tenant_id}` | List Plans |
| `POST` | `/api/v1/exams/{target_tenant_id}/plans` | New Plan |
| `PUT` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}` | Change Plan |
| `DELETE` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}` | Delete Plan |
| `POST` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}/ask-approval` | Ask For Approval |
| `POST` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}/copy` | Copy Plan |
| `GET` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}/plan.csv` | Download Plan |
| `POST` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}/publish` | Publish Plan |
| `POST` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}/send-back` | Send Plan Back |
| `POST` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}/solve` | Solve Plan |
| `POST` | `/api/v1/exams/{target_tenant_id}/plans/{plan_id}/withdraw` | Withdraw Plan |
| `POST` | `/api/v1/exams/{target_tenant_id}/read-file` | Read File |

## From an architect

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/architect/{target_tenant_id}` | All Projects |
| `POST` | `/api/v1/architect/{target_tenant_id}` | New Project |
| `GET` | `/api/v1/architect/{target_tenant_id}/{project_id}` | One Project |
| `DELETE` | `/api/v1/architect/{target_tenant_id}/{project_id}` | Delete Project |
| `POST` | `/api/v1/architect/{target_tenant_id}/{project_id}/change` | What a person says about layers, drawings and floors. |
| `POST` | `/api/v1/architect/{target_tenant_id}/{project_id}/drawings` | A DXF, PDF or SVG with its layers. |
| `POST` | `/api/v1/architect/{target_tenant_id}/{project_id}/files` | Says that a model or a picture is coming, and hears in how many pieces. |
| `GET` | `/api/v1/architect/{target_tenant_id}/{project_id}/files/{file_id}` | The file, byte for byte as it came. Of an IFC the shapes that were built from it, unless the original is asked for. |
| `POST` | `/api/v1/architect/{target_tenant_id}/{project_id}/files/{file_id}/done` | File Done |
| `PUT` | `/api/v1/architect/{target_tenant_id}/{project_id}/files/{file_id}/pieces/{number}` | The bytes themselves, and no JSON. |
| `GET` | `/api/v1/architect/{target_tenant_id}/{project_id}/sheets/{sheet_id}` | Every line of one drawing, in metres. |

## Gatepasses

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/gatepasses/{target_tenant_id}` | List Tenant Gatepasses |
| `POST` | `/api/v1/gatepasses/{target_tenant_id}` | Create Tenant Gatepass |
| `POST` | `/api/v1/gatepasses/{target_tenant_id}/scan` | Scan Tenant Gatepass |
| `POST` | `/api/v1/gatepasses/{target_tenant_id}/telemetry` | Update Gate Parking Telemetry |
| `POST` | `/api/v1/gatepasses/{target_tenant_id}/{pass_id}/approve` | Approve Tenant Gatepass |
| `GET` | `/api/v1/gatepasses/{target_tenant_id}/{pass_id}/qr.png` | Get Gatepass Qr Png |
| `POST` | `/api/v1/gatepasses/{target_tenant_id}/{pass_id}/revoke` | Revoke Tenant Gatepass |

## Governance

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/governance/badges` | List Role Badges |
| `PATCH` | `/api/v1/governance/badges/{target_role}` | Update Role Badge |
| `POST` | `/api/v1/governance/badges/{target_role}/reset` | Reset Role Badge |
| `POST` | `/api/v1/governance/master-admins` | Add Master Admin |
| `DELETE` | `/api/v1/governance/master-admins/{master_admin_id}` | Remove Master Admin |
| `PATCH` | `/api/v1/governance/master-admins/{master_admin_id}/status` | Update Master Admin Status |
| `GET` | `/api/v1/governance/master-owner/dashboard` | Get Master Owner Dashboard |
| `POST` | `/api/v1/governance/master-owner/guard` | Test Master Owner Immutability |
| `GET` | `/api/v1/governance/org/{target_tenant_id}/custom-roles` | Get Org Custom Roles |
| `POST` | `/api/v1/governance/org/{target_tenant_id}/custom-roles` | Create Org Custom Role |
| `PATCH` | `/api/v1/governance/org/{target_tenant_id}/custom-roles-policy` | Update Org Multi Role Policy |
| `PATCH` | `/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}` | Update Org Custom Role |
| `DELETE` | `/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}` | Delete Org Custom Role |
| `POST` | `/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/duplicate` | Duplicate Org Custom Role |
| `PUT` | `/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/people` | Set Custom Role People |
| `GET` | `/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/preview` | Preview Org Custom Role |
| `PATCH` | `/api/v1/governance/org/{target_tenant_id}/custom-roles/{role_id}/status` | Set Org Custom Role Status |
| `PUT` | `/api/v1/governance/org/{target_tenant_id}/in-charge` | Put Several In Charge |
| `POST` | `/api/v1/governance/org/{target_tenant_id}/members` | Add Org Member |
| `PATCH` | `/api/v1/governance/org/{target_tenant_id}/members/{member_id}` | Update Org Member |
| `DELETE` | `/api/v1/governance/org/{target_tenant_id}/members/{member_id}` | Remove Org Member |
| `PUT` | `/api/v1/governance/org/{target_tenant_id}/members/{member_id}/custom-roles` | Assign Member Custom Roles |
| `GET` | `/api/v1/governance/org/{target_tenant_id}/members/{member_id}/permission-evaluation` | Get Member Permission Evaluation |
| `GET` | `/api/v1/governance/org/{target_tenant_id}/permission-audit` | Get Org Permission Audit |
| `PATCH` | `/api/v1/governance/org/{target_tenant_id}/security-restrictions` | Update Org Security Restrictions |
| `GET` | `/api/v1/governance/org/{target_tenant_id}/workspace` | Get Org Workspace |
| `PATCH` | `/api/v1/governance/org/{target_tenant_id}/workspace` | Update Org Workspace |
| `GET` | `/api/v1/governance/personal-control` | Get Personal Admin Control |
| `POST` | `/api/v1/governance/platform-admins` | Add Platform Admin |
| `DELETE` | `/api/v1/governance/platform-admins/{admin_id}` | Remove Platform Admin |
| `PATCH` | `/api/v1/governance/platform-admins/{admin_id}/privacy` | Update Admin Privacy |
| `GET` | `/api/v1/governance/platform-admins/{admin_id}/self-privacy` | Get Admin Self Privacy |
| `PATCH` | `/api/v1/governance/platform-admins/{admin_id}/status` | Update Platform Admin Status |
| `POST` | `/api/v1/governance/service-provider-team` | Add Service Provider Team |

## Grid-builder

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/grid-builder/spaces` | Publish Grid Space |

## Health

| | Address | What it does |
|---|---|---|
| `GET` | `/api/health` | Health |
| `GET` | `/api/v1/health` | Health |
| `GET` | `/api/v1/health/live` | Cheap zero-DB liveness probe for container orchestrators. |
| `GET` | `/api/v1/health/ready` | Dual-mode readiness probe reporting: - Generic Postgres/SQLite ping latency - Problems the operator should fix (they do not make the app unready) - Scheduler last-run timestamps for SLA / ghost-room / backup jobs - GPU i |
| `GET` | `/health/live` | Cheap zero-DB liveness probe for container orchestrators. |
| `GET` | `/health/ready` | Dual-mode readiness probe reporting: - Generic Postgres/SQLite ping latency - Problems the operator should fix (they do not make the app unready) - Scheduler last-run timestamps for SLA / ghost-room / backup jobs - GPU i |

## Hierarchy

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/hierarchy/buildings/{building_id}/status` | Close Or Open Building |
| `POST` | `/api/v1/hierarchy/zones/{zone_id}/status` | Cascade Zone |

## Institution

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/institution/{target_tenant_id}/look` | Get Look |
| `PUT` | `/api/v1/institution/{target_tenant_id}/look` | Set Look |
| `GET` | `/api/v1/institution/{target_tenant_id}/parts` | Get Parts |
| `PUT` | `/api/v1/institution/{target_tenant_id}/parts` | Set Parts |
| `GET` | `/api/v1/plans/{target_tenant_id}` | Get Plan |
| `PUT` | `/api/v1/plans/{target_tenant_id}` | Set Plan |

## Kiosk

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/kiosk/{target_tenant_id}/{space_id}/action` | Post Room Kiosk Action |
| `POST` | `/api/v1/kiosk/{target_tenant_id}/{space_id}/session` | Swap the one-time setup token for an HttpOnly cookie, so page scripts never hold the token. |
| `GET` | `/api/v1/kiosk/{target_tenant_id}/{space_id}/status` | Get Room Kiosk Status |
| `POST` | `/api/v1/kiosk/{target_tenant_id}/{space_id}/sync` | Sync Room Kiosk Queue |
| `POST` | `/api/v1/kiosk/{target_tenant_id}/{space_id}/voice` | A spoken sentence at a door tablet: for its own room only, and nothing its buttons cannot do. |
| `GET` | `/kiosk/{target_tenant_id}/{space_id}` | The same empty page for every address, so that nobody can find out which rooms exist. The page itself asks, with the tablet's key. |

## Knowledge

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/knowledge/{target_tenant_id}` | List Documents |
| `POST` | `/api/v1/knowledge/{target_tenant_id}` | Add Document |
| `DELETE` | `/api/v1/knowledge/{target_tenant_id}/{doc_id}` | Delete Document |

## Looking ahead

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/foresight/{target_tenant_id}` | Look Ahead |
| `POST` | `/api/v1/foresight/{target_tenant_id}/what-if` | Only counts. Nothing is changed or saved. |

## Manifest.json

| | Address | What it does |
|---|---|---|
| `GET` | `/manifest.json` | Serve Pwa Manifest |

## Migration

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/migration/snapshot` | Migration Snapshot |

## Notifications

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/notifications/{target_tenant_id}/config` | Get Tenant Notification Config |
| `PUT` | `/api/v1/notifications/{target_tenant_id}/config` | Update Tenant Notification Config |
| `GET` | `/api/v1/notifications/{target_tenant_id}/log` | Get Tenant Notification Log |
| `POST` | `/api/v1/notifications/{target_tenant_id}/test` | Test Tenant Notification |

## Operations agent

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/agent/{target_tenant_id}` | Overview |
| `POST` | `/api/v1/agent/{target_tenant_id}/proposals/{proposal_id}/{decision}` | Decide |
| `POST` | `/api/v1/agent/{target_tenant_id}/run` | Run Now |
| `PUT` | `/api/v1/agent/{target_tenant_id}/settings` | Change Settings |

## Ops

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/ops/db-snapshot` | Create Ops Db Snapshot |
| `GET` | `/api/v1/ops/db-snapshots` | List Ops Db Snapshots |
| `POST` | `/api/v1/ops/db-verify-restore` | Verify Ops Db Restore |
| `GET` | `/api/v1/ops/metrics` | Numbers about this server for Prometheus: with METRICS_TOKEN, or for the platform team. See docs/monitoring.md. |
| `GET` | `/api/v1/ops/security-status` | Get Ops Security Status |

## Org

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/org/{target_tenant_id}/vertical-profile` | Get Org Vertical Profile |
| `PATCH` | `/api/v1/org/{target_tenant_id}/vertical-profile` | Update Org Vertical Profile |

## Org-profile

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/org-profile/{target_tenant_id}` | Get Tenant Org Profile |
| `PUT` | `/api/v1/org-profile/{target_tenant_id}` | Update Tenant Org Profile |

## Org-workspace

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/org-workspace/{target_tenant_id}` | Get Org Workspace Content |
| `POST` | `/api/v1/org-workspace/{target_tenant_id}/materials` | Add Org Reading Material |
| `DELETE` | `/api/v1/org-workspace/{target_tenant_id}/materials/{material_id}` | Delete Org Reading Material |
| `POST` | `/api/v1/org-workspace/{target_tenant_id}/tasks` | Create Org Task |
| `PATCH` | `/api/v1/org-workspace/{target_tenant_id}/tasks/{task_id}` | Update Org Task |
| `PUT` | `/api/v1/org-workspace/{target_tenant_id}/workflow-schema` | Update Org Workflow Schema |

## Organization

| | Address | What it does |
|---|---|---|
| `PATCH` | `/api/v1/organization/settings` | Update Org Settings |
| `GET` | `/api/v1/organization/{target_tenant_id}/language-models` | How often each language model was asked, how long it took and what it cost. Never what was asked. |

## Orgs

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/orgs/provision` | Provision New Org |

## Pages

| | Address | What it does |
|---|---|---|
| `GET` | `/` | Serve Index |

## Persistence

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/persistence/reset` | Persistence Reset |
| `GET` | `/api/v1/persistence/status` | Persistence Status |

## Pilot

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/pilot/audit-report` | Pilot Audit Report |
| `POST` | `/api/v1/pilot/spot-check` | Log Pilot Spot Check |

## Platform-access

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/platform-access/{target_tenant_id}` | Get Platform Access |
| `POST` | `/api/v1/platform-access/{target_tenant_id}/allow` | Allow Platform Access |
| `POST` | `/api/v1/platform-access/{target_tenant_id}/ask` | Ask For Platform Access |
| `POST` | `/api/v1/platform-access/{target_tenant_id}/refuse` | Refuse Platform Access |
| `DELETE` | `/api/v1/platform-access/{target_tenant_id}/{access_id}` | Take Back Platform Access |

## Records

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/records/{target_tenant_id}/keep` | Get Keep Days |
| `PUT` | `/api/v1/records/{target_tenant_id}/keep` | Change Keep Days |
| `GET` | `/api/v1/records/{target_tenant_id}/older` | Find Older Records |
| `GET` | `/api/v1/records/{target_tenant_id}/older.csv` | Download Older Records |

## Rooms for classes

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/room-plans/{target_tenant_id}` | List Room Plans |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/from-timetable` | Classes that are in the timetable already, to give them other rooms. |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/plans` | New Room Plan |
| `PUT` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}` | Change Room Plan |
| `DELETE` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}` | Delete Room Plan |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}/approve` | Approve Room Plan |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}/ask-approval` | Ask Approval |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}/classes/{class_id}/room` | Choose Room |
| `GET` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}/classes/{class_id}/rooms` | Every room, and what is against it for this class. |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}/send-back` | Send Back |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}/solve` | Solve Room Plan |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/plans/{plan_id}/withdraw` | Withdraw Room Plan |
| `POST` | `/api/v1/room-plans/{target_tenant_id}/read-file` | Read Classes |

## Scheduler

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/scheduler/ask-for-room` | Tell the colleague who is using this room without a booking that somebody else would like it. They are not told who. |
| `POST` | `/api/v1/scheduler/book` | Book Schedule |
| `GET` | `/api/v1/scheduler/classes` | The timetable between two times, for one room or all, or only what the caller booked. At most 100 days at once. |
| `PUT` | `/api/v1/scheduler/day-plan` | The shifts and the breaks of a day. Everybody reads them in the organization record; `run_into` are classes during a break. |
| `POST` | `/api/v1/scheduler/days-off` | A holiday or a vacation: the weekly timetable makes a pause. |
| `DELETE` | `/api/v1/scheduler/days-off/{day_id}` | Remove Days Off |
| `DELETE` | `/api/v1/scheduler/events/{event_id}` | Cancel Booking |
| `GET` | `/api/v1/scheduler/free-rooms` | Find Free Rooms |
| `GET` | `/api/v1/scheduler/subjects` | The classes of students that have a timetable, and for one subject its colour and the ones that are taken. |
| `PUT` | `/api/v1/scheduler/subjects/colour` | Another colour for a subject. Refused if a subject of the same classes has it. |
| `GET` | `/api/v1/scheduler/teachers` | Names in the timetable that may belong to two teachers, for the admin and whoever looks after the timetable. |
| `POST` | `/api/v1/scheduler/teachers` | Give Short Names |

## Sla

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/sla/{target_tenant_id}/policy` | Get Tenant Sla Policy |
| `PUT` | `/api/v1/sla/{target_tenant_id}/policy` | Update Tenant Sla Policy |
| `GET` | `/api/v1/sla/{target_tenant_id}/roster` | Get Tenant Roster |
| `POST` | `/api/v1/sla/{target_tenant_id}/roster` | Add Tenant Shift |
| `DELETE` | `/api/v1/sla/{target_tenant_id}/roster/{shift_id}` | Delete Tenant Shift |
| `POST` | `/api/v1/sla/{target_tenant_id}/watchdog` | Run Tenant Sla Watchdog |
| `POST` | `/api/v1/sla/{target_tenant_id}/work-orders` | Create Sla Work Order |
| `POST` | `/api/v1/sla/{target_tenant_id}/work-orders/{ticket_id}/acknowledge` | Ack Sla Work Order |

## Sources

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/connectors/{target_tenant_id}/source-lines` | Finished lines from the program inside the campus, with a key that this institution's admin made. |
| `GET` | `/api/v1/sources/{target_tenant_id}` | List Sources |
| `GET` | `/api/v1/sources/{target_tenant_id}/campus-program.py` | The program for a database that is only reachable inside the campus. It holds no key and no password. |
| `POST` | `/api/v1/sources/{target_tenant_id}/connect` | Connect Source |
| `POST` | `/api/v1/sources/{target_tenant_id}/look` | Look At Source |
| `POST` | `/api/v1/sources/{target_tenant_id}/preview` | Preview Source |
| `PATCH` | `/api/v1/sources/{target_tenant_id}/{source_id}` | Change Source |
| `DELETE` | `/api/v1/sources/{target_tenant_id}/{source_id}` | Stop Source |
| `POST` | `/api/v1/sources/{target_tenant_id}/{source_id}/read` | Read Source |

## Spaces

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/spaces/{space_id}/navigation` | Get Space Navigation |

## Spatial

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/spatial/{target_tenant_id}/extract-blueprint` | Extract Spatial Blueprint |
| `POST` | `/api/v1/spatial/{target_tenant_id}/generate-from-prompt` | Generate Spatial From Prompt |
| `POST` | `/api/v1/spatial/{target_tenant_id}/publish` | Publish Spatial Layout |
| `GET` | `/api/v1/spatial/{target_tenant_id}/scene-3d` | Get Spatial 3D Scene |
| `GET` | `/api/v1/spatial/{target_tenant_id}/tier3-config` | Get Tier3 Spatial Config |
| `PUT` | `/api/v1/spatial/{target_tenant_id}/tier3-config` | Configure Tier3 Spatial |
| `GET` | `/api/v1/spatial/{target_tenant_id}/training-dataset.jsonl` | Download Spatial Training Dataset |
| `POST` | `/api/v1/spatial/{target_tenant_id}/units` | Create Spatial Architectural Unit |
| `PATCH` | `/api/v1/spatial/{target_tenant_id}/units/{space_id}` | Edit Spatial Unit |
| `DELETE` | `/api/v1/spatial/{target_tenant_id}/units/{space_id}` | Delete Spatial Unit |

## State

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/state` | All that the pages need. `classes=false` leaves out the timetable of two weeks: in a large college that is most of it, and our pages ask for the days they show. |

## Storage

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/storage/{target_tenant_id}/connections` | List Org Storage Connections |
| `POST` | `/api/v1/storage/{target_tenant_id}/connections` | Add Org Storage Connection |
| `DELETE` | `/api/v1/storage/{target_tenant_id}/connections/{connection_id}` | Delete Org Storage Connection |
| `POST` | `/api/v1/storage/{target_tenant_id}/connections/{connection_id}/backups` | An encrypted copy every day in the institution's own cloud. The key that opens it is shown once, to its own admin. |
| `POST` | `/api/v1/storage/{target_tenant_id}/connections/{connection_id}/test` | Test Org Storage Connection |
| `GET` | `/api/v1/storage/{target_tenant_id}/personal-vault` | List Personal Vault |
| `POST` | `/api/v1/storage/{target_tenant_id}/personal-vault` | Add Personal Vault |

## Stream

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/stream` | Sse Stream |
| `GET` | `/api/v1/stream/{target_tenant_id}` | Sse Stream Tenant |

## Sustainability

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/sustainability/{target_tenant_id}/dashboard` | Get Tenant Sustainability |
| `POST` | `/api/v1/sustainability/{target_tenant_id}/record` | Record Tenant Sustainability |

## Sw.js

| | Address | What it does |
|---|---|---|
| `GET` | `/sw.js` | Serve Service Worker |

## Tasks

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/tasks/{target_tenant_id}` | List Tasks |
| `POST` | `/api/v1/tasks/{target_tenant_id}` | New Task |
| `DELETE` | `/api/v1/tasks/{target_tenant_id}/{task_id}` | Delete Task |
| `POST` | `/api/v1/tasks/{target_tenant_id}/{task_id}/answer` | Answer Task |
| `POST` | `/api/v1/tasks/{target_tenant_id}/{task_id}/step` | Next Step |
| `POST` | `/api/v1/tasks/{target_tenant_id}/{task_id}/{decision}` | Decide Task |

## Telemetry

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/telemetry/evaluate-ghosts` | Evaluate Ghosts |
| `POST` | `/api/v1/telemetry/qr-action` | Perform Qr Action |
| `GET` | `/api/v1/telemetry/qr/{space_id}` | Get Qr Plaque |
| `POST` | `/api/v1/telemetry/webhook` | Ingest Webhook |

## Triage

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/triage/disclaimer` | Triage Disclaimer |
| `GET` | `/api/v1/triage/overlay` | Triage Overlay |

## Vault

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/vault/{target_tenant_id}/backup` | Export Tenant Encrypted Backup |
| `PUT` | `/api/v1/vault/{target_tenant_id}/cmek` | Configure Tenant Cmek |
| `POST` | `/api/v1/vault/{target_tenant_id}/rotate-key` | Rotate Tenant Cmek Key |
| `GET` | `/api/v1/vault/{target_tenant_id}/status` | Get Tenant Vault Status |

## Vertical-blueprints

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/vertical-blueprints` | List Vertical Blueprints |

## Voice

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/voice/{target_tenant_id}/audit` | Get Voice Audit |
| `POST` | `/api/v1/voice/{target_tenant_id}/command` | Execute Voice Command |
| `GET` | `/api/v1/voice/{target_tenant_id}/config` | Get Voice Config |
| `PUT` | `/api/v1/voice/{target_tenant_id}/config` | Update Voice Config |
| `POST` | `/api/v1/voice/{target_tenant_id}/speak` | Speak Voice Text |
| `POST` | `/api/v1/voice/{target_tenant_id}/transcribe` | Transcribe Voice Audio |

## Way

| | Address | What it does |
|---|---|---|
| `GET` | `/api/v1/way` | From an entrance or a room to a room: steps in words and lines on the plan. Nothing about it is written down. |

## Work-orders

| | Address | What it does |
|---|---|---|
| `POST` | `/api/v1/work-orders` | Create Wo |
| `POST` | `/api/v1/work-orders/report` | Any member can report a fault. The room stays as it is until staff act on it. |
| `POST` | `/api/v1/work-orders/{ticket_id}/resolve` | Resolve Wo |
