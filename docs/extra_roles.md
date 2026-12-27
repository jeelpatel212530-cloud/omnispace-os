# Extra roles: allow and forbid single things

Everybody has one basic role: student or member, teacher, facility manager, admin. That is enough for most institutions. If somebody
needs a little more or a little less, the admin sets it under *People and permissions*, *Extra roles*. It counts at once, on every
page, for the server, the assistant and the QR codes.

There are two ways, and they can be used together:

- **An extra role** for several people, such as "Class representative": give it a name, choose *Allow* or *Forbid* for single things,
  then tick it for each person.
- **For one person alone**: choose the person, the thing, *Allow* or *Forbid*.

*What one person may do* shows for each thing Yes, In part or No, and why.

## What can be allowed and forbidden

| | Who can do it anyway |
|---|---|
| Book rooms | teachers, facility managers |
| Give an exam a room that is taken | only the admin |
| Change the timetable | facility managers; teachers can read in a calendar file |
| Approve plans | only the admin |
| Report a fault | everybody |
| Look after repairs | facility managers |
| Change buildings and rooms | only the admin; facility managers a part of it |
| Ask for visitor passes | teachers, facility managers |
| Decide about visitors | facility managers |
| Take attendance | teachers for their own classes |
| See the attendance of all groups | only the admin; teachers see their own groups |
| Look after the lists of students | only the admin |
| Invite and remove people | only the admin |
| See reports and older records | facility managers |
| Add tasks and reading materials | teachers, facility managers |
| Use the assistant | everybody |

*Not set* means: as the basic role says.

## If two rules disagree

The stronger one counts, in this order:

1. The admin may always do everything. Somebody must be able to undo a mistake.
2. *Forbidden for the whole institution*
3. Forbidden for this person
4. Forbidden by an extra role
5. Allowed for this person
6. Allowed by an extra role
7. What an extra role takes over from the role it builds on
8. The basic role

## What it never does

- Keys, settings, backups, extra roles themselves and the access of the platform team stay with the admin, whatever is allowed.
- Who may invite and remove people can do that with students, members and teachers. They cannot make a facility manager or an admin, and not change themselves.
- **A student who may take attendance** can do it only for the group they are in, from the class until the next day, and only as long as the teacher has not
  taken it. They see the names and roll numbers of their own group then, and nothing that the teacher has saved. Tell the students before you allow it.
- What somebody has booked themselves they can always cancel.
- Extra roles count for the whole institution, not for one building or one department.

## For developers

Everything is in `backend/extra_rights.py`: the rights, who has them anyway, and the requests they are about. A new address that belongs to a right is added
there. The pages get what differs in `my_rights` and use it in `may()` (`frontend/roles.js`). Tests: `tests/test_extra_rights.py`, and in the browser
`extra_rights_count_at_once` and `no_right_opens_a_page_that_is_refused`.

Until 27 December 2026 the list had fourteen other names, and nothing asked them. What an admin had forbidden with them stays forbidden. What was allowed is
not taken over: nobody should get something that they never had.
