# Security and privacy: what was checked

28 December 2026, branch `claude/campus-pilot-dec28`. Checked by reading the code and by running the tests; no attack from outside on a running site, and no independent company. The tests named
here ran on that day ([TEST_REPORT.md](TEST_REPORT.md)).

| Danger | What stands against it | Proof |
|---|---|---|
| Somebody without the right does something | Every address needs a sign-in unless it is on a short list; the server checks the right each time, the page only hides buttons | `test_access_control` goes through every address; `test_every_button` presses every button as every person |
| One institution sees another | Checked at every address, and once more by the database itself (row level security); the platform team sees nothing until the admin allows it | `test_institution_privacy`, `test_storage_postgres`, `test_hardening_gate` 04 |
| Changing a number in the address to see something else | A record is only found together with its institution | `test_no_read_serves_another_organisations_data` |
| SQL injection | Values are never written into a query | `bandit` on every push; `test_source_databases` for foreign databases |
| Script injection | Only the app's own files may run (content security policy without exceptions for scripts); everything shown is escaped; SVG files are cleaned | `nothing_from_the_data_runs_as_a_script` in the browser, `test_hardening_gate` 12 |
| Another website presses a button here | Cookies are `SameSite=Lax` and not readable by scripts; **new:** a change that a browser says comes from another website is refused | `TestAnotherSite` in `test_security_findings_gemini` |
| The server is led into its own network | Every typed-in address is checked before, at every redirect, and where the connection arrived | `test_outbound` |
| Orders hidden in a document or a question | See [AI_ARCHITECTURE.md](AI_ARCHITECTURE.md): tools only read, orders are taken out, a change needs a press | `test_knowledge`, `test_supervisor` |
| A tool does something nobody allowed | Tools are typed functions with the rights of the person, and stop before every change | `test_supervisor` |
| Guessing passwords, flooding | Limits for each address and account, shared by all processes | `test_request_limits`, `test_local_accounts` |
| Files that are too large or dangerous | 15 MB for a request, limits for each text, sheets are read without macros | `test_size_limits`, `test_large_files` |
| Secrets in the code | All 265 commits were searched for the usual forms of keys: only invented values of tests | Search on 28 December |
| Weak packages | Pinned with fingerprints; no known weakness on 28 December | `pip-audit`, on every push |
| Somebody reads the database | Names, attendance, documents, visitors, private notes, keys, an architect's drawings, models and pictures are encrypted with a key of each institution | `test_sealed_records`, `test_encryption_and_backup`, `test_architect` |
| Somebody changes the list of who did what | Each line is chained to the one before | `test_audit_trail` |
| A backup is stolen | Backups are encrypted, and checked by putting them back | `verify_restore_drill.py` |

## What came new this evening, looked at from the side of an attacker

**Computers of the institution** ([campus_computers.md](campus_computers.md))
- Their key is for computing only and for one institution. With a stolen one somebody could read questions to the language model and plans without names, and give wrong answers. A wrong plan is
  noticed by the second check; a wrong answer of the "model" would be shown as an answer. The admin sees which computers are connected and ends a key with one press; it stops at once.
- The program in the campus takes no program, address or file from OmniSpace. It opens no port.
- What waits is only in memory, at most 20 pieces for an institution.

**Plans and ways for everybody.** Whoever belongs to the institution now sees corridors, doors, stairs, and which rooms are stores, server or electrical rooms, if the plan has them. The rooms themselves
were in the list for everybody before. An institution that does not want this leaves such rooms out of the plan. A way is not an escape plan, and the page says so.

**The position of the phone** is only used in the page. Only OmniSpace's own pages may ask for it (`Permissions-Policy`), and no request holds it (checked in the browser). Pressing *Go there* opens
Google Maps, which then knows what Google Maps knows.

**What an institution puts into its buildings in 3D** (30 December, [building_design.md](building_design.md))
- No program, HTML or style can be saved, only values from fixed lists. The page builds everything from text, never as HTML, and the strict rules for scripts stay as they were. Rules open a web address only when somebody presses it.
- Files are recognised by their content, not their name. Pictures are written anew in a small separate program with little memory; videos lose the place where they were filmed; SVG is refused. They are sent with their own type, `nosniff` and a closed sandbox, only to signed-in people of the same institution, and to guests from another branch of the same organisation if the file is in a saved building there. Everybody else gets "not found".
- Changing needs the right *Change how buildings look in 3D* (the admin, or whoever has it). A model only proposes, a program checks each step, and a person saves.
- New: videos may come from any https address that the institution names (`media-src https:`). That server then learns the internet address of whoever presses play; the page says so before. Scripts and requests to other places stay forbidden, and the 3D takes no picture from another address.

## The year calendar and the animations, 30 December

- What an institution adds to an animation is choices from lists, colours, words and small pictures (PNG, JPEG, WebP; no SVG). Words are put on the page as text. There is no place for a program or an address.
- An animation is read only by people of that institution and by its own door tablets. Only who may change how the institution looks can change it; only the platform owner changes the sign-in page.
- Where an institution allows the platform team to change things, that now covers its year calendar, as it covered the days without classes before. Its animations stay with its own admin.
- A visitor who has not signed in still causes one question to the server, who is signed in; the answer now also holds what is shown on the sign-in page.

## Open

- `X-Forwarded-For` behind Render: the owner has to compare the shown address once after the deploy ([first_deploy_render.md](first_deploy_render.md)).
- What only the owner can put in order outside the code stands in [../future_work.md](../future_work.md), "Outside the code". The repository is public: everything in it can be read by anybody.
- No test by an independent company. For more than a pilot that is worth its price.
- Whether an institution may do all this under its own rules and the law on data protection (in India the DPDP Act) is for the institution and its lawyers. Nobody has checked it.
