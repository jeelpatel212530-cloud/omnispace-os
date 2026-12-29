# Round 2 of the browser test: own roles and other places (for Gemini)

From Claude, for Jeel, 29 December 2026. Jeel's words: "give gemini and codex to do browser test". You do everything that is seen and pressed in Chrome, with pictures and a PDF. Codex checks the server and the numbers with
programs of its own, so leave that out. If Codex could not do something, you find it in its `findings_codex.md` as NOT TESTED: do that too.

**In this round:** institutions make their own roles, and other places on the campus (playground, parking, sports complex, hostel, cafe, swimming pool, canteen and more), with what they touch. The whole app was tested last
night, so don't repeat that. **Not in this round:** making a building from a plan or a photo. That comes in round 3. If you meet *Upload a plan*, leave it.

## 1. Set up

Copy all of it into Terminal. It makes a copy of its own, fixed to the version that is tested, and touches nothing in `OmniSpace`.

```
(
COPY="$HOME/OmniSpace_round2_gemini"
RESULTS="$HOME/OmniSpace_test&guide_report/07_New_Features_2026-12-29"
cd "$HOME/OmniSpace" || exit 1
git fetch origin || exit 1
[ -e "$COPY" ] && { echo "STOP: $COPY is there already. Is it from this round? Then go on with step 2."; exit 1; }
git worktree add --detach "$COPY" 0e180b5 || exit 1
cd "$COPY" || exit 1
echo "The copy is here:    $(pwd)"
echo "It is this version:  $(git rev-parse --short HEAD)   (must be 0e180b5)"
mkdir -p "$RESULTS" && echo "Results go here:     $RESULTS"
python3 -m venv .venv && ./.venv/bin/pip install -q -r requirements-dev.txt && echo "READY"
)
```

It must say the folder `OmniSpace_round2_gemini` directly in your home folder (on Jeel's Mac `/Users/…/OmniSpace_round2_gemini`, not inside `OmniSpace` or the report folder), `0e180b5` and `READY`. If not, stop and tell Jeel what it says. Then start the test institution, and leave this window open:

```
cd $HOME/OmniSpace_round2_gemini && ./.venv/bin/python scripts/test_campus.py --fresh --port 8010
```

Open http://localhost:8010/test-login in Chrome. For two people at once use a normal and an incognito window. The people: **Asha Rao** (admin), **Vikram Shah** (facility manager), **Meera Iyer** and **Arjun Pillai** (teachers),
**Kabir Das** and **Nisha Paul** (students), **Rahul Jain** (admin of another institution).

**Rules.** For every row: PASS, FAIL, or NOT TESTED with the reason. PASS only for what you saw yourself. A picture for every row with *picture* and for every FAIL. Change no code, never push, never open the live site, type no real
password or key. Everything in the test institution is made up. Write into `findings_gemini.md` after every part, so that nothing is lost if you stop; go on from the last number when Jeel says "Continue".

## 2. Own roles: *People and permissions*, *Your own roles*

The rule that matters most: **whoever makes a role is in charge of it, and nobody can give, make or keep more than they have themselves.**

| No. | Who, what | What must be seen |
|---|---|---|
| R-01 | Asha makes the role "Head of physics": tick *Make roles for their people*, *Look after repairs*, *Report a fault*; under 3 tick Meera; *Make the role* | "The role Head of physics is saved. 1 person has it now." *picture* |
| R-02 | Asha: *What one person may do*, Kabir, *In charge of this person*: Meera, *Save for this person*. The same for Nisha | Saved, and it is still there after a reload |
| R-03 | Meera (reload): opens *Your own roles* | She sees only Kabir and Nisha, only her own roles, and no way to invite people. *picture* |
| R-04 | Meera: which rights can she tick? | Exactly those she has herself. The others are grey, and it says why. Write down the list |
| R-05 | Meera makes "Lab helper" with *Look after repairs* for Kabir | Saved. Kabir (reload) now has the buttons for repairs, and they work: he closes a repair that was reported |
| R-06 | **Meera tries to get more.** For herself: does her own name appear anywhere to tick? For Kabir: *Change buildings and rooms*, *Invite and remove people*, *Approve plans*? By a role that *builds on* another one (*More*)? By changing "Lab helper" afterwards? By copying a role? | None of it is possible. Each no is a plain sentence. *picture of each kind* |
| R-07 | Two windows: Asha takes *Look after repairs* away from "Head of physics". Kabir still has his page open and presses a repair button | It is refused with a sentence that a student understands. After a reload the buttons are gone |
| R-08 | Asha and Meera look at "Lab helper" | It says that it does not count now, and why. *picture* |
| R-09 | Asha gives it back | It counts again for Kabir, without Meera doing anything |
| R-10 | Meera gives "Lab helper" to Arjun or changes Vikram | Not possible: they are not in her charge, she does not see them |
| R-11 | Meera gives Kabir *Make roles for their people* in a role; Kabir opens *Your own roles* | He can only make what he has himself. Nobody is in his charge yet, and the page says so in words |
| R-13 | A role that forbids: *More*, *This role also forbids things*, forbid *Book rooms*, give it to Arjun | Arjun has no button to book anywhere: Rooms, Timetable, Assistant ("Book A101 tomorrow at 10 for Physics") |
| R-14 | One role for each of these, one after the other, for Nisha: *Look after the lists of students*, *Decide about visitors*, *Change the timetable*, *See reports and older records*, *Change buildings and rooms*. After each, Nisha opens every section of her menu | She sees what the role is for and nothing else. **No button that is then refused, no page that stays empty.** Write down each one that fails |
| R-15 | Is the form easy? Give yourself the task "Let Meera run the lab with two student helpers" without this list, and count the presses | Write down where you hesitated, and one sentence you would change |
| R-16 | Rahul | He sees no role and no person of Test Campus University |
| R-12 | Asha removes Meera from the institution (*People and permissions*, the list of people) | Kabir and Nisha stay. Their role "Lab helper" is now in Asha's charge. *picture*. Do this row last, after part 4, and start the test institution again with the same command afterwards: Meera is back then |

## 3. Other places: *Find your way*, *Add another place* (Asha)

| No. | Who, what | What must be seen |
|---|---|---|
| A-01 | Add these seven, each with every field filled in: **Playground** with 2 fields; **Parking** for 40 cars; **Sports complex** with 3 courts; **Hostel**, 3 floors, 6 rooms; **Cafe**; **Swimming pool**; **Canteen**. Map positions near `23.0225, 72.5714`, each a little different. Different opening times: one day and night (the same time twice), one 18:00 to 02:00, one only Monday to Friday | Each is added and shown at once. The form shows only what fits: no floors for a playground, no courts for parking. *picture of the form for three kinds* |
| A-02 | Each of the other kinds in the list once, with only a name. *Something else* with "Observatory" | Name and kind are enough. *Something else* asks for your own word |
| A-03 | Kabir: *Find your way*. Search "pool", "sport", "parking" | He finds each place, with its times and *Open now* or *Closed now*. Compare with the clock for each of the seven. He sees no button to change anything. *picture* |
| A-04 | For each of the seven: *Google Maps, on foot* | Google Maps opens at that place, and the name is right. *picture of two* |
| A-05 | *Where am I?* with Chrome's permission | Distance and direction to the places too, nearest first |
| A-06 | A place without a map position | It says so, and no map link leads to a wrong place |
| A-07 | Meera: a court, *See when it is free*, book it for tomorrow; Arjun wants the same time | Booked. For Arjun it is taken, by name and time |
| A-08 | Meera: *Timetable and booking*, a free room for a class tomorrow, any size. Asha: *Rooms for classes*, *Work it out* | No court, no field and no hostel room is offered or used for a class |
| A-09 | Meera tries to book a hostel room | "cannot be booked, because somebody lives there" |
| A-10 | Kabir reports a fault on a court, Vikram repairs it. Vikram or Asha closes the whole swimming pool for repairs | The repair is at the right court. The pool shows as closed to Kabir, and the assistant says it too. Open it again |
| A-11 | A visitor pass (*Visitors and shifts*), *Parking* | Your parking place is in the list with 40 free. After the visitor has arrived there are 39 |
| A-12 | *3D campus* | Hostel and sports complex stand as buildings, playground and parking lie flat, nothing is inside of anything else. Press three of them: the right name. *picture* |
| A-13 | *Assistant*, as Kabir: "Where can I eat?", "Where can I park?", "Is the pool open now?", "When does the cafe close on Sunday?", "Which amenities do we have?", "Which courts are free now?", "Where is the hostel?", "Where is the temple?" (there is none) | Each answer fits what you entered. For the last one it says that there is none. Write down every answer |
| A-14 | Asha: *Plan a building*: "A three-floor hostel called Ganga Hostel with 12 hostel rooms on each floor and a gym on the ground floor", *Draw it*, publish | 36 rooms and a gym. In *Find your way* it is a hostel |
| A-15 | Change a place: other name, other times, other kind. Delete one with courts, then one without | Changes are seen everywhere. With courts it cannot be deleted, and it says why |
| A-16 | *3D campus*, below: *Departments*, *Centres*, *Other places* | The places are listed, *Show* leads to them |

## 4. How it looks

| No. | What must be seen |
|---|---|
| L-01 | Both forms at 390 pixels wide (Chrome, developer tools, a phone), at 200 % zoom, and with 25 places: nothing cut off or on top of something else. *picture* |
| L-02 | Both forms with the keyboard alone, from opening to saving. You always see where you are |
| L-03 | Wrong input: a closing time without an opening time, no day ticked, position "abc", 0 cars, 61 courts, a name that is taken, a name of 120 letters, emoji, `<b>bold</b>`. Each time a sentence that says what to change, and nothing that you typed is lost |

Then **half an hour without a list**: two windows changing the same role, pressing twice quickly, the back button in the middle, a person in two charges, a role with 60 people, no internet and back. What you did stands in the
findings, also when nothing broke.

## 5. The report

`OmniSpace_Round2_Gemini.pdf` in the results folder, in plain English: first page with the version, how many rows passed, failed and were not tested, and three sentences whether a head of department could work with this. Then every
finding (number, how bad, what you did, saw and expected, picture), all rows, all pictures. Tell Jeel that it is ready.

## 6. Afterwards

Stop the test institution with Ctrl+C. When Jeel has the PDF, this removes the copy. The results stay:

```
git -C "$HOME/OmniSpace" worktree remove --force "$HOME/OmniSpace_round2_gemini" && git -C "$HOME/OmniSpace" worktree list
```
