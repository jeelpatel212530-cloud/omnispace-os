# Extra roles: allow and forbid single things

Everybody has one basic role: student or member, teacher, facility manager, admin. That is enough for most institutions. If somebody
needs a little more or a little less, the admin sets it under *People and permissions*, *Your own roles*. It counts at once, on every
page, for the server, the assistant and the QR codes.

## Make a role in three steps

*People and permissions*, *Your own roles*: 1. its name, 2. tick what it may do, 3. tick who gets it, and save. The form is the same for the admin and for
everybody who may make roles. Forbidding things, a role that builds on another one, and who is in charge are under *More*.

- **A right can wait.** Attendance is off until the admin switches it on, and any part of OmniSpace can be switched off. A right that is only about such a part does nothing until then. The form and the message after saving say so.
- **Two windows:** if somebody has changed the role since you opened it, nothing is saved and you are told. Press *Change* again to see it as it is now.

## Who is in charge

- **Whoever makes a role is in charge of it, and whoever invites somebody is in charge of them.** The admin can put any person or role into somebody's charge.
- **Nobody can give, make, change or keep more than they have themselves.** What somebody may not do, or only in part, cannot be ticked, and the server refuses it.
- To let a head of department make roles, the admin gives them *Make roles for their people* and puts the people into their charge, one by one or together (*Put several people in somebody's charge*). With *Invite and remove people* they
  can also invite students and teachers, who are then in their charge. They see only their own people and roles.
- **If somebody loses a right,** every role in their charge loses it at once, also further down. The role shows it. If they get it back, it counts again.
- **If somebody leaves,** their people and roles go to the person above them, and in the end to the admins. A role takes along only what counted on the last day.
- **If the admin gives a person more than the one in charge has,** that person moves up to somebody who has as much, or to the admins.
- What the admin has set for a person stays: the person in charge gives and takes only their own roles.
- Basic roles stay as they are when the person in charge loses a right. A teacher does not stop being a teacher because the head of department changed.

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
| Change the timetable | facility managers, also the year calendar and days without classes; teachers can read in a calendar file |
| Approve plans | only the admin |
| Report a fault | everybody |
| Look after repairs | facility managers |
| Change buildings and rooms | only the admin; facility managers a part of it |
| Change how buildings look in 3D | only the admin |
| Ask for visitor passes | teachers, facility managers |
| Decide about visitors | facility managers |
| Take attendance | teachers for their own classes |
| See the attendance of all groups | only the admin; teachers see their own groups |
| Look after the lists of students | only the admin |
| Invite and remove people | only the admin |
| Make roles for their people | only the admin |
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

- Keys, settings, backups and the access of the platform team stay with the admin, whatever is allowed. So does everything that counts for the whole institution: what is forbidden for all, and who is in charge of whom.
- Who may invite and remove people can do that with students, members and teachers. They cannot make a facility manager or an admin, not change themselves, and not touch anybody who may do more than they or is in charge of them. A right that somebody has in part counts too: teachers take the attendance of their own classes, so a facility manager can make somebody a teacher only if you allow them "Take attendance" and "See the attendance of all groups" as well. If you have switched something off for a person, only an admin can remove them.
- **A student who may take attendance** can do it only for the group they are in, from the class until the next day, and only as long as the teacher has not
  taken it. They see the names and roll numbers of their own group then, and nothing that the teacher has saved. Tell the students before you allow it.
- What somebody has booked themselves they can always cancel.
- Extra roles count for the whole institution, not for one building or one department.

## For developers

Who is in charge is in `backend/in_charge.py` (tests: `tests/test_in_charge.py`). Everything else is in `backend/extra_rights.py`: the rights, who has them anyway, and the requests they are about. A new address that belongs to a right is added
there. The pages get what differs in `my_rights` and use it in `may()` (`frontend/roles.js`). Tests: `tests/test_extra_rights.py`, and in the browser
`extra_rights_count_at_once` and `no_right_opens_a_page_that_is_refused`.

Until 27 December 2026 the list had fourteen other names, and nothing asked them. What an admin had forbidden with them stays forbidden. What was allowed is
not taken over: nobody should get something that they never had.
